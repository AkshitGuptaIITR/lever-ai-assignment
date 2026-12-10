"""The ONE place that knows the shape of the read tools' results (docs/contract.md section 5).

Everything the runner and the audit read from `list_computers`, `list_discrepancy_tickets`,
`resolve_computer_values` and `session_info` goes through these functions. When the MCP teammate's
real shapes differ from the proposals below, the fix is here and nowhere else.

# Decision: shapes are PROPOSALS until the MCP interface drop (merge M1) pins them:
#   list_computers      -> result.computers = [{id, name, serial, entity_path, states_id, locations_id, users_id}]
#                          (raw ids, every page), plus empty_verified and total
#   list_discrepancy_tickets -> result.tickets = [{id, name?, content, followups: [{id, content}]}]
#   resolve_computer_values  -> result.states {name: id}, result.locations {name: id | {id, scope}},
#                               result.users {login: id}
#   session_info        -> result.entity_path, result.entity_id, result.writes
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


def session_entity(env: dict[str, Any]) -> tuple[str, int, int]:
    """(entity_path, entity_id, writes so far)."""
    r = _result("session_info", env)
    try:
        return r["entity_path"], int(r["entity_id"]), int(r.get("writes", 0))
    except (KeyError, TypeError, ValueError):
        raise ToolProblem("session_info", env, "no entity_path/entity_id in the result") from None


def session_writes(env: dict[str, Any]) -> int:
    return int(_result("session_info", env).get("writes", 0))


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


def resolve_args(states: list[str], locations: list[str], users: list[str]) -> dict[str, Any]:
    """Arguments for resolve_computer_values: the names the CSV uses. PROPOSAL, see the module note."""
    return {"states": sorted(states), "locations": sorted(locations), "users": sorted(users)}


def maps_from(env: dict[str, Any]) -> ValueMaps:
    r = _result("resolve_computer_values", env)
    locations: dict[str, LocationValue] = {}
    for name, v in (r.get("locations") or {}).items():
        if isinstance(v, dict):
            locations[name] = LocationValue(int(v["id"]), v.get("scope", "unproven"))
        else:
            # Decision: a bare id carries no proof, so it is unproven (fail closed, contract 5.3).
            locations[name] = LocationValue(int(v), "unproven")
    return ValueMaps(
        states={k: int(v) for k, v in (r.get("states") or {}).items()},
        locations=locations,
        users={k: int(v) for k, v in (r.get("users") or {}).items()},
    )


def tickets_from(env: dict[str, Any]) -> list[dict[str, Any]]:
    """Each ticket as {id, keys: [RECONKEY-...], item_markers: [RECONITEMS-...]} read from its content and followups."""
    r = _result("list_discrepancy_tickets", env)
    out = []
    for t in r.get("tickets", []):
        texts = [str(t.get("content") or ""), str(t.get("name") or "")]
        texts += [str(f.get("content") or "") for f in t.get("followups") or []]
        blob = "\n".join(texts)
        out.append({"id": t.get("id"), "keys": sorted(set(_RECONKEY.findall(blob))),
                    "item_markers": sorted(set(_RECONITEMS.findall(blob)))})
    return out
