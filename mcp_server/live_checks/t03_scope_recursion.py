"""T3: does changeActiveEntities default is_recursive to false?"""

from __future__ import annotations

from mcp_server.live_checks.common import Ctx, Result, say

TITLE = "T3 changeActiveEntities default recursion"


async def _active(onb) -> dict:
    r = await onb.raw("GET", "/getFullSession")
    s = (r.body or {}).get("session", {}) if isinstance(r.body, dict) else {}
    return {"active_entity": s.get("glpiactive_entity"), "recursive_flag": s.get("glpiactive_entity_recursive"),
            "active_entities_count": len(s.get("glpiactiveentities") or [])}


async def run(ctx: Ctx) -> Result:
    onb = await ctx.backend("onboarding")
    omitted = await onb.raw("POST", "/changeActiveEntities", json={"entities_id": 1})
    say(f"  - POST changeActiveEntities {{entities_id: 1}} (no is_recursive): {omitted.status}")
    after_omit = await _active(onb)
    say(f"  - session afterwards: {after_omit}")
    explicit = await onb.raw("POST", "/changeActiveEntities", json={"entities_id": 1, "is_recursive": True})
    say(f"  - POST changeActiveEntities {{entities_id: 1, is_recursive: true}}: {explicit.status}")
    after_true = await _active(onb)
    say(f"  - session afterwards: {after_true}")
    onb.forget_scope()
    default_recursive = after_omit["active_entities_count"] > 1
    return Result(
        "PASS",
        ("The default is RECURSIVE here" if default_recursive else "The default is NOT recursive (one active entity)")
        + "; the backend sends is_recursive explicitly either way, so nothing depends on it.",
    )
