"""T6: can onboarding.bot grant Self-Service, Technician and Admin?"""

from __future__ import annotations

from mcp_server.backend.base import NotApplied
from mcp_server.live_checks.common import SCOPE_OF_ROLE, Ctx, Result, say, scratch_name

TITLE = "T6 granting profiles as onboarding.bot"

PROFILES = ((1, "Self-Service"), (6, "Technician"), (3, "Admin"))
BOT_PROFILE = 9  # "Onboarding admin"


def _int_rights(body: dict) -> dict[str, int]:
    """GLPI returns each right as a numeric string ('1055'); coerce, skip everything that is not a right."""
    skip = {"id", "entities_id", "is_recursive", "is_default", "ticket_status", "change_status", "problem_status"}
    out: dict[str, int] = {}
    for k, v in body.items():
        if k in skip or isinstance(v, bool):
            continue
        if isinstance(v, int):
            out[k] = v
        elif isinstance(v, str) and v.lstrip("-").isdigit():
            out[k] = int(v)
    return out


def _pick_pu(x: dict) -> dict:
    return {k: x.get(k) for k in ("profiles_id", "entities_id", "is_recursive")}


async def run(ctx: Ctx) -> Result:
    onb = await ctx.backend("onboarding")
    scope = SCOPE_OF_ROLE["onboarding"]

    # Does a comparison of the integer rights predict which profiles the bot can grant? GLPI only
    # lets a user grant a profile whose rights it holds itself; the observation below tests it.
    bot = (await onb.raw("GET", f"/Profile/{BOT_PROFILE}", scope=scope)).body
    bot_rights = _int_rights(bot) if isinstance(bot, dict) else {}
    predicted: dict[int, bool] = {}
    for pid, label in PROFILES:
        body = (await onb.raw("GET", f"/Profile/{pid}", scope=scope)).body
        rights = _int_rights(body) if isinstance(body, dict) else {}
        uncovered = {k: (v, bot_rights.get(k, 0)) for k, v in rights.items() if v & ~bot_rights.get(k, 0)}
        predicted[pid] = not uncovered
        say(f"  - profile {pid} {label}: rights not covered by the bot's profile {BOT_PROFILE} (profile, bot): {uncovered or 'none'}")

    failures = []
    for pid, label in PROFILES:
        uid = await ctx.create_scratch("onboarding", "User", {"name": scratch_name(), "_profiles_id": pid, "_entities_id": 1, "_is_recursive": 1}, scope)
        if uid is None:
            say(f"  - {label} (profile {pid}) in one POST /User: user was NOT created")
            failures.append(label)
            continue
        pu = (await onb.list_subitems("User", uid, "Profile_User", scope)).items
        got = any(x.get("profiles_id") == pid and x.get("entities_id") == 1 and bool(x.get("is_recursive")) for x in pu)
        say(f"  - {label} (profile {pid}) at Acme, recursive, in one POST /User: HTTP success, authorizations={[_pick_pu(x) for x in pu]} -> {'granted' if got else 'NOT GRANTED (silently replaced)'}")
        say(f"    prediction from the rights comparison: {'grantable' if predicted[pid] else 'not grantable'}; matches the observation: {predicted[pid] == got}")
        if not got:
            failures.append(label)
            outcome = await onb.create("Profile_User", {"users_id": uid, "profiles_id": pid, "entities_id": 1, "is_recursive": 1}, scope)
            say(f"    same grant as a separate POST /Profile_User: {type(outcome).__name__} {getattr(outcome, 'glpi_code', '')} {outcome.reason if isinstance(outcome, NotApplied) else ''}")
    if failures:
        return Result(
            "FAIL",
            f"not granted: {failures}. GLPI answers the one-POST create with success and silently gives the user the default profile instead, so ensure_user must read the authorization back and refuse. The integer-rights comparison above does NOT predict it (it called Technician grantable), so the readback is the only reliable detector.",
        )
    return Result("PASS", "all three profiles were granted at Acme, recursive, by one POST each.")
