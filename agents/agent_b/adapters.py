"""The ONE place that knows the shape of the tool results Agent B reads (docs/contract.md section 5.5, v3.1).

Everything the runner and the audit read from `session_info`, `list_entity_tree`, `list_computers`,
`list_discrepancy_tickets` and `resolve_computer_values` goes through these functions. If a tool's shape
changes, the fix is here and nowhere else.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .planner import Computer, LocationValue, ValueMaps

_RECONKEY = re.compile(r"RECONKEY-[0-9a-f]{16}")
_RECONITEMS = re.compile(r"RECONITEMS-[0-9a-f]{16}")


class ToolProblem(Exception):
    """A read tool did not answer `ok` (or answered something we cannot use). Carries the envelope."""

    def __init__(self, tool: str, envelope: dict[str, Any], why: str) -> None:
        super().__init__(f"{tool}: {why}")
        self.tool = tool
        self.envelope = envelope


def _result(tool: str, env: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(env, dict) or env.get("status") != "ok":
        code = env.get("code") if isinstance(env, dict) else None
        reason = env.get("reason") if isinstance(env, dict) else None
        raise ToolProblem(tool, env if isinstance(env, dict) else {}, f"{(env or {}).get('status') if isinstance(env, dict) else env}"
                          f"{' ' + code if code else ''}: {reason}")
    return env.get("result") or {}


def session_entity(env: dict[str, Any]) -> tuple[str, int]:
    """(entity_path in input spelling, writes so far). session_info has no entity id (section 5.5)."""
    r = _result("session_info", env)
    try:
        return r["entity_path"], int(r.get("writes", 0))
    except (KeyError, TypeError, ValueError):
        raise ToolProblem("session_info", env, "no entity_path in the result") from None


def session_writes(env: dict[str, Any]) -> int:
    return int(_result("session_info", env).get("writes", 0))


def entity_id_from_tree(env: dict[str, Any], entity_path: str) -> int:
    """The id of the session entity, from list_entity_tree (the session subtree, paths in input spelling)."""
    for e in _result("list_entity_tree", env).get("entities", []):
        if e.get("path") == entity_path:
            return int(e["id"])
    raise ToolProblem("list_entity_tree", env, f"the session entity '{entity_path}' is not in the tree it returned")


def computers_from(env: dict[str, Any]) -> list[Computer]:
    r = _result("list_computers", env)
    # An empty list is only "none" when the server verified it (contract section 3, Empty reads).
    if not r.get("computers") and not r.get("empty_verified"):
        raise ToolProblem("list_computers", env, "empty list that the server did not verify")
    try:
        return [
            Computer(int(c["id"]), c.get("name"), c.get("serial"), int(c.get("states_id") or 0),
                     int(c.get("locations_id") or 0), int(c.get("users_id") or 0))
            for c in r.get("computers", [])
        ]
    except (KeyError, TypeError, ValueError):
        raise ToolProblem("list_computers", env, "a computer row has no usable id or values") from None


def maps_from(env: dict[str, Any]) -> ValueMaps:
    """resolve_computer_values takes no arguments and returns name -> id maps (section 5.5).

    `locations_in_scope` lists the locations proven to be in scope (ids or names). While T1 fails it is empty,
    so every location is `unproven` and no location is ever written. `out` is never produced: no tool proves
    that a location is outside the session entity.
    """
    r = _result("resolve_computer_values", env)
    # Decision: an empty answer is not "nothing can be resolved". An expired session answers an empty body, and the
    # plan would then file every row as unresolved_value. The tool carries no empty_verified, so an empty `states`
    # (every entity has some) or an entirely empty result is a transient refusal unless the server says verified.
    # A map that is empty on its own for locations or users is legitimate (an entity can have none) and is kept.
    if not r.get("empty_verified") and (not r.get("states") or not (r.get("locations") or r.get("users"))):
        raise ToolProblem("resolve_computer_values", env, "empty states or an empty result that the server did not verify")
    proven = {str(x) for x in (r.get("locations_in_scope") or [])}
    locations = {
        name: LocationValue(int(i), "in" if (str(i) in proven or name in proven) else "unproven")
        for name, i in (r.get("locations") or {}).items()
    }
    return ValueMaps(
        states={k: int(v) for k, v in (r.get("states") or {}).items()},
        locations=locations,
        users={k: int(v) for k, v in (r.get("users") or {}).items()},
    )


def tickets_from(env: dict[str, Any]) -> list[dict[str, Any]]:
    """Each ticket as {id, kind, keys: [RECONKEY-...], item_markers: [RECONITEMS-...], item_marker_counts: {marker: n}}.

    `item_marker_counts` is how many times each items marker appears IN THAT TICKET (its body and its followups).
    A count above 1 is a double create (two followups for the same item set), which a set would hide.
    """
    r = _result("list_discrepancy_tickets", env)
    # An empty ticket list is only "none" when the server verified it (contract section 3, Empty reads).
    if not r.get("tickets") and not r.get("empty_verified"):
        raise ToolProblem("list_discrepancy_tickets", env, "empty list that the server did not verify")
    out = []
    for t in r.get("tickets", []):
        # Decision: the real tool's `items_markers` is the body's markers PLUS one per followup, duplicates kept
        # (mcp_server/tools/tickets.py); the shared fixture lists the body's only. Counting the followups on their
        # own as well, and taking the larger count per marker, reads both shapes without counting a followup twice.
        body = [m for m in (t.get("items_markers") or []) if isinstance(m, str)]
        followup_markers: list[str] = []
        for f in t.get("followups") or []:
            if isinstance(f, dict):
                found = set(_RECONITEMS.findall(str(f.get("content") or "")))
                if isinstance(f.get("items_marker"), str):
                    found.add(f["items_marker"])
            else:
                found = set(_RECONITEMS.findall(str(f)))
            followup_markers.extend(sorted(found))  # one followup carries a marker at most once
        a, b = Counter(body), Counter(followup_markers)
        counts = {m: max(a[m], b[m]) for m in sorted(set(a) | set(b))}
        keys = set(_RECONKEY.findall(str(t.get("marker") or "")))
        out.append({"id": t.get("id"), "kind": t.get("kind"), "keys": sorted(keys),
                    "item_markers": sorted(counts), "item_marker_counts": counts})
    return out
