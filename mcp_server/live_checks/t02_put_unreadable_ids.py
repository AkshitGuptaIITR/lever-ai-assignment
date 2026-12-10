"""T2: does PUT /Computer/:id accept a states_id or locations_id inventory.bot cannot read?"""

from __future__ import annotations

from mcp_server.backend.base import NotApplied
from mcp_server.live_checks.common import ENGINEERING, SCOPE_OF_ROLE, Ctx, Result, say, scratch_name, scratch_serial

TITLE = "T2 PUT states_id/locations_id the bot cannot read"


async def run(ctx: Ctx) -> Result:
    inv = await ctx.backend("inventory")
    scope = SCOPE_OF_ROLE["inventory"]
    cid = await ctx.create_scratch("inventory", "Computer", {"name": scratch_name(), "serial": scratch_serial(), "entities_id": ENGINEERING}, scope)
    if cid is None:
        return Result("INCONCLUSIVE", "could not create a scratch computer")
    outcome = await inv.update("Computer", cid, {"states_id": 2, "locations_id": 10}, scope)
    row = await inv.get_item("Computer", cid, scope)
    say(f"  - PUT states_id=2 and locations_id=10 in one request: {type(outcome).__name__} {outcome.reason if isinstance(outcome, NotApplied) else ''}")
    say(f"  - stored: states_id={(row or {}).get('states_id')} locations_id={(row or {}).get('locations_id')}")
    ok = (row or {}).get("states_id") == 2 and (row or {}).get("locations_id") == 10
    return Result("PASS" if ok else "FAIL", "update_computer can write both foreign keys it cannot read." if ok else "the write was refused or ignored, so update_computer cannot set these fields as inventory.bot.")
