"""Finalise: run the approved plan's ops, crash-safe (docs/contract.md section 8.3, design 3.5).

Why a kill cannot duplicate anything: the checkpoint only orders the work, GLPI decides what is done.
An update is compare-and-set (a repeat returns `already_applied`), and a ticket is looked up by its
marker in GLPI before every create (a repeat returns `matched_existing`). So a kill before op_start,
after the write but before the checkpoint, or after the checkpoint, all end the same way on restart.

Per op that is not final: `op_start` event, the tool call, the status saved in the checkpoint, and only
then the `op_result` event. A kill therefore leaves, at worst, an `op_start` with no `op_result`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .checkpoint import Checkpoint

Call = Callable[[str, dict[str, Any]], dict[str, Any]]
Emit = Callable[..., Any]

# Decision: a refusal that proves nothing about GLPI's state (the server could not reach GLPI, or the
# session could not start) is stored as `unknown`, not `refused`. `refused` is final, so storing these as
# refused would let a run end `done` with an op never applied. As `unknown` the op is retried once at the
# end and then ends the run with exit 4, resumable.
TRANSIENT_CODES = frozenset({"UPSTREAM_UNAVAILABLE", "SESSION_FAILED", "INTERNAL"})


@dataclass
class FinaliseResult:
    done: bool
    counts: dict[str, int]

    @property
    def exit_code(self) -> int:
        return 0 if self.done else 4  # contract section 9.1: 4 = unknown ops remain, the run stays resumable


def tool_call_for(op: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    if op["kind"] == "update_computer":
        return "update_computer", {"computer_id": op["computer_id"], "expected": op["expected"], "target": op["target"]}
    if op["kind"] == "ticket":
        return "ensure_discrepancy_ticket", {"kind": op["ticket_kind"], "title": op["title"], "items": op["items"]}
    raise ValueError(f"unknown op kind {op['kind']!r}")


def status_from_envelope(op: dict[str, Any], env: dict[str, Any]) -> tuple[str, int | None]:
    """Map a contract section 3 envelope to a checkpoint op status and the GLPI id, if any."""
    status = env.get("status") if isinstance(env, dict) else None
    if status == "ok":
        result = env.get("result") or {}
        outcome = result.get("outcome")
        gid = result.get("id", result.get("ticket_id", result.get("computer_id")))
        # Decision: only an outcome the contract names is final. An `ok` envelope with an outcome we do not know (or
        # none) proves nothing about the record, so it is `unknown` (retried once, exit 4 if it stays), never `applied`.
        if op["kind"] == "update_computer":
            if outcome in ("applied", "already_applied"):
                return outcome, gid
            return "unknown", gid
        if outcome == "created":
            return "applied", gid
        if outcome in ("matched_existing", "followup_added"):
            return outcome, gid
        return "unknown", gid
    if status == "refused":
        code = env.get("code")
        if code in TRANSIENT_CODES:
            return "unknown", None
        if code == "CONFLICT":
            # Decision: a CONFLICT whose details say written true means the record exists but the readback
            # disagreed (contract 4.3). It is final, never retried, and its id is kept. It is not `applied`.
            details = env.get("details") if isinstance(env.get("details"), dict) else {}
            return "conflict", (details.get("id") if details.get("written") is True else None)
        return "refused", None
    if status == "unknown":
        gid = env.get("glpi_id")
        return "unknown", gid
    return "unknown", None  # a malformed envelope proves nothing


def written_from_envelope(env: dict[str, Any]) -> bool | None:
    """For a CONFLICT: did GLPI commit the write (details.written)? None when the envelope does not say."""
    if isinstance(env, dict) and env.get("status") == "refused" and env.get("code") == "CONFLICT":
        details = env.get("details") if isinstance(env.get("details"), dict) else {}
        w = details.get("written")
        return w if isinstance(w, bool) else None
    return None


def _run_op(cp: Checkpoint, op: dict[str, Any], call: Call, emit: Emit) -> str:
    op_id = op["op_id"]
    emit("op_start", op_id=op_id, kind=op["kind"])
    tool, args = tool_call_for(op)
    env = call(tool, args)
    status, gid = status_from_envelope(op, env)
    written = written_from_envelope(env)
    cp.record_op(op_id, status, gid, written=written)
    emit("op_result", op_id=op_id, status=status, glpi_id=gid, **({} if written is None else {"written": written}))
    return status


def finalise(cp: Checkpoint, call: Call, emit: Emit) -> FinaliseResult:
    """Run every op that is not final, retry the unknown ones once, and finish the run if all are final.

    The caller has already checked that the run is approved (or finalising, on a resume).
    """
    if cp.phase == "approved":
        cp.set_phase("finalising")
        emit("phase", phase="finalising")
    elif cp.phase != "finalising":
        raise ValueError(f"finalise needs an approved or finalising run, not {cp.phase}")

    for op in cp.pending_ops():
        _run_op(cp, op, call, emit)
    # Unknown ops are retried once more at the end. Safe for the same reason as a resume.
    for op in [o for o in cp.ops_plan if cp.status(o["op_id"]) == "unknown"]:
        _run_op(cp, op, call, emit)

    if cp.all_final():
        cp.set_phase("done")
        emit("phase", phase="done")
        return FinaliseResult(True, cp.counts())
    return FinaliseResult(False, cp.counts())
