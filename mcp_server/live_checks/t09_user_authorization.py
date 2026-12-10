"""T9: one POST /User with _profiles_id/_entities_id/_is_recursive creates the authorization; and is an authorization-less user listed anywhere?"""

from __future__ import annotations

from mcp_server.live_checks.common import ENGINEERING, SCOPE_OF_ROLE, Ctx, Result, say, scratch_name

TITLE = "T9 user + authorization in one POST"


async def run(ctx: Ctx) -> Result:
    onb = await ctx.backend("onboarding")
    scope = SCOPE_OF_ROLE["onboarding"]
    with_auth = await ctx.create_scratch("onboarding", "User", {"name": scratch_name(), "_profiles_id": 1, "_entities_id": ENGINEERING, "_is_recursive": 0}, scope)
    bare_login = scratch_name()
    bare = await ctx.create_scratch("onboarding", "User", {"name": bare_login}, scope)
    if with_auth is None or bare is None:
        return Result("INCONCLUSIVE", "could not create the scratch users")
    pu = await onb.list_subitems("User", with_auth, "Profile_User", scope)
    say(f"  - user #{with_auth} authorizations: {[{k: x.get(k) for k in ('profiles_id', 'entities_id', 'is_recursive')} for x in pu.items]}")
    one_post = any(x.get("profiles_id") == 1 and x.get("entities_id") == ENGINEERING for x in pu.items)
    for label, sc in (("Root recursive", (0, True)), ("Engineering (4) not recursive", (4, False)), ("Acme (1) recursive", (1, True))):
        listed = {r["id"] for r in (await onb.list_items("User", sc)).items}
        say(f"  - user without any authorization (#{bare}) listed under {label}: {bare in listed}; user with one (#{with_auth}) listed: {with_auth in listed}")
    return Result("PASS" if one_post else "FAIL", "one POST created the user and its authorization." if one_post else "the authorization was not created by the single POST; ensure_user needs another route.")
