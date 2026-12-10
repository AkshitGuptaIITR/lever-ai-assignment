"""T7: does getFullSession expose the active profile's rights, for session_info.can_create?"""

from __future__ import annotations

from mcp_server.live_checks.common import Ctx, Result, say

TITLE = "T7 profile rights from getFullSession"

# Decision: GLPI's right names behind each can_create key. Suppliers are `contact_enterprise`,
# ITIL categories `itilcategory`. CREATE is bit 4 of the integer right.
RIGHT_OF = {"entity": "entity", "location": "location", "group": "group", "user": "user", "supplier": "contact_enterprise", "category": "itilcategory"}
CREATE = 4
# Decision: derived from the seed's integer rights (findings.md), where bit 4 is CREATE. inventory.bot's
# `user` right is 1055, which includes CREATE even though no inventory tool creates users.
EXPECTED = {"onboarding": {"entity": False, "location": True, "group": True, "user": True, "supplier": True, "category": True},
            "inventory": {"entity": False, "location": False, "group": False, "user": True, "supplier": False, "category": False}}


async def run(ctx: Ctx) -> Result:
    bad = []
    for role in ("onboarding", "inventory"):
        info = await (await ctx.backend(role)).whoami()
        say(f"  - {role}: alive={info.alive} profile={info.profile_name!r} active_entity={info.active_entity} recursive={info.recursive}")
        relevant = {k: info.rights.get(v) for k, v in RIGHT_OF.items()}
        say(f"    integer rights by can_create key: {relevant}")
        can_create = {k: (isinstance(v, int) and bool(v & CREATE)) for k, v in relevant.items()}
        say(f"    can_create (always all six keys): {can_create}")
        if any(v is None for v in relevant.values()):
            bad.append(f"{role}: right missing for {[k for k, v in relevant.items() if v is None]}")
        elif can_create != EXPECTED[role]:
            say(f"    NOTE differs from the seed's profile table {EXPECTED[role]}")
            bad.append(f"{role}: differs from the findings.md rights table")
    return Result("FAIL" if bad else "PASS", f"problems: {bad}" if bad else "the rights are exposed as integers and match the seed's profile table; can_create is derivable for both roles.")
