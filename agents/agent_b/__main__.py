"""`uv run python -m agents.agent_b run --csv inventory.csv [--answer yes|no] [--state-dir DIR]`."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .runner import DEFAULT_ENTITY, Config, run


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="agents.agent_b")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="reconcile the computers of one entity against a CSV")
    r.add_argument("--csv", required=True, type=Path)
    r.add_argument("--answer", choices=("yes", "no"), help="answer the single question (harness and golden runs)")
    r.add_argument("--state-dir", type=Path, default=Path("state"))
    r.add_argument("--transcripts-dir", type=Path, default=Path("transcripts"))
    r.add_argument("--reports-dir", type=Path, default=Path("reports"))
    args = p.parse_args(argv)

    # Imported here so `--help` and the unit tests do not need the MCP package.
    from mcp_server.client import connect

    cfg = Config(
        csv_path=args.csv, answer=args.answer, state_dir=args.state_dir,
        transcripts_dir=args.transcripts_dir, reports_dir=args.reports_dir,
        entity=os.environ.get("AGENT_B_ENTITY", DEFAULT_ENTITY),
    )
    return run(cfg, connect)


if __name__ == "__main__":
    sys.exit(main())
