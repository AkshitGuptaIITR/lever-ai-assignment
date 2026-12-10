"""T8: does expand_dropdowns return names for states and locations inventory.bot cannot read?"""

from __future__ import annotations

from mcp_server.live_checks.common import SCOPE_OF_ROLE, Ctx, Result, say

TITLE = "T8 expand_dropdowns names as inventory.bot"

WANT_STATES = {1, 2, 3, 4}
WANT_LOCATIONS = {9, 10, 12}


async def run(ctx: Ctx) -> Result:
    inv = await ctx.backend("inventory")
    scope = SCOPE_OF_ROLE["inventory"]
    raw = (await inv.list_items("Computer", scope)).items
    expanded = {r["id"]: r for r in (await inv.list_items("Computer", scope, expand_dropdowns=True)).items}
    maps: dict[str, dict[int, str]] = {"states_id": {}, "locations_id": {}}
    unusable: dict[str, set] = {"states_id": set(), "locations_id": set()}
    for row in raw:
        other = expanded.get(row["id"], {})
        for field in maps:
            rid, name = row.get(field), other.get(field)
            if isinstance(rid, int) and rid > 0:
                if isinstance(name, str) and name and not name.isdigit():
                    maps[field][rid] = name
                else:
                    unusable[field].add(rid)
    say(f"  - computers read: raw={len(raw)} expanded={len(expanded)}")
    say(f"  - states_id -> name: {dict(sorted(maps['states_id'].items()))}; ids without a usable name: {sorted(unusable['states_id'])}")
    say(f"  - locations_id -> name: {dict(sorted(maps['locations_id'].items()))}; ids without a usable name: {sorted(unusable['locations_id'])}")
    missing_s = WANT_STATES - set(maps["states_id"])
    missing_l = WANT_LOCATIONS - set(maps["locations_id"])
    if missing_s or missing_l:
        return Result("FAIL", f"no usable name for states {sorted(missing_s)} / locations {sorted(missing_l)}: apply the contract 5.3 fallback for those.")
    return Result("PASS", "names for states 1-4 and locations 9, 10 and 12 come back, so resolve_computer_values can build its maps from paired reads.")
