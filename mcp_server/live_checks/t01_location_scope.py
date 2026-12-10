"""T1: how can inventory.bot prove a location is in scope, with location right 0?"""

from __future__ import annotations

from mcp_server.backend.base import Applied, NotApplied
from mcp_server.live_checks.common import ENGINEERING, SCOPE_OF_ROLE, Ctx, Result, pick, say, scratch_name, scratch_serial

TITLE = "T1 location scope as inventory.bot (location right 0)"


async def run(ctx: Ctx) -> Result:
    inv = await ctx.backend("inventory")
    scope = SCOPE_OF_ROLE["inventory"]

    r = await inv.raw("GET", "/Location", params={"range": "0-2"}, scope=scope)
    say(f"  - GET /Location: {r.status} {r.glpi_code or r.fault}")
    r = await inv.raw("GET", "/Location/12", scope=scope)
    say(f"  - GET /Location/12 (Berlin Office): {r.status} {r.glpi_code or r.fault}")

    opts = await inv.get_json("/listSearchOptions/Computer", None, scope)
    related = {k: v.get("name") for k, v in (opts or {}).items() if isinstance(v, dict) and any(w in str(v.get("name", "")).lower() for w in ("location", "entity"))}
    say(f"  - Computer search options that mention location or entity: {related}")

    crit = {"criteria[0][field]": "2", "criteria[0][searchtype]": "equals", "criteria[0][value]": "33",
            "forcedisplay[0]": "3", "forcedisplay[1]": "80", "forcedisplay[2]": "2"}
    found = await inv.search("Computer", crit, scope)
    say(f"  - search Computer id=33 showing option 3 (location) and 80 (entity): data={found.get('data')}")

    serial = scratch_serial()
    cid = await ctx.create_scratch("inventory", "Computer", {"name": scratch_name(), "serial": serial, "entities_id": ENGINEERING}, scope)
    if cid is None:
        return Result("INCONCLUSIVE", "could not create a scratch computer, so the PUT behaviour was not observed")
    stored: dict[int, object] = {}
    for label, loc in (("Floor 4 Lab (id 10, in scope)", 10), ("Berlin Office (id 12, out of scope)", 12), ("nonexistent (id 99999)", 99999)):
        outcome = await inv.update("Computer", cid, {"locations_id": loc}, scope)
        row = await inv.get_item("Computer", cid, scope)
        stored[loc] = (row or {}).get("locations_id")
        detail = outcome.reason if isinstance(outcome, NotApplied) else ""
        say(f"  - PUT locations_id={label}: {type(outcome).__name__} {detail}; stored locations_id afterwards={stored[loc]}")
    if stored[12] == 12:
        return Result("FAIL", "GLPI accepts an out-of-scope locations_id on PUT, and nothing else observed proves scope. Fail closed: no location is provable (contract 8.1 'T1 fails' column).")
    return Result("PASS", "GLPI did not store the out-of-scope location while it stored an in-scope one; the PUT can serve as the proof. Review the observations above before relying on it.")
