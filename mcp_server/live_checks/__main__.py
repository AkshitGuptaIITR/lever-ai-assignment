"""`uv run python -m mcp_server.live_checks --all > test-output/live-checks.txt 2>&1`

Each check prints what it observed and a verdict. Credentials come from the environment, or from
the file named by GLPI_ENV_FILE, read inside this process; nothing secret is printed.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import sys
import traceback
from pathlib import Path

from mcp_server.config import ConfigError
from mcp_server.live_checks.common import Ctx, Result, say

CHECKS = [
    ("T1", "t01_location_scope"), ("T2", "t02_put_unreadable_ids"), ("T3", "t03_scope_recursion"),
    ("T4", "t04_paging"), ("T5", "t05_ticket_encoding"), ("T6", "t06_profiles"), ("T7", "t07_rights"),
    ("T8", "t08_expand_dropdowns"), ("T9", "t09_user_authorization"), ("T10", "t10_followups"),
]


async def main_async(only: set[str] | None) -> int:
    ctx = Ctx(log_dir=Path("logs") / "mcp")
    summary: list[tuple[str, Result]] = []
    try:
        for tid, modname in CHECKS:
            if only and tid not in only:
                continue
            mod = importlib.import_module(f"mcp_server.live_checks.{modname}")
            say(f"== {tid}: {mod.TITLE}")
            try:
                result = await mod.run(ctx)
            except ConfigError as exc:
                result = Result("INCONCLUSIVE", f"not configured: {exc}")
            except Exception as exc:  # noqa: BLE001  # a crashed check is reported, never hidden
                say("  " + traceback.format_exc().replace("\n", "\n  "))
                result = Result("INCONCLUSIVE", f"the check crashed: {type(exc).__name__}: {exc}")
            finally:
                await ctx.cleanup()
            say(f"  verdict: {result.verdict} - {result.meaning}")
            say()
            summary.append((tid, result))
    finally:
        await ctx.close()
    say("== summary")
    for tid, result in summary:
        say(f"{tid}: {result.verdict}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--only", help="comma separated, e.g. T1,T3")
    args = ap.parse_args()
    if not args.all and not args.only:
        ap.error("give --all or --only T1,T2")
    only = {x.strip().upper() for x in args.only.split(",")} if args.only else None
    return asyncio.run(main_async(only))


if __name__ == "__main__":
    sys.exit(main())
