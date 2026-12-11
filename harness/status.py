"""`harness status`: runs, phases, op counts and where their files are (docs/contract.md section 9.1).

Reads checkpoints, reports and transcripts only. It never calls GLPI or the proxy.
With --run it also prints the last 20 events and the last non-ok envelope with its reason, so a
failed run can be read without opening the file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agents.agent_b.checkpoint import CheckpointError, CheckpointStore
from agents.common.transcript import read_transcript

AGENTS = ("agent-a", "agent-b")
LAST_EVENTS = 20


@dataclass
class RunInfo:
    agent: str
    run_id: str
    phase: str
    counts: dict[str, int] = field(default_factory=dict)
    report: Path | None = None
    transcript: Path | None = None
    note: str | None = None  # why a row is incomplete (an unreadable checkpoint, a torn transcript)


def _transcript_phase(path: Path) -> tuple[str, str | None]:
    """Agent A keeps no checkpoint: its phase is read from the transcript's last events."""
    tr = read_transcript(path)
    note = "torn last line dropped" if tr.dropped_tail else None
    ends = [e for e in tr.events if e.get("event") == "run_end"]
    if ends:
        return f"ended (exit {ends[-1].get('exit_code')})", note
    return ("started, no run_end (still running, or killed)" if tr.events else "empty"), note


def _report_path(reports_dir: Path, agent: str, run_id: str) -> Path | None:
    for ext in ("json", "md"):
        p = reports_dir / agent / f"{run_id}.{ext}"
        if p.exists():
            return p
    return None


def collect_runs(state_dir: Path, transcripts_dir: Path, reports_dir: Path) -> list[RunInfo]:
    runs: dict[tuple[str, str], RunInfo] = {}
    store = CheckpointStore(state_dir)
    if store.dir.is_dir():
        for p in sorted(store.dir.glob("b-*.json")):
            try:
                cp = store.load(p.stem)
                info = RunInfo("agent-b", cp.run_id, cp.phase, cp.counts())
            except CheckpointError as exc:
                info = RunInfo("agent-b", p.stem, "unreadable checkpoint", note=str(exc))
            runs[("agent-b", info.run_id)] = info
    for agent in AGENTS:
        d = transcripts_dir / agent
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.jsonl")):
            info = runs.get((agent, p.stem))
            if info is None:
                phase, note = _transcript_phase(p)
                info = runs[(agent, p.stem)] = RunInfo(agent, p.stem, phase, note=note)
            info.transcript = p
    for (agent, run_id), info in runs.items():
        info.report = _report_path(reports_dir, agent, run_id)
    return sorted(runs.values(), key=lambda r: (r.agent, r.run_id))


def last_bad_envelope(events: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The last tool_result whose envelope is not `ok`, with the tool name and its reason."""
    for e in reversed(events):
        if e.get("event") != "tool_result":
            continue
        # Decision: the envelope sits under `envelope`; `result` is accepted for transcripts written by Agent A.
        env = e.get("envelope", e.get("result"))
        if isinstance(env, dict) and env.get("status") != "ok":
            return {"seq": e.get("seq"), "tool": e.get("tool"), "status": env.get("status"),
                    "code": env.get("code"), "reason": env.get("reason"), "resolve_hint": env.get("resolve_hint")}
    return None


def _brief(e: dict[str, Any]) -> str:
    skip = {"ts", "run_id", "pid", "seq", "event"}
    body = json.dumps({k: v for k, v in e.items() if k not in skip}, ensure_ascii=False, default=str)
    if len(body) > 160:
        body = body[:157] + "..."
    return f"  {e.get('seq', '?'):>4} {e.get('ts', '')} {e.get('event', '?'):<16} {body}"


def format_runs(runs: list[RunInfo]) -> str:
    if not runs:
        return "no runs found"
    out = []
    for r in runs:
        counts = ", ".join(f"{k}={v}" for k, v in sorted(r.counts.items())) or "-"
        out.append(f"{r.agent}  {r.run_id}  phase: {r.phase}")
        out.append(f"    ops: {counts}")
        out.append(f"    report: {r.report or '-'}")
        out.append(f"    transcript: {r.transcript or '-'}")
        if r.note:
            out.append(f"    note: {r.note}")
    return "\n".join(out)


def format_run_detail(info: RunInfo) -> str:
    out = [f"run {info.run_id} ({info.agent}), phase: {info.phase}"]
    if info.transcript is None:
        out.append("no transcript found for this run")
        return "\n".join(out)
    tr = read_transcript(info.transcript)
    if tr.dropped_tail:
        out.append("note: the last line of the transcript was torn (a killed writer) and is left out")
    if tr.bad_lines:
        out.append(f"warning: malformed transcript lines {tr.bad_lines}")
    out.append(f"last {min(LAST_EVENTS, len(tr.events))} of {len(tr.events)} events:")
    out += [_brief(e) for e in tr.events[-LAST_EVENTS:]]
    bad = last_bad_envelope(tr.events)
    if bad is None:
        out.append("last non-ok envelope: none")
    else:
        out.append(
            f"last non-ok envelope: seq {bad['seq']}, tool {bad['tool']}, status {bad['status']}"
            + (f", code {bad['code']}" if bad["code"] else "")
        )
        out.append(f"  reason: {bad['reason']}")
        if bad["resolve_hint"]:
            out.append(f"  would resolve it: {bad['resolve_hint']}")
    return "\n".join(out)


def run_status(state_dir: Path, transcripts_dir: Path, reports_dir: Path, run_id: str | None) -> tuple[int, str]:
    runs = collect_runs(state_dir, transcripts_dir, reports_dir)
    if run_id is None:
        return 0, format_runs(runs)
    matches = [r for r in runs if r.run_id == run_id]
    if not matches:
        return 1, f"no run {run_id} under {state_dir} or {transcripts_dir}"
    return 0, "\n\n".join(format_run_detail(m) for m in matches)
