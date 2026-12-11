"""The pure planner (docs/contract.md section 8.1): CSV rows + GLPI snapshot -> Plan.

No I/O and no clock. Given the same inputs (in any order) it returns the same plan and the same
`plan_sha256`. Seed ids and counts live only in tests and golden/, never here.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from agents.common.jsonio import sha256_hex, sha256_of_json

from .csvfile import CsvRow

# Decision: the CSV vocabulary maps onto GLPI state names here and nowhere else (contract section 8.1).
# `Missing` has no GLPI state: it changes nothing and the computer goes into the unmapped_state ticket.
STATE_MAP: dict[str, str | None] = {
    "Certified": "Certified 2026-Q4",
    "In use": "In use",
    "In repair": "In repair",
    "Missing": None,
}
CERTIFIED_STATE = STATE_MAP["Certified"]

# One ticket per kind that has at least one member (D1). Sorted, so op order is stable.
KINDS = (
    "asset_name_mismatch",
    "duplicate_serial",
    "missing_required_field",
    "out_of_scope_value",
    "unknown_serial",
    "unmapped_state",
    "unresolved_value",
)
FIELDS = ("states_id", "locations_id", "users_id")  # the only fields update_computer accepts (contract 5.2)


@dataclass(frozen=True)
class Computer:
    id: int
    name: str | None
    serial: str | None
    states_id: int
    locations_id: int
    users_id: int


@dataclass(frozen=True)
class LocationValue:
    id: int
    # "in": proven in or visible from the session entity. "out": proven outside it.
    # "unproven": resolvable by name but neither (T1 fail-closed): such a value is never written.
    scope: str


@dataclass(frozen=True)
class ValueMaps:
    states: Mapping[str, int] = field(default_factory=dict)  # GLPI state name -> id
    locations: Mapping[str, LocationValue] = field(default_factory=dict)  # location name -> id + scope
    users: Mapping[str, int] = field(default_factory=dict)  # login -> id


@dataclass(frozen=True)
class Plan:
    entity_id: int
    entity_path: str
    ops: list[dict[str, Any]]
    report: dict[str, Any]

    @property
    def sha256(self) -> str:
        return plan_sha256(self.entity_id, self.entity_path, self.ops, self.report)

    def to_dict(self) -> dict[str, Any]:
        return {"entity_id": self.entity_id, "entity_path": self.entity_path, "ops": self.ops, "report": self.report}


def plan_sha256(entity_id: int, entity_path: str, ops: list, report: dict) -> str:
    # Decision: the hash covers the whole plan the human sees (ops and report), not only the ops,
    # so an approval binds to the notes and skipped rows as well (contract section 8.2).
    return sha256_of_json({"entity_id": entity_id, "entity_path": entity_path, "ops": ops, "report": report})


def ticket_marker(entity_id: int, kind: str) -> str:
    return "RECONKEY-" + sha256_hex(f"{entity_id}|{kind}")[:16]


def items_marker(item_keys: Sequence[str]) -> str:
    return "RECONITEMS-" + sha256_hex("\n".join(sorted(item_keys)))[:16]


def ticket_title(entity_path: str, kind: str) -> str:
    # Decision: the title depends only on (entity, kind), never on the items, so every run of the same
    # group asks for the same ticket. Tickets are still matched by marker, never by title.
    return f"Inventory reconciliation: {kind} ({entity_path})"


class _Tickets:
    """Collects ticket items per kind; one item per (serial, problem code)."""

    def __init__(self) -> None:
        self.items: dict[str, dict[str, str]] = defaultdict(dict)

    def add(self, kind: str, serial: str, code: str, line: str) -> None:
        self.items[kind][f"{serial}|{code}"] = line


def _name(mapping: Mapping[str, Any], value_id: int, key=lambda v: v) -> str | None:
    for name, v in mapping.items():
        if key(v) == value_id:
            return name
    return None


def build_plan(
    entity_id: int,
    entity_path: str,
    rows: Sequence[CsvRow],
    computers: Sequence[Computer],
    maps: ValueMaps,
) -> Plan:
    by_serial: dict[str, list[Computer]] = defaultdict(list)
    for c in computers:
        if c.serial:
            by_serial[c.serial].append(c)
    rows = sorted(rows, key=lambda r: r.line)  # input order must never reach the plan or its hash
    csv_count: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        if r.serial:
            csv_count[r.serial].append(r.line)

    def state_name(i: int) -> str:
        return _name(maps.states, i) or f"state #{i}" if i else "none"

    def location_name(i: int) -> str:
        return _name(maps.locations, i, key=lambda v: v.id) or f"location #{i}" if i else "none"

    def user_name(i: int) -> str:
        return _name(maps.users, i) or f"user #{i}" if i else "none"

    tickets = _Tickets()
    ops: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    dispositions: list[dict[str, Any]] = []
    dup_lines: dict[str, list[int]] = {}

    for row in rows:
        disp: dict[str, Any] = {"line": row.line, "serial": row.serial}
        dispositions.append(disp)

        # 1. A missing required field is reported first, before anything else about the row.
        missing = [n for n, v in (("Serial", row.serial), ("State", row.state)) if v is None]
        if missing:
            who = row.serial or f"(no serial, line {row.line})"
            for n in missing:
                tickets.add(
                    "missing_required_field", who, f"missing_{n.lower()}",
                    f"CSV line {row.line}, {who}: required {n}* is blank. Row skipped. "
                    f"Resolve: fill in {n} and rerun.",
                )
            disp["disposition"] = "missing_required_field"
            continue
        serial = row.serial
        assert serial is not None

        # 2. Duplicate serial: repeated in the CSV, or more than one GLPI computer (D4). Never proven, so skipped.
        matches = by_serial.get(serial, [])
        if len(csv_count[serial]) > 1 or len(matches) > 1:
            dup_lines[serial] = csv_count[serial]
            disp["disposition"] = "duplicate_serial"
            continue
        if not matches:
            tickets.add(
                "unknown_serial", serial, "unknown_serial",
                f"CSV line {row.line}, {serial}: no computer with this serial in {entity_path}. "
                f"Nothing created. Resolve: register the asset in GLPI or correct the serial.",
            )
            disp["disposition"] = "unknown_serial"
            continue

        c = matches[0]
        disp["disposition"] = "matched"
        disp["computer_id"] = c.id
        target: dict[str, int] = {}
        expected: dict[str, int] = {}
        changes: dict[str, dict[str, str]] = {}
        where = f"CSV line {row.line}, {serial} ({c.name})"

        # Asset names are compared, never written (D3).
        if row.asset_name is not None and row.asset_name != c.name:
            tickets.add(
                "asset_name_mismatch", serial, "asset_name",
                f"{where}: asset name is '{row.asset_name}' in the CSV and '{c.name}' in GLPI. "
                f"Not renamed. Resolve: decide which name is right and rename it in GLPI.",
            )

        # State.
        if row.state == "Missing":
            tickets.add(
                "unmapped_state", serial, "unmapped_state",
                f"{where}: state 'Missing' has no GLPI state; GLPI has '{state_name(c.states_id)}'. "
                f"State left as is. Resolve: add a 'Missing' state to GLPI or confirm the computer's real state.",
            )
        elif row.state not in STATE_MAP:
            tickets.add(
                "unresolved_value", serial, "unresolved_state",
                f"{where}: state '{row.state}' is not in the vocabulary {', '.join(STATE_MAP)}. "
                f"State left as is. Resolve: correct the State in the CSV.",
            )
        else:
            glpi_state = STATE_MAP[row.state]
            sid = maps.states.get(glpi_state) if glpi_state else None
            if sid is None:
                tickets.add(
                    "unresolved_value", serial, "unresolved_state",
                    f"{where}: GLPI state '{glpi_state}' could not be resolved to an id. State left as is. "
                    f"Resolve: no computer in this entity uses that state, or the state names were unreadable.",
                )
            elif sid != c.states_id:
                expected["states_id"], target["states_id"] = c.states_id, sid
                changes["states_id"] = {"from": state_name(c.states_id), "to": glpi_state}

        # Location.
        if row.location is None:
            if c.locations_id:
                notes.append({"line": row.line, "serial": serial, "field": "location",
                              "csv": None, "glpi": location_name(c.locations_id),
                              "note": "CSV location is blank; GLPI value kept"})
        else:
            lv = maps.locations.get(row.location)
            if lv is None:
                tickets.add(
                    "unresolved_value", serial, "unresolved_location",
                    f"{where}: location '{row.location}' could not be resolved. Location left as is. "
                    f"Resolve: no computer in this entity uses that location, so its id cannot be proven.",
                )
            elif lv.id == c.locations_id:
                pass  # no difference, and nothing to prove
            elif lv.scope == "in":
                expected["locations_id"], target["locations_id"] = c.locations_id, lv.id
                changes["locations_id"] = {"from": location_name(c.locations_id), "to": row.location}
            elif lv.scope == "out":
                tickets.add(
                    "out_of_scope_value", serial, "out_of_scope_location",
                    f"{where}: location '{row.location}' is outside {entity_path}; GLPI has "
                    f"'{location_name(c.locations_id)}'. Location left as is. "
                    f"Resolve: confirm the real location, or move the computer to the entity that owns it.",
                )
            else:
                tickets.add(
                    "unresolved_value", serial, "unresolved_location",
                    f"{where}: location '{row.location}' could not be proven to be in scope; GLPI has "
                    f"'{location_name(c.locations_id)}'. Location left as is. "
                    f"Resolve: a role that can read the location's entity must confirm it.",
                )

        # User.
        if row.user is None:
            if c.users_id:
                notes.append({"line": row.line, "serial": serial, "field": "user",
                              "csv": None, "glpi": user_name(c.users_id),
                              "note": "CSV user is blank; GLPI value kept"})
        else:
            uid = maps.users.get(row.user)
            if uid is None:
                tickets.add(
                    "unresolved_value", serial, "unresolved_user",
                    f"{where}: user '{row.user}' was not found in {entity_path}. User left as is. "
                    f"Resolve: create the user (or give them access to this entity) and rerun.",
                )
            elif uid != c.users_id:
                expected["users_id"], target["users_id"] = c.users_id, uid
                changes["users_id"] = {"from": user_name(c.users_id), "to": row.user}

        if target:
            disp["disposition"] = "update"
            ops.append(
                {
                    "op_id": f"upd-{c.id}",
                    "kind": "update_computer",
                    "computer_id": c.id,
                    "computer": c.name,
                    "serial": serial,
                    "expected": {k: expected[k] for k in FIELDS if k in expected},
                    "target": {k: target[k] for k in FIELDS if k in target},
                    "changes": {k: changes[k] for k in FIELDS if k in changes},
                    "downgrade": (
                        "states_id" in target
                        and CERTIFIED_STATE is not None
                        and maps.states.get(CERTIFIED_STATE) == c.states_id
                    ),
                    "csv_lines": [row.line],
                }
            )
        else:
            disp["disposition"] = "no_change"

    for serial, lines in sorted(dup_lines.items()):
        ids = sorted(c.id for c in by_serial.get(serial, []))
        parts = [f"on CSV lines {', '.join(map(str, lines))}"] if len(lines) > 1 else [f"on CSV line {lines[0]}"]
        if len(ids) > 1:
            parts.append(f"and on GLPI computers {', '.join(map(str, ids))}")
        tickets.add(
            "duplicate_serial", serial, "duplicate_serial",
            f"{serial} appears {' '.join(parts)}; it cannot be proven which record is meant. Skipped. "
            f"Resolve: keep one row per serial in the CSV, or fix the duplicate serial in GLPI.",
        )

    ops.sort(key=lambda o: o["computer_id"])
    for kind in KINDS:
        members = tickets.items.get(kind)
        if not members:
            continue
        items = [{"item_key": k, "line": members[k]} for k in sorted(members)]
        ops.append(
            {
                "op_id": f"ticket-{kind}",
                "kind": "ticket",
                "ticket_kind": kind,
                "group_key": [entity_id, kind],
                "title": ticket_title(entity_path, kind),
                "marker": ticket_marker(entity_id, kind),
                "items_marker": items_marker([i["item_key"] for i in items]),
                "items": items,
            }
        )

    notes.sort(key=lambda n: (n["line"], n["field"]))
    # Decision: `plan_report` is {notes, skipped} (contract 8.3). `rows` stays as the per-line disposition
    # (golden 05 reads which computer a serial was proven to be); `skipped` lists the rows that produced no op
    # because of a discrepancy, with the ticket kind that carries the reason.
    reason_kind = {"missing_required_field": "missing_required_field", "duplicate_serial": "duplicate_serial",
                   "unknown_serial": "unknown_serial"}
    skipped = [{"line": d["line"], "serial": d["serial"], "reason": reason_kind[d["disposition"]]}
               for d in dispositions if d["disposition"] in reason_kind]
    report = {"notes": notes, "skipped": skipped, "rows": dispositions}
    return Plan(entity_id=entity_id, entity_path=entity_path, ops=ops, report=report)
