"""T10: can inventory.bot add an ITILFollowup to a ticket in Engineering and list its followups?"""

from __future__ import annotations

from mcp_server.backend.base import Applied, NotApplied
from mcp_server.live_checks.common import ENGINEERING, SCOPE_OF_ROLE, Ctx, Result, say, scratch_name

TITLE = "T10 ITILFollowup as inventory.bot"


async def run(ctx: Ctx) -> Result:
    inv = await ctx.backend("inventory")
    scope = SCOPE_OF_ROLE["inventory"]
    tid = await ctx.create_scratch("inventory", "Ticket", {"name": scratch_name(), "content": "T10 scratch ticket", "entities_id": ENGINEERING}, scope, cleanup_role="onboarding")
    if tid is None:
        return Result("INCONCLUSIVE", "could not create a scratch ticket")
    marker = "RECONITEMS-0123456789abcdef"
    outcome = await inv.create("ITILFollowup", {"itemtype": "Ticket", "items_id": tid, "content": f"{marker} followup"}, scope)
    say(f"  - POST /ITILFollowup: {type(outcome).__name__} {outcome.reason if isinstance(outcome, NotApplied) else ''}")
    if not isinstance(outcome, Applied):
        return Result("FAIL", "inventory.bot cannot add a followup; D8 needs another route.")
    listed = await inv.list_subitems("Ticket", tid, "ITILFollowup", scope)
    contents = [str(x.get("content")) for x in listed.items]
    say(f"  - GET /Ticket/{tid}/ITILFollowup: {len(listed.items)} followup(s), empty_verified={listed.empty_verified}, markers seen={[marker in c for c in contents]}")
    ok = any(marker in c for c in contents)
    return Result("PASS" if ok else "FAIL", "a followup can be added and listed under its ticket." if ok else "the followup was accepted but not listed; D8's lookup cannot rely on list_subitems.")
