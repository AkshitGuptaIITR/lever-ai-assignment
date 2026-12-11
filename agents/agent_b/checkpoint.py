"""Checkpoint store and run lifecycle (docs/contract.md section 8.3).

`<state-dir>/agent-b/<run_id>.json`, written atomically after every status change. GLPI is the truth:
the checkpoint only orders the work, so a stale or lost write here can never cause a duplicate in GLPI.

    planned -> asked -> approved -> finalising -> done
                  \\-> declined
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from agents.common.jsonio import atomic_write_json, sha256_hex

from .planner import Plan, plan_sha256

SCHEMA = 2
PHASES = ("planned", "asked", "approved", "declined", "finalising", "done")
RESUMABLE = frozenset({"planned", "asked", "approved", "finalising"})

# Decision: transitions are checked, so a bug in the runner cannot silently skip the human question.
_TRANSITIONS: dict[str, frozenset[str]] = {
    "planned": frozenset({"asked"}),
    "asked": frozenset({"approved", "declined"}),
    "approved": frozenset({"finalising"}),
    "finalising": frozenset({"done"}),
    "declined": frozenset(),
    "done": frozenset(),
}

OP_STATUSES = ("pending", "applied", "already_applied", "matched_existing", "followup_added", "unknown", "conflict", "refused")
NON_FINAL = frozenset({"pending", "unknown"})
FINAL = frozenset(OP_STATUSES) - NON_FINAL

_RUN_RE = re.compile(r"^(b-[0-9a-f]{12})-(\d+)$")


class CheckpointError(RuntimeError):
    """The checkpoint is unreadable or inconsistent. The runner maps it to exit code 1."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def base_run_id(entity_id: int, csv_sha256: str) -> str:
    return "b-" + sha256_hex(f"{entity_id}|{csv_sha256}")[:12]


class Checkpoint:
    def __init__(self, path: Path, data: dict[str, Any], clock: Callable[[], str] = _utc_now) -> None:
        self.path = path
        self.data = data
        self._clock = clock

    # --- read access ---------------------------------------------------------------------------
    @property
    def run_id(self) -> str:
        return self.data["run_id"]

    @property
    def phase(self) -> str:
        return self.data["phase"]

    @property
    def plan_sha256(self) -> str:
        return self.data["plan_sha256"]

    @property
    def ops_plan(self) -> list[dict[str, Any]]:
        return self.data["plan"]

    @property
    def plan_report(self) -> dict[str, Any]:
        return self.data["plan_report"]

    @property
    def approval(self) -> dict[str, Any] | None:
        return self.data.get("approval")

    def status(self, op_id: str) -> str:
        return self.data["ops"][op_id]["status"]

    def op_state(self, op_id: str) -> dict[str, Any]:
        return dict(self.data["ops"][op_id])

    def written(self, op_id: str) -> bool | None:
        return self.data["ops"][op_id].get("written")

    def pending_ops(self) -> list[dict[str, Any]]:
        """Plan ops that are not final, in plan order (updates first, then tickets)."""
        return [o for o in self.ops_plan if self.status(o["op_id"]) in NON_FINAL]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for st in self.data["ops"].values():
            out[st["status"]] = out.get(st["status"], 0) + 1
        return out

    def all_final(self) -> bool:
        return all(s["status"] in FINAL for s in self.data["ops"].values())

    # --- changes (each one saves atomically before returning) -----------------------------------
    def save(self) -> None:
        atomic_write_json(self.path, self.data)

    def set_phase(self, new: str) -> None:
        if new not in _TRANSITIONS.get(self.phase, frozenset()):
            raise CheckpointError(f"illegal phase change {self.phase} -> {new} in {self.run_id}")
        if new == "done" and not self.all_final():
            raise CheckpointError(f"{self.run_id} cannot be done: ops are still pending or unknown")
        self.data["phase"] = new
        self.save()

    def record_answer(self, answer: str, source: str) -> None:
        """Store the human's answer bound to this plan's hash; the phase becomes approved or declined."""
        if self.phase != "asked":
            raise CheckpointError(f"cannot record an answer in phase {self.phase} ({self.run_id})")
        if answer not in ("yes", "no") or source not in ("stdin", "flag"):
            raise CheckpointError(f"bad answer record: {answer!r} from {source!r}")
        self.data["approval"] = {
            "answer": answer,
            "source": source,
            "plan_sha256": self.plan_sha256,
            "at": self._clock(),
        }
        self.data["phase"] = "approved" if answer == "yes" else "declined"
        self.save()

    def record_op(self, op_id: str, status: str, glpi_id: int | None = None, written: bool | None = None) -> None:
        if op_id not in self.data["ops"]:
            raise CheckpointError(f"unknown op {op_id} in {self.run_id}")
        if status not in OP_STATUSES:
            raise CheckpointError(f"unknown op status {status!r}")
        cur = self.data["ops"][op_id]
        if cur["status"] in FINAL and status != cur["status"]:
            raise CheckpointError(f"{op_id} is already final ({cur['status']}); refusing to change it to {status}")
        entry: dict[str, Any] = {"status": status, "at": self._clock()}
        gid = glpi_id if glpi_id is not None else cur.get("glpi_id")
        if gid is not None:
            entry["glpi_id"] = gid
        if written is not None:  # a CONFLICT only: True means GLPI holds the record although the readback disagreed
            entry["written"] = written
        self.data["ops"][op_id] = entry
        self.save()


def _validate(data: Any, path: Path) -> None:
    def bad(msg: str) -> CheckpointError:
        return CheckpointError(f"{path.name}: {msg}")

    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise bad(f"not a schema {SCHEMA} checkpoint")
    for key in ("run_id", "entity_path", "entity_id", "csv_sha256", "phase", "plan_sha256", "plan", "plan_report", "ops"):
        if key not in data:
            raise bad(f"missing '{key}'")
    if data["phase"] not in PHASES:
        raise bad(f"unknown phase {data['phase']!r}")
    if path.stem != data["run_id"]:
        raise bad("run_id does not match the file name")
    if plan_sha256(data["entity_id"], data["entity_path"], data["plan"], data["plan_report"]) != data["plan_sha256"]:
        raise bad("plan_sha256 does not match the stored plan")
    plan_ids = [o["op_id"] for o in data["plan"]]
    if sorted(plan_ids) != sorted(data["ops"]):
        raise bad("ops do not match the plan")
    for op_id, st in data["ops"].items():
        if st.get("status") not in OP_STATUSES:
            raise bad(f"op {op_id} has unknown status {st.get('status')!r}")
    appr = data.get("approval")
    if data["phase"] in ("approved", "declined", "finalising", "done"):
        if not appr or appr.get("plan_sha256") != data["plan_sha256"]:
            raise bad("approval is missing or bound to a different plan")


class CheckpointStore:
    def __init__(self, state_dir: str | Path, clock: Callable[[], str] = _utc_now) -> None:
        self.dir = Path(state_dir) / "agent-b"
        self._clock = clock

    def path(self, run_id: str) -> Path:
        return self.dir / f"{run_id}.json"

    def run_numbers(self, base: str) -> list[int]:
        nums = []
        if self.dir.is_dir():
            for p in self.dir.glob(f"{base}-*.json"):
                m = _RUN_RE.match(p.stem)
                if m and m.group(1) == base:
                    nums.append(int(m.group(2)))
        return sorted(nums)

    def load(self, run_id: str) -> Checkpoint:
        path = self.path(run_id)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise CheckpointError(f"no checkpoint {run_id}") from None
        except (OSError, ValueError) as exc:
            raise CheckpointError(f"{path.name}: unreadable ({exc})") from None
        _validate(data, path)
        return Checkpoint(path, data, self._clock)

    def latest(self, base: str) -> Checkpoint | None:
        nums = self.run_numbers(base)
        return self.load(f"{base}-{nums[-1]}") if nums else None

    def resumable(self, base: str) -> Checkpoint | None:
        """The latest run for `base` if it is unfinished; None means start run n+1 (or run 1)."""
        cp = self.latest(base)
        return cp if cp is not None and cp.phase in RESUMABLE else None

    def create(self, entity_path: str, entity_id: int, csv_sha256: str, plan: Plan) -> Checkpoint:
        base = base_run_id(entity_id, csv_sha256)
        nums = self.run_numbers(base)
        run_id = f"{base}-{(nums[-1] + 1) if nums else 1}"
        data: dict[str, Any] = {
            "schema": SCHEMA,
            "run_id": run_id,
            "entity_path": entity_path,
            "entity_id": entity_id,
            "csv_sha256": csv_sha256,
            "phase": "planned",
            "plan_sha256": plan.sha256,
            "plan": plan.ops,
            "plan_report": plan.report,
            "approval": None,
            "ops": {o["op_id"]: {"status": "pending"} for o in plan.ops},
        }
        cp = Checkpoint(self.path(run_id), data, self._clock)
        cp.save()
        return cp

    def all_runs(self) -> list[Checkpoint]:
        out: list[Checkpoint] = []
        if self.dir.is_dir():
            for p in sorted(self.dir.glob("b-*.json")):
                out.append(self.load(p.stem))
        return out

    def unfinished(self) -> list[Checkpoint]:
        return [cp for cp in self.all_runs() if cp.phase in RESUMABLE]
