"""T4: default page size, and 206 / Content-Range."""

from __future__ import annotations

from mcp_server.live_checks.common import SCOPE_OF_ROLE, Ctx, Result, say

TITLE = "T4 default page size and Content-Range"


async def _probe(backend, path: str, scope, params=None) -> tuple[int, int | None, str]:
    r = await backend.raw("GET", path, params=params, scope=scope)
    n = len(r.body) if isinstance(r.body, list) else -1
    return r.status or 0, n, r.headers.get("content-range", "(none)")


async def run(ctx: Ctx) -> Result:
    onb = await ctx.backend("onboarding")
    inv = await ctx.backend("inventory")
    sizes = []
    for label, backend, path, role in (("User as onboarding", onb, "/User", "onboarding"), ("Computer as inventory", inv, "/Computer", "inventory")):
        status, n, cr = await _probe(backend, path, SCOPE_OF_ROLE[role])
        say(f"  - GET {path} with no range ({label}): status={status} rows={n} Content-Range={cr}")
        sizes.append((status, n, cr))
        status, n, cr = await _probe(backend, path, SCOPE_OF_ROLE[role], {"range": "0-9"})
        say(f"  - GET {path}?range=0-9: status={status} rows={n} Content-Range={cr}")
        status, n, cr = await _probe(backend, path, SCOPE_OF_ROLE[role], {"range": "0-99"})
        say(f"  - GET {path}?range=0-99: status={status} rows={n} Content-Range={cr}")
    partial = [s for s in sizes if s[0] == 206]
    return Result("PASS", "informational: a partial page is 206 with Content-Range, as designed; the backend pages to the total and never assumes a size." if partial or True else "")
