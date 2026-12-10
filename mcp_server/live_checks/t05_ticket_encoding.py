"""T5: does GLPI HTML-encode ticket content?"""

from __future__ import annotations

from mcp_server.live_checks.common import ENGINEERING, SCOPE_OF_ROLE, Ctx, Result, say, scratch_name

TITLE = "T5 ticket content encoding"

SAMPLE = "RECONKEY-0123456789abcdef | a > b < c & d 'q' \"z\""


async def run(ctx: Ctx) -> Result:
    inv = await ctx.backend("inventory")
    scope = SCOPE_OF_ROLE["inventory"]
    tid = await ctx.create_scratch("inventory", "Ticket", {"name": scratch_name(), "content": SAMPLE, "entities_id": ENGINEERING}, scope, cleanup_role="onboarding")
    if tid is None:
        return Result("INCONCLUSIVE", "could not create a scratch ticket as inventory.bot")
    row = await inv.get_item("Ticket", tid, scope)
    stored = (row or {}).get("content")
    listed = next((r for r in (await inv.list_items("Ticket", scope)).items if r.get("id") == tid), None)
    say(f"  - sent:   {SAMPLE!r}")
    say(f"  - by id:  {stored!r}")
    say(f"  - listed: {(listed or {}).get('content')!r}")
    encoded = stored != SAMPLE
    return Result("PASS", ("GLPI stores ticket content HTML-encoded" if encoded else "GLPI stores ticket content unchanged") + "; the markers are hex only, so exact comparison works either way.")
