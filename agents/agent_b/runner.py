"""Agent B's run: check the entity, plan, ask once, finalise, audit (docs/contract.md section 8).

A deterministic Python program (decision U1). It reaches GLPI only through the MCP tools, via the
`ToolClient` it is given. Exit codes (contract section 9.1): 0 done, 2 declined, 3 refused at start,
4 unknown ops remain (resumable), 1 internal.
"""

from __future__ import annotations

import os
import sys
import traceback
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, TextIO

from agents.common.transcript import TranscriptWriter, mask, read_transcript, secret_values

from . import adapters, audit
from .checkpoint import CheckpointError, CheckpointStore, base_run_id
from .csvfile import CsvError, read_csv
from .finalise import finalise
from .planner import build_plan
from .question import ask, question_already_recorded, render_plan

ROLE = "inventory"
DEFAULT_ENTITY = "Root > Acme > India > Engineering"
EXIT_DONE, EXIT_INTERNAL, EXIT_DECLINED, EXIT_REFUSED, EXIT_UNKNOWN = 0, 1, 2, 3, 4


@dataclass
class Config:
    csv_path: Path
    answer: str | None = None  # "yes" | "no" | None (ask on stdin)
    state_dir: Path = Path("state")
    transcripts_dir: Path = Path("transcripts")
    reports_dir: Path = Path("reports")
    logs_dir: Path = Path("logs/mcp")
    # Decision: the entity is the agent's own configuration (env AGENT_B_ENTITY). The CSV's first line is
    # only checked against it, so the tenant never comes from the input file (contract section 8.1).
    entity: str = DEFAULT_ENTITY


class _Recorder:
    """Wraps tool calls into tool_call/tool_result events. Events made before the run_id is known are
    held and written right after run_start, so the transcript starts with run_start."""

    def __init__(self) -> None:
        self.writer: TranscriptWriter | None = None
        self._held: list[tuple[str, dict[str, Any]]] = []

    def emit(self, event: str, **fields: Any) -> None:
        if self.writer is None:
            self._held.append((event, fields))
        else:
            self.writer.emit(event, **fields)

    def attach(self, writer: TranscriptWriter, **run_start: Any) -> None:
        self.writer = writer
        writer.emit("run_start", **run_start)
        for event, fields in self._held:
            writer.emit(event, **fields)
        self._held.clear()

    def wrap(self, call: Callable[[str, dict], dict]) -> Callable[[str, dict], dict]:
        def recorded(tool: str, args: dict[str, Any]) -> dict[str, Any]:
            self.emit("tool_call", tool=tool, args=args)
            env = call(tool, args)
            self.emit("tool_result", tool=tool, envelope=env)
            return env

        return recorded


def _safe(text: object, limit: int = 400) -> str:
    """One line, masked, for stderr. Decision: nothing that reaches stderr (and so test-output/golden/*.txt, which the
    harness commits) is printed raw: values the process knows to be secret are replaced before the line is cut."""
    line = " ".join(str(text).split())
    return str(mask(line, secret_values()))[:limit]


# Decision: reads are safe to repeat, so the audit readback tries each of its three reads up to this many times
# before it gives up. Under injected 502s a single failure would otherwise end a finished run with exit 1.
READ_TRIES = 3


def _read_retry(read: Callable[[], Any]) -> Any:
    last: adapters.ToolProblem | None = None
    for _ in range(READ_TRIES):
        try:
            return read()
        except adapters.ToolProblem as exc:
            last = exc
    assert last is not None
    raise last


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def run(
    cfg: Config,
    connect_fn: Callable[..., Any],
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    try:
        csv_file = read_csv(cfg.csv_path)
    except CsvError as exc:
        print(_safe(f"refused: cannot read the CSV: {exc}"), file=err)
        return EXIT_REFUSED
    if csv_file.entity_path != cfg.entity:
        print(_safe(f"refused (OUT_OF_SCOPE): the CSV names '{csv_file.entity_path}' but this agent works in "
                    f"'{cfg.entity}'. Resolve: use the CSV for this entity, or start the agent for the other entity."), file=err)
        return EXIT_REFUSED

    rec = _Recorder()
    log_file = cfg.logs_dir / f"{ROLE}-{_utc_stamp()}-{os.getpid()}.jsonl"
    try:
        client = connect_fn(ROLE, cfg.entity, log_file=log_file)
    except Exception as exc:  # noqa: BLE001 - one sanitised line, never a traceback (it could carry environment detail)
        first = (str(exc).splitlines() or [""])[0]
        print(_safe(f"error: the MCP server could not be started ({type(exc).__name__}): {first}", 260), file=err)
        return EXIT_INTERNAL
    try:
        return _run(cfg, csv_file, client, rec, log_file, stdin, out, err)
    finally:
        if rec.writer is not None:
            rec.writer.close()
        client.close()


def _run(cfg, csv_file, client, rec: _Recorder, log_file, stdin, out, err) -> int:
    try:
        code = _body(cfg, csv_file, client, rec, log_file, stdin, out, err)
    except (adapters.ToolProblem, CheckpointError) as exc:
        # A read tool failed or the state is inconsistent. Nothing here is a lost write: those are
        # handled op by op in finalise and end as exit 4.
        print(_safe(f"error: {exc}"), file=err)
        code = EXIT_INTERNAL
    except Exception as exc:  # noqa: BLE001 - the run must end with a run_end event and exit 1
        # Decision: one masked line (type, where, first line of the message), never the traceback: a traceback prints
        # locals' reprs and request details unmasked. The transcript holds every tool call and result, masked.
        frames = traceback.extract_tb(exc.__traceback__)
        where = f" at {Path(frames[-1].filename).name}:{frames[-1].lineno}" if frames else ""
        print(_safe(f"internal error ({type(exc).__name__}){where}: {(str(exc).splitlines() or [''])[0]}"), file=err)
        code = EXIT_INTERNAL
    # Decision: run_end is written here and not in a `finally`, so a hard kill (a BaseException in the
    # kill-window tests, SIGKILL in real life) leaves no run_end, exactly as a real kill would.
    if rec.writer is not None:
        rec.emit("run_end", exit_code=code)
    return code


def _body(cfg, csv_file, client, rec: _Recorder, log_file, stdin, out, err) -> int:
    call = rec.wrap(client.call)
    store = CheckpointStore(cfg.state_dir)
    path, writes0 = adapters.session_entity(call("session_info", {}))
    # The server's own entity must be the CSV's entity, otherwise refuse before planning anything.
    if path != csv_file.entity_path:
        print(_safe(f"refused (OUT_OF_SCOPE): the server's session entity is '{path}', the CSV names "
                    f"'{csv_file.entity_path}'."), file=err)
        return EXIT_REFUSED
    entity_id = adapters.entity_id_from_tree(call("list_entity_tree", {}), path)

    base = base_run_id(entity_id, csv_file.sha256)
    cp = store.resumable(base)
    resumed = cp is not None
    if cp is None:
        nums = store.run_numbers(base)
        run_id = f"{base}-{(nums[-1] + 1) if nums else 1}"
    else:
        run_id = cp.run_id
    tpath = cfg.transcripts_dir / "agent-b" / f"{run_id}.jsonl"
    already_asked_hash = {e.get("plan_sha256") for e in read_transcript(tpath).events if e.get("event") == "question"}
    rec.attach(
        TranscriptWriter(tpath, run_id),
        agent="agent-b", role=ROLE, entity=path, resumed=resumed, server_log=str(log_file),
        args={"csv": str(cfg.csv_path), "answer": cfg.answer, "state_dir": str(cfg.state_dir)},
    )

    if cp is None:
        computers = adapters.computers_from(call("list_computers", {}))
        maps = adapters.maps_from(call("resolve_computer_values", {}))
        plan = build_plan(entity_id, path, csv_file.rows, computers, maps)
        cp = store.create(path, entity_id, csv_file.sha256, plan)
        assert cp.run_id == run_id
        rec.emit("phase", phase="planned", plan_sha256=cp.plan_sha256)

    if cp.phase in ("planned", "asked"):
        text = render_plan(run_id=run_id, entity_path=path, plan_sha256=cp.plan_sha256,
                           ops=cp.ops_plan, report=cp.plan_report)
        if cp.phase == "planned":
            cp.set_phase("asked")
            rec.emit("phase", phase="asked")
        # A kill before the answer was stored shows the same plan again, but the transcript
        # keeps exactly one `question` event for it (contract section 8.2).
        if cp.plan_sha256 not in already_asked_hash:
            rec.emit("question", text=text, plan_sha256=cp.plan_sha256)
        answer, source, raw = ask(text, answer_flag=cfg.answer, stdin=stdin, stdout=out)
        rec.emit("answer", answer=answer, source=source, raw=raw, plan_sha256=cp.plan_sha256)
        cp.record_answer(answer, source)
        rec.emit("phase", phase=cp.phase)
        if answer != "yes":
            writes = adapters.session_writes(call("session_info", {})) - writes0
            rep = audit.declined_report(run_id=run_id, entity_path=path, ops=cp.ops_plan, writes=writes)
            jp, _ = audit.write_reports(cfg.reports_dir, rep)
            rec.emit("report_written", path=str(jp), kind="declined")
            return EXIT_DECLINED

    res = finalise(cp, call, rec.emit)

    try:
        computers_after = _read_retry(lambda: adapters.computers_from(call("list_computers", {})))
        tickets_after = _read_retry(lambda: adapters.tickets_from(call("list_discrepancy_tickets", {})))
        writes = _read_retry(lambda: adapters.session_writes(call("session_info", {}))) - writes0
    except adapters.ToolProblem as exc:
        if not res.done:
            raise  # ops are still unknown: the run is unfinished and the error path says so
        # Decision: finalise is complete and the checkpoint is `done`; only the audit readback failed. The exit
        # code stays 1 (Lead decision) but the console line says what is and is not missing, so exit 1 is not
        # read as a failed finalise. A rerun starts run n+1, finds nothing to change, and writes its own audit.
        counts = ", ".join(f"{k} {v}" for k, v in sorted(cp.counts().items()))
        # Decision: the transcript's event set is closed (agents/common is Lead-owned), so this is a report_written
        # event of kind audit_failed with no path.
        rec.emit("report_written", path=None, kind="audit_failed", reason=_safe(exc, 200))
        print(f"run {run_id}: finalise is complete, the checkpoint is done (ops {counts}); only the audit report is "
              f"missing because the readback failed. Rerun to produce it; nothing will be applied twice.", file=out)
        print(_safe(f"error: audit readback failed after {READ_TRIES} tries: {exc}"), file=err)
        return EXIT_INTERNAL
    rep = audit.build_audit(
        run_id=run_id, entity_path=path, phase=cp.phase, ops=cp.ops_plan,
        op_status={o["op_id"]: cp.status(o["op_id"]) for o in cp.ops_plan},
        computers=computers_after, tickets=tickets_after, writes=writes,
        op_written={o["op_id"]: cp.written(o["op_id"]) for o in cp.ops_plan})
    jp, _ = audit.write_reports(cfg.reports_dir, rep)
    rec.emit("report_written", path=str(jp), kind="audit", all_match=rep["all_match"],
             written_not_matching=rep["written_not_matching"])
    counts = ", ".join(f"{k} {v}" for k, v in sorted(cp.counts().items()))
    print(f"run {run_id}: {cp.phase}; ops {counts}; writes {writes}; report {jp}", file=out)
    warn = audit.written_not_matching_line(rep)
    if warn:
        print(warn, file=out)  # exit stays 0: the run is complete and nothing can be retried (contract 9.1)
    return res.exit_code
