"""Run an agent CLI as a subprocess for a golden step, and hard-kill it on a transcript event.

Only the agent is killed, as the evaluators will do. `Popen.kill()` is TerminateProcess on Windows and
SIGKILL elsewhere. The MCP server the agent launched sees its stdin close and exits by itself.
"""

from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agents.common.transcript import read_transcript

POLL_S = 0.05


@dataclass
class StepResult:
    argv: list[str]
    exit_code: int | None  # None: killed before it exited by itself
    killed: bool
    kill_missed: bool  # kill_on was set but the agent ended without producing the event
    timed_out: bool
    output: Path
    seconds: float


def _matches(event: dict[str, Any], name: str, match: str | None) -> bool:
    if event.get("event") != name:
        return False
    if match is None:
        return True
    # Decision: `match` is a substring test over the event's string fields, so `match: "ticket-"` selects
    # the op_start of a ticket op without the YAML needing to know the field names.
    return any(isinstance(v, str) and match in v for v in event.values())


def _counts(transcripts_dir: Path, name: str, match: str | None) -> dict[Path, int]:
    out: dict[Path, int] = {}
    if transcripts_dir.is_dir():
        for p in transcripts_dir.rglob("*.jsonl"):
            out[p] = sum(1 for e in read_transcript(p).events if _matches(e, name, match))
    return out


def run_step(
    argv: list[str],
    *,
    cwd: Path,
    output: Path,
    transcripts_dir: Path,
    env: dict[str, str] | None = None,
    kill_on: dict[str, Any] | None = None,
    timeout_s: float = 1800.0,
) -> StepResult:
    """Run `argv` with stdin closed and its output captured in `output`.

    `kill_on: {event, n, match}` counts only events written during this step (a resumed run appends to
    the same transcript, so events from earlier steps are the baseline).
    """
    output.parent.mkdir(parents=True, exist_ok=True)
    want = kill_on["event"] if kill_on else None
    n = int(kill_on.get("n", 1)) if kill_on else 0
    match = kill_on.get("match") if kill_on else None
    baseline = _counts(transcripts_dir, want, match) if kill_on else {}

    start = time.monotonic()
    killed = timed_out = False
    with open(output, "wb") as out:
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        while proc.poll() is None:
            if time.monotonic() - start > timeout_s:
                proc.kill()
                timed_out = True
                break
            if kill_on:
                now = _counts(transcripts_dir, want, match)
                if any(c - baseline.get(p, 0) >= n for p, c in now.items()):
                    proc.kill()
                    killed = True
                    break
            time.sleep(POLL_S)
        code = proc.wait()
    return StepResult(
        argv=argv,
        exit_code=None if (killed or timed_out) else code,
        killed=killed,
        kill_missed=bool(kill_on) and not killed and not timed_out,
        timed_out=timed_out,
        output=output,
        seconds=round(time.monotonic() - start, 2),
    )
