"""A small stateful GLPI behind FakeClient, for the runner tests.

Envelope shapes come only from mcp_server.testing.fake_client (fixtures and the builders) and the
result shapes of contract section 5.5. The seed data below lives in tests only, never in agent code.
It follows docs/findings.md "Agent A" and contract v3.1 (T6: Technician cannot be granted).
"""

from __future__ import annotations

import pytest

from mcp_server.testing.fake_client import FakeClient, fixture, ok, refused

ENTITY = "Root > Acme"
TREE = [
    (1, "Acme", "Root > Acme"),
    (2, "India", "Root > Acme > India"),
    (3, "Sales", "Root > Acme > India > Sales"),
    (4, "Engineering", "Root > Acme > India > Engineering"),
    (5, "Europe", "Root > Acme > Europe"),
    (6, "Berlin", "Root > Acme > Europe > Berlin"),
]
IN, ENG, SALES = "Root > Acme > India", "Root > Acme > India > Engineering", "Root > Acme > India > Sales"
EU, BERLIN, ACME = "Root > Acme > Europe", "Root > Acme > Europe > Berlin", "Root > Acme"

ALLOWED = {
    "ensure_location": {"entity_path", "name", "parent_location", "recursive"},
    "ensure_group": {"entity_path", "name", "recursive"},
    "ensure_user": {"entity_path", "login", "first_name", "last_name", "email", "profile", "recursive"},
    "ensure_supplier": {"entity_path", "name", "type", "phone"},
    "ensure_category": {"entity_path", "name", "parent_category"},
}
REQUIRED = {
    "ensure_location": ("name", "recursive"),
    "ensure_group": ("name", "recursive"),
    "ensure_user": ("login", "profile", "recursive"),
    "ensure_supplier": ("name",),
    "ensure_category": ("name",),
}
PROFILES = {"Self-Service", "Technician", "Admin"}
PARENT_ARG = {"ensure_location": "parent_location", "ensure_category": "parent_category"}


class FakeGlpi:
    def __init__(self, *, can_create_entity: bool = False, readback_mismatch: frozenset = frozenset()):
        self.can_create_entity = can_create_entity
        self.readback_mismatch = readback_mismatch  # names whose create is written but read back wrong (contract 4.3)
        self.next_id = 100
        self.writes = 0
        self.records: dict[tuple, dict] = {}
        self._seed()

    def _put(self, kind, ent, name, parent=None, **fields):
        self.next_id += 1
        self.records[(kind, ent, parent, name)] = {"id": self.next_id, **fields}

    def _seed(self):
        for name in ("Mumbai Office", "Chennai Lab"):
            self._put("ensure_location", IN, name, recursive=True)
        self._put("ensure_group", ENG, "Platform Team")
        self._put("ensure_group", IN, "Procurement India")
        self._put("ensure_group", ACME, "IT Operations")
        for login, profile, entity, rec in [
            ("aditya.kulkarni", "Self-Service", ENG, False),
            ("meera.joshi", "Self-Service", SALES, False),
            ("arjun.mehta", "Admin", ACME, True),
            ("jonas.weber", "Self-Service", BERLIN, False),  # the workbook wants Technician: D5
        ]:
            self._put("ensure_user", "", login, profile=profile, entity=entity, recursive=rec)
        self._put("ensure_supplier", ACME, "Dell India Pvt Ltd", phone="+91 80 4000 1000", type="Hardware")
        self._put("ensure_supplier", IN, "Redington Distribution", phone="+91 44 4224 3353", type="Distributor")
        self._put("ensure_supplier", EU, "Bechtle AG", phone="+49 7132 981 0", type="Hardware")
        for name in ("Hardware", "Network"):
            self._put("ensure_category", ACME, name)
        self._put("ensure_category", ACME, "Laptop", parent="Hardware")

    # -- handlers ----------------------------------------------------------------------------

    def session_info(self, _args):
        env = fixture("session_info")
        env["result"]["can_create"]["entity"] = self.can_create_entity
        env["result"]["writes"] = self.writes
        return env

    def list_entity_tree(self, _args):
        env = fixture("list_entity_tree")
        env["result"]["entities"] = [{"id": i, "name": n, "path": p} for i, n, p in TREE]
        env["result"]["total"] = len(TREE)
        return env

    def ensure(self, tool, args):
        extra = set(args) - ALLOWED[tool]
        if extra:
            return refused("INVALID_VALUE", f"unknown argument(s): {sorted(extra)}", "remove them", {"unknown": sorted(extra)})
        missing = [f for f in REQUIRED[tool] if args.get(f) in (None, "")]
        if missing:
            return refused("MISSING_REQUIRED_FIELD", f"required input missing: {missing}", "provide it", {"fields": missing})
        entity = args.get("entity_path", ENTITY)
        name = args.get("login") or args["name"]
        parent = args.get(PARENT_ARG.get(tool, ""))
        if tool == "ensure_user":
            return self._ensure_user(args, entity, name)
        if parent is not None and (tool, entity, None, parent) not in self.records:
            return refused("NOT_FOUND", f"parent {parent!r} does not exist in scope", "create the parent first")
        key = (tool, entity, parent, name)
        if key in self.records:
            return self._matched(tool, args, self.records[key], entity)
        self._put(tool, entity, name, parent=parent, **{k: v for k, v in args.items() if k in ("phone", "type", "recursive")})
        self.writes += 1
        if name in self.readback_mismatch:
            return refused(
                "CONFLICT", "the record was written but is not listed as written", "check it in the UI",
                {"written": True, "id": self.records[key]["id"], "listed": True, "fields_match": False, "child_checked": None},
            )
        return ok({"outcome": "created", "id": self.records[key]["id"], "notes": [], "entity_path": entity})

    def _matched(self, tool, args, rec, entity):
        notes = []
        if tool == "ensure_supplier":
            for f in ("phone", "type"):
                if f in args and rec.get(f) not in (None, args[f]):
                    return refused("CONFLICT", f"existing record differs: {f}", "update it by hand", {"field": f})
            if "phone" not in args and rec.get("phone"):
                notes.append("blank phone in the input; GLPI keeps its value")
        return ok({"outcome": "matched_existing", "id": rec["id"], "notes": notes, "entity_path": entity})

    def _ensure_user(self, args, entity, login):
        rec = self.records.get(("ensure_user", "", None, login))
        if rec is not None:
            if (rec["profile"], rec["entity"], rec["recursive"]) == (args["profile"], entity, args["recursive"]):
                return ok({"outcome": "matched_existing", "id": rec["id"], "notes": [], "entity_path": entity})
            return refused(
                "CONFLICT", f"{login} exists with profile {rec['profile']!r} at {rec['entity']!r}", "an admin must reconcile it",
                {"existing_profile": rec["profile"]},
            )
        if args["profile"] not in PROFILES:
            return refused("INVALID_VALUE", f"unknown profile {args['profile']!r}", "use a profile that exists")
        if args["profile"] == "Technician":  # T6: GLPI would silently grant Self-Service
            return refused("GLPI_RIGHT_MISSING", "onboarding.bot cannot grant Technician", "an account that can grant Technician must create this user", {"profile": "Technician", "written": False})
        self._put("ensure_user", "", login, profile=args["profile"], entity=entity, recursive=args["recursive"])
        self.writes += 1
        return ok({"outcome": "created", "id": self.records[("ensure_user", "", None, login)]["id"], "notes": [], "entity_path": entity})

    def client(self) -> FakeClient:
        handlers = {"session_info": self.session_info, "list_entity_tree": self.list_entity_tree}
        for tool in ALLOWED:
            handlers[tool] = lambda a, t=tool: self.ensure(t, a)
        return FakeClient(handlers)


@pytest.fixture()
def glpi():
    return FakeGlpi()


@pytest.fixture()
def fake_glpi_class():
    return FakeGlpi
