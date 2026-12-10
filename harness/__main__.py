"""`uv run python -m harness status | golden` (docs/contract.md section 9.1)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .golden import GoldenError, LiveMcp, load_tasks, run_all, unfinished_state
from .status import run_status


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="harness")
    sub = p.add_subparsers(dest="cmd", required=True)

    st = sub.add_parser("status", help="list runs, or show one run in detail (never calls GLPI)")
    st.add_argument("--state-dir", default="state")
    st.add_argument("--transcripts-dir", default="transcripts")
    st.add_argument("--reports-dir", default="reports")
    st.add_argument("--run", metavar="RUN_ID")

    g = sub.add_parser("golden", help="load and run golden tasks")
    g.add_argument("--golden-dir", default="golden")
    g.add_argument("--state-dir", default="state")
    g.add_argument("--only", metavar="NN", help="run only the task with this id")
    g.add_argument("--transcripts-dir", default="transcripts")
    g.add_argument("--reports-dir", default="reports")
    g.add_argument("--out-file", default="test-output/golden.txt")
    g.add_argument("--step-timeout", type=float, default=1800.0, help="seconds before a step is killed and fails")
    g.add_argument("--list", action="store_true", help="validate and list the tasks, run nothing")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "status":
        code, text = run_status(Path(args.state_dir), Path(args.transcripts_dir), Path(args.reports_dir), args.run)
        print(text)
        return code

    try:
        tasks = load_tasks(args.golden_dir)
    except GoldenError as exc:
        print(f"golden: {exc}", file=sys.stderr)
        return 3
    if args.only:
        tasks = [t for t in tasks if t.id == args.only]
        if not tasks:
            print(f"golden: no task with id {args.only}", file=sys.stderr)
            return 3
    if args.list:
        for t in tasks:
            print(f"{t.id}  {t.name}  steps={len(t.steps)} asserts={len(t.asserts)} requires={list(t.requires) or '-'}")
        return 0
    unfinished = unfinished_state(args.state_dir)
    if unfinished:
        print(f"golden: refusing to start, {args.state_dir} holds unfinished run(s): {', '.join(unfinished)}", file=sys.stderr)
        return 3
    root = Path.cwd()
    mcp = LiveMcp(root / "logs" / "mcp")
    try:
        code, text = run_all(
            tasks, root=root, state_dir=Path(args.state_dir), transcripts_dir=Path(args.transcripts_dir),
            reports_dir=Path(args.reports_dir), out_dir=Path("test-output") / "golden", golden_dir=Path(args.golden_dir),
            mcp=mcp, out_file=Path(args.out_file), step_timeout_s=args.step_timeout)
    finally:
        mcp.close()
    print(text, end="")
    return code


if __name__ == "__main__":
    sys.exit(main())
