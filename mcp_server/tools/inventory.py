"""The inventory tools: list_computers, find_computers_by_serial, resolve_computer_values, update_computer.

All of them work in the session entity only (contract section 2): they take no entity_path.
"""

from __future__ import annotations

from typing import Any

from mcp_server.backend.base import Applied, BackendError, NotApplied, Unknown
from mcp_server.envelope import Envelope, ok, refused, unknown
from mcp_server.tools.common import LOOKUPS_AFTER_UNKNOWN, entity_path_of, flag, list_result, refusal_from_outcome, same
from mcp_server.tools.spec import ToolContext, ToolSpec, _object_schema

FIELDS = ("states_id", "locations_id", "users_id")  # the only fields update_computer may touch (contract 5.2)


async def _computers(ctx: ToolContext, *, expand: bool = False):
    # The session entity as the UI lists it (non-recursive); a template or a deleted row is not a computer here.
    result = await ctx.backend.list_items("Computer", (ctx.session_entity_id, False), expand_dropdowns=expand)
    rows = [r for r in result.items if same(r.get("entities_id"), ctx.session_entity_id) or expand]
    return [r for r in rows if not flag(r.get("is_deleted")) and not flag(r.get("is_template"))], result.empty_verified


def _computer(ctx: ToolContext, r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "name": r.get("name"),
        "serial": r.get("serial"),
        "entity_path": entity_path_of(ctx, r.get("entities_id")),
        "states_id": int(r.get("states_id") or 0),
        "locations_id": int(r.get("locations_id") or 0),
        "users_id": int(r.get("users_id") or 0),
    }


async def list_computers(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    rows, verified = await _computers(ctx)
    return list_result("computers", [_computer(ctx, r) for r in rows], verified)


async def find_computers_by_serial(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    rows, _ = await _computers(ctx)
    wanted = list(dict.fromkeys(args["serials"]))
    # Decision: GLPI's text search is a substring match ('SN10' also finds SN100 and SN1001), so the
    # entity's computers are listed once and compared for EQUALITY here, in code.
    matches = {s: [_computer(ctx, r) for r in rows if r.get("serial") == s] for s in wanted}
    return ok({"matches": matches, "total_computers": len(rows)})


async def _value_maps(ctx: ToolContext) -> dict[str, Any]:
    """Name -> id maps from paired raw and expand_dropdowns reads of the computers (contract 5.3, T8).

    inventory.bot cannot read States or Locations (right 0), so only values some computer already uses can be resolved.
    """
    raw, _ = await _computers(ctx)
    expanded = {int(r["id"]): r for r in (await _computers(ctx, expand=True))[0]}
    maps: dict[str, dict[str, int]] = {"states_id": {}, "locations_id": {}}
    unresolved: dict[str, set[int]] = {"states_id": set(), "locations_id": set()}
    for row in raw:
        other = expanded.get(int(row["id"]), {})
        for fld in maps:
            rid, name = row.get(fld), other.get(fld)
            if isinstance(rid, int) and rid > 0:
                if isinstance(name, str) and name and not name.isdigit():
                    maps[fld][name] = rid
                else:
                    unresolved[fld].add(rid)
    users = {u["login"]: u["id"] for u in await _users(ctx)}
    return {"states": maps["states_id"], "locations": maps["locations_id"], "users": users, "unresolved": {k: sorted(v) for k, v in unresolved.items()}}


async def _users(ctx: ToolContext) -> list[dict[str, Any]]:
    rows = (await ctx.backend.list_items("User", (ctx.session_entity_id, True))).items
    return [{"id": int(u["id"]), "login": u.get("name")} for u in rows if not flag(u.get("is_deleted"))]


async def resolve_computer_values(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    maps = await _value_maps(ctx)
    notes = [
        # Decision (live check T1): GLPI stores any locations_id on PUT and inventory.bot cannot read Locations,
        # so no location can be proven to be in scope. Fail closed: the proven list is always empty.
        "no location can be proven to be in scope as inventory.bot (live check T1); update_computer refuses every locations_id target",
        "only values some computer already uses can be resolved; any other value is reported, never guessed",
    ]
    return ok(
        {
            "states": maps["states"],
            "locations": maps["locations"],
            "locations_in_scope": [],
            "users": maps["users"],
            "unresolved_ids": maps["unresolved"],
            "notes": notes,
        }
    )


def _readback_values(row: dict[str, Any], fields: list[str]) -> dict[str, int]:
    return {f: int(row.get(f) or 0) for f in fields}


async def update_computer(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    computer_id = int(args["computer_id"])
    expected: dict[str, int] = dict(args.get("expected") or {})
    target: dict[str, int] = dict(args["target"])
    if not target:
        return refused("MISSING_REQUIRED_FIELD", "target holds no field to change", "give at least one of states_id, locations_id, users_id", {"fields": ["target"]})

    rows, _ = await _computers(ctx)
    row = next((r for r in rows if int(r["id"]) == computer_id), None)
    if row is None:
        return refused("NOT_FOUND", f"computer {computer_id} is not in the session entity's listing", "check the id against list_computers", {"computer_id": computer_id})

    # Resolve every target here, with the same rules as resolve_computer_values; never rely on an earlier call.
    if "locations_id" in target:
        return refused(
            "OUT_OF_SCOPE",
            f"locations_id {target['locations_id']} is not proven to be in scope",
            "inventory.bot cannot prove a location is in scope (live check T1: GLPI stores any locations_id); report it for a human",
            {"field": "locations_id"},
        )
    maps = None
    if "states_id" in target or "users_id" in target:
        maps = await _value_maps(ctx)
    if "states_id" in target and int(target["states_id"]) not in set(maps["states"].values()):
        return refused("NOT_FOUND", f"states_id {target['states_id']} is not a state any computer in this entity uses, so it cannot be resolved", "use resolve_computer_values for the known states", {"field": "states_id"})
    if "users_id" in target and int(target["users_id"]) not in set(maps["users"].values()):
        return refused("NOT_FOUND", f"users_id {target['users_id']} is not a user visible in this entity", "run the onboarding first, or correct the login", {"field": "users_id"})

    current = _readback_values(row, list(target))
    # Compare-and-set.
    if all(current[f] == int(target[f]) for f in target):
        return ok({"outcome": "already_applied", "computer_id": computer_id, "changed": []})
    for f in target:
        allowed = {int(target[f])} | ({int(expected[f])} if f in expected else set())
        if current[f] not in allowed:
            return refused(
                "CONFLICT",
                f"{f} is {current[f]}, neither the expected {expected.get(f)} nor the target {target[f]}",
                "re-plan against the current value",
                {"field": f, "current": current[f], "expected": expected.get(f), "target": target[f]},
            )
    changed = [f for f in target if current[f] != int(target[f])]
    payload = {f: int(target[f]) for f in changed}
    outcome = await ctx.backend.update("Computer", computer_id, payload, (ctx.session_entity_id, False))
    if isinstance(outcome, NotApplied):
        return refusal_from_outcome(outcome, what=f"computer {computer_id}")
    if isinstance(outcome, Unknown):
        # Updates are compare-and-set, so looking again is safe: if the values are now the target, it was applied.
        for _ in range(LOOKUPS_AFTER_UNKNOWN):
            now, _v = await _computers(ctx)
            fresh = next((r for r in now if int(r["id"]) == computer_id), None)
            if fresh is not None and _readback_values(fresh, changed) == payload:
                outcome = Applied(computer_id)
                break
        if not isinstance(outcome, Applied):
            return unknown(f"the update of computer {computer_id} got no answer and its fields do not hold the target yet", computer_id)
    # Readback: the entity listing, every written value present.
    for _ in range(3):
        now, _v = await _computers(ctx)
        fresh = next((r for r in now if int(r["id"]) == computer_id), None)
        if fresh is not None:
            match = _readback_values(fresh, changed) == payload
            rb = {"entity_path": ctx.entities.path_of(ctx.session_entity_id), "id": computer_id, "listed": True, "fields_match": match, "child_checked": None}
            return ok({"outcome": "applied", "computer_id": computer_id, "changed": changed}, readback=rb)
    return unknown(f"computer {computer_id} was updated but is missing from the entity's scoped listing", computer_id)


_ID = {"type": "integer", "minimum": 1}
# Decision: `expected` may hold 0 (the field is unset in GLPI), a `target` may not: clearing a field is not offered.
_EXPECTED = {"type": "object", "properties": {f: {"type": "integer", "minimum": 0} for f in FIELDS}, "additionalProperties": False}
_TARGET = {"type": "object", "properties": {f: _ID for f in FIELDS}, "additionalProperties": False}

SPECS = [
    ToolSpec("list_computers", "read", "The computers in the session entity, as the UI lists them, with raw ids for state, location and user.", _object_schema(), list_computers),
    ToolSpec("find_computers_by_serial", "read",
        "For each serial, the computers in the session entity whose serial EQUALS it (never a substring). Every requested serial is a key; an empty list means no match.",
        _object_schema({"serials": {"type": "array", "items": {"type": "string", "minLength": 1}, "minItems": 1}}, ["serials"]), find_computers_by_serial),
    ToolSpec("resolve_computer_values", "read",
        "Name to id maps for states, locations and users, built from the computers' own values (inventory.bot cannot read those dropdowns). No location is ever reported as proven in scope.",
        _object_schema(), resolve_computer_values),
    ToolSpec("update_computer", "write",
        "Compare-and-set update of states_id, locations_id and users_id of one computer. Writes only the fields that differ; a value that is neither the expected nor the target is a CONFLICT; already-applied is not written twice. Any locations_id target is refused OUT_OF_SCOPE.",
        _object_schema({"computer_id": _ID, "expected": _EXPECTED, "target": {**_TARGET, "minProperties": 1}}, ["computer_id", "target"]), update_computer),
]
