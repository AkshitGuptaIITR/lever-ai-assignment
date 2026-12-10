"""Shared fixtures: the seed snapshot (built from the seed dump and the docs/findings.md tables)
and the repo's own inventory.csv. Seed ids and counts live here and in golden/, never in agent code."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agents.agent_b.csvfile import read_csv
from agents.agent_b.planner import Computer, LocationValue, ValueMaps

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = Path(__file__).parent / "fixtures" / "seed_snapshot.json"


@pytest.fixture(scope="session")
def snapshot() -> dict:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def computers(snapshot) -> list[Computer]:
    return [Computer(**c) for c in snapshot["computers"]]


@pytest.fixture(scope="session")
def csv_file():
    return read_csv(ROOT / "inventory.csv")


def make_maps(snapshot: dict, *, t1_proves: bool, with_kiran: bool = False) -> ValueMaps:
    # Berlin Office is the one location outside the session entity (findings.md, Locations).
    def scope(name: str) -> str:
        if not t1_proves:
            return "unproven"
        return "out" if name == "Berlin Office" else "in"

    users = dict(snapshot["users"])
    if with_kiran:
        users["kiran.naidu"] = 35
    return ValueMaps(
        states=dict(snapshot["states"]),
        locations={n: LocationValue(i, scope(n)) for n, i in snapshot["locations"].items()},
        users=users,
    )


class StatefulGlpi:
    """A stateful stand-in for the MCP tools Agent B calls (computers and tickets), with the contract's
    compare-and-set (5.2) and marker lookup (5.4). It counts forwarded writes per op, like the server log.

    Faults are scripted through `after_write(tool, args)`, called after the state changed and before the
    response is returned: it may raise `Kill` (the agent dies with the write done) or return an envelope
    (a lost response, `unknown`). Replace with mcp_server.testing.fake_client once M1 is on main.
    """

    class Kill(BaseException):
        """A simulated hard kill. BaseException, so no `except Exception` in agent code can swallow it."""

    def __init__(self, computers, entity_id: int = 4, maps=None, entity_path: str = "Root > Acme > India > Engineering") -> None:
        self.entity_id = entity_id
        self.entity_path = entity_path
        self.maps = maps
        self.names = {c.id: (c.name, c.serial) for c in computers}
        self.computers = {c.id: {"states_id": c.states_id, "locations_id": c.locations_id, "users_id": c.users_id} for c in computers}
        self.tickets: list[dict] = []  # {id, kind, items_markers}
        self.puts: dict[int, int] = {}
        self.posts = 0
        self.calls: list[tuple[str, dict]] = []
        self.after_write = None
        # Contract 4.3 modes, by computer id: `readback_wrong` commits the write but GLPI then lists another value
        # (CONFLICT, details.written true); `rejected` is a definitive rejection (CONFLICT, details.written false).
        self.readback_wrong: set[int] = set()
        self.rejected: set[int] = set()

    def call(self, tool: str, args: dict) -> dict:
        self.calls.append((tool, args))
        return getattr(self, tool)(args)

    # --- tools ------------------------------------------------------------------------------
    def update_computer(self, args: dict) -> dict:
        if "locations_id" in args["target"]:  # contract 5.5: refused OUT_OF_SCOPE while T1 fails
            return {"status": "refused", "code": "OUT_OF_SCOPE", "reason": "no location can be proven in scope",
                    "resolve_hint": "", "details": {}}
        cur = self.computers[args["computer_id"]]
        exp, tgt = args["expected"], args["target"]
        cid = args["computer_id"]
        if cid in self.rejected and not all(cur[f] == v for f, v in tgt.items()):
            return {"status": "refused", "code": "CONFLICT", "reason": "GLPI rejected the update", "resolve_hint": "re-plan",
                    "details": {"written": False}}
        if cid in self.readback_wrong and not all(cur[f] == v for f, v in tgt.items()):
            self.puts[cid] = self.puts.get(cid, 0) + 1  # the PUT was forwarded and committed ...
            cur.update({f: 99 for f in tgt})  # ... but the listing shows another value
            return {"status": "refused", "code": "CONFLICT", "reason": "the readback does not show the written values",
                    "resolve_hint": "check the record in the UI",
                    "details": {"written": True, "id": cid, "listed": True, "fields_match": False, "child_checked": None}}
        if all(cur[f] == v for f, v in tgt.items()):
            return {"status": "ok", "result": {"outcome": "already_applied", "computer_id": args["computer_id"], "changed": []}}
        if not all(cur[f] in (exp.get(f), v) for f, v in tgt.items()):
            return {"status": "refused", "code": "CONFLICT", "reason": "current value is neither expected nor target",
                    "resolve_hint": "re-plan", "details": {}}
        self.puts[args["computer_id"]] = self.puts.get(args["computer_id"], 0) + 1
        cur.update({f: v for f, v in tgt.items() if cur[f] != v})
        env = {"status": "ok", "result": {"outcome": "applied", "computer_id": args["computer_id"], "changed": sorted(tgt)},
               "readback": {"listed": True, "fields_match": True}}
        return self._after("update_computer", args, env)

    def ensure_discrepancy_ticket(self, args: dict) -> dict:
        from agents.agent_b.planner import items_marker

        im = items_marker([i["item_key"] for i in args["items"]])
        found = [t for t in self.tickets if t["kind"] == args["kind"]]
        if len(found) > 1:
            return {"status": "refused", "code": "AMBIGUOUS", "reason": "two tickets carry the marker", "resolve_hint": "", "details": {}}
        if not found:
            self.posts += 1
            t = {"id": 100 + len(self.tickets), "kind": args["kind"], "items_markers": {im}}
            self.tickets.append(t)
            env = {"status": "ok", "result": self._ticket_result("created", t, None, args["kind"], im)}
            return self._after("ensure_discrepancy_ticket", args, env)
        t = found[0]
        if im in t["items_markers"]:
            return {"status": "ok", "result": self._ticket_result("matched_existing", t, None, args["kind"], im)}
        self.posts += 1
        t["items_markers"].add(im)
        t.setdefault("followup_log", []).append(im)  # append-only, so a double followup would show as a duplicate
        env = {"status": "ok", "result": self._ticket_result("followup_added", t, 900 + len(t["items_markers"]), args["kind"], im)}
        return self._after("ensure_discrepancy_ticket", args, env)

    def _ticket_result(self, outcome, t, followup_id, kind, im) -> dict:
        from agents.agent_b.planner import ticket_marker

        return {"outcome": outcome, "ticket_id": t["id"], "followup_id": followup_id,
                "marker": ticket_marker(self.entity_id, kind), "items_marker": im}

    def client(self):
        """The shared FakeClient (mcp_server.testing.fake_client) answering from this state. The client keeps the
        call log and checks every envelope against contract section 3; only the state lives here."""
        from mcp_server.testing.fake_client import FakeClient

        names = ["session_info", "list_entity_tree", "list_computers", "resolve_computer_values", "update_computer",
                 "ensure_discrepancy_ticket", "list_discrepancy_tickets"]
        # `self.call` is looked up at call time, so a test can replace it to inject a fault.
        return FakeClient({n: (lambda args, n=n: self.call(n, args)) for n in names}, tools=names)

    def _after(self, tool: str, args: dict, env: dict) -> dict:
        if self.after_write is not None:
            replaced = self.after_write(tool, args)
            if replaced is not None:
                return replaced
        return env

    # --- read tools (shapes are the adapters.py proposals) ---------------------------------------------
    @property
    def writes(self) -> int:
        return sum(self.puts.values()) + self.posts

    def session_info(self, args: dict) -> dict:
        return {"status": "ok", "result": {"entity_path": self.entity_path, "role": "inventory", "profile": "inventory.bot",
                                           "can_create": {k: False for k in ("entity", "location", "group", "user", "supplier", "category")},
                                           "writes": self.writes}}

    def list_entity_tree(self, args: dict) -> dict:
        parts = self.entity_path.split(" > ")
        ents = [{"id": self.entity_id - len(parts) + 1 + i, "name": n, "path": " > ".join(parts[: i + 1])} for i, n in enumerate(parts)]
        return {"status": "ok", "result": {"entities": ents}}

    def list_computers(self, args: dict) -> dict:
        rows = [{"id": i, "name": self.names[i][0], "serial": self.names[i][1], "entity_path": self.entity_path, **v}
                for i, v in sorted(self.computers.items())]
        return {"status": "ok", "result": {"computers": rows, "total": len(rows), "empty_verified": not rows}}

    def resolve_computer_values(self, args: dict) -> dict:
        assert args == {}, "resolve_computer_values takes no arguments (contract 5.5)"
        m = self.maps
        return {"status": "ok", "result": {
            "states": dict(m.states),
            "locations": {n: v.id for n, v in m.locations.items()},
            "locations_in_scope": [v.id for v in m.locations.values() if v.scope == "in"],
            "users": dict(m.users), "notes": []}}

    def list_discrepancy_tickets(self, args: dict) -> dict:
        from agents.agent_b.planner import ticket_marker

        out = []
        for t in self.tickets:
            log = t.get("followup_log", [])
            body = sorted(m for m in t["items_markers"] if m not in log)
            # The real tool's shape (mcp_server/tools/tickets.py): items_markers is the body's markers followed by one
            # per followup, duplicates kept; `followups` lists each followup with its marker.
            out.append({"id": t["id"], "title": "x", "marker": ticket_marker(self.entity_id, t["kind"]), "kind": t["kind"],
                        "items_markers": body + list(log), "followups": [{"id": 500 + i, "items_marker": m} for i, m in enumerate(log)]})
        return {"status": "ok", "result": {"tickets": out, "total": len(out), "empty_verified": not out}}

    # --- views used by assertions ---------------------------------------------------------------
    def tickets_of(self, kind: str) -> list[dict]:
        return [t for t in self.tickets if t["kind"] == kind]


@pytest.fixture
def glpi_cls():
    return StatefulGlpi


@pytest.fixture
def maps_proves(snapshot) -> ValueMaps:
    return make_maps(snapshot, t1_proves=True)


@pytest.fixture
def maps_fail_closed(snapshot) -> ValueMaps:
    return make_maps(snapshot, t1_proves=False)
