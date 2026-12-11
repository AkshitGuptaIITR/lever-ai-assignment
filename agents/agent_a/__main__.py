"""CLI: uv run python -m agents.agent_a run --workbook workbook.xlsx [--state-dir DIR]

Exit codes (contract section 9.1): 0 done, 3 refused at start (unreadable input, entity mismatch),
4 `unknown` rows remain, 1 internal. 2 (declined) is Agent B's.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from agents.agent_a import runner


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="agents.agent_a")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="reconcile the workbook against GLPI")
    p.add_argument("--workbook", required=True, type=Path)
    # Decision: accepted so the harness can pass the same flags to both agents; Agent A keeps no
    # checkpoint (a second run is idempotent because GLPI is the truth), so it is unused.
    p.add_argument("--state-dir", type=Path, default=None)
    args = ap.parse_args(argv)

    # Decision: the entity is this agent's own configuration; the workbook never sets it.
    entity = os.environ.get("AGENT_A_ENTITY", runner.DEFAULT_ENTITY)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    log_file = Path(os.environ.get("GLPI_MCP_LOG_FILE") or f"logs/mcp/{runner.ROLE}-{stamp}-{os.getpid()}.jsonl")

    if not args.workbook.is_file():
        print(f"agent-a: workbook not found: {args.workbook}", file=sys.stderr)
        return runner.EXIT_REFUSED_AT_START

    from mcp_server.client import connect  # imported late: offline tests never start a server

    try:
        client = connect(runner.ROLE, entity, log_file=log_file)
    except Exception as exc:  # Decision: one sanitised line; the server log holds the detail.
        print(f"agent-a: cannot start the MCP server: {type(exc).__name__}", file=sys.stderr)
        return runner.EXIT_INTERNAL
    try:
        return runner.run(
            client, args.workbook, entity=entity, server_log=str(log_file),
            argv=["run", "--workbook", str(args.workbook)],
        )
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
