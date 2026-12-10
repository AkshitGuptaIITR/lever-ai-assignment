"""The ONE place that knows the shape of the tool results Agent B reads (docs/contract.md section 5.5, v3.1).

Everything the runner and the audit read from `session_info`, `list_entity_tree`, `list_computers`,
`list_discrepancy_tickets` and `resolve_computer_values` goes through these functions. If a tool's shape
changes, the fix is here and nowhere else.
"""

from __future__ import annotations

import re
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
    """Each ticket as {id, kind, keys: [RECONKEY-...], item_markers: [RECONITEMS-...]}.

    The tool returns `marker` and `items_markers`. Followup texts are also scanned, so an items marker that
    only a followup carries is still counted.
    """
    r = _result("list_discrepancy_tickets", env)
    out = []
    for t in r.get("tickets", []):
        # A followup is {id, items_marker} in the shared fixtures; its text field is accepted too.
        blob = "\n".join(
            " ".join(str(f.get(k) or "") for k in ("items_marker", "content")) if isinstance(f, dict) else str(f)
            for f in t.get("followups") or []
        )
        keys = set(_RECONKEY.findall(str(t.get("marker") or "")))
        items = {m for m in (t.get("items_markers") or []) if isinstance(m, str)} | set(_RECONITEMS.findall(blob))
        out.append({"id": t.get("id"), "kind": t.get("kind"), "keys": sorted(keys), "item_markers": sorted(items)})
    return out
