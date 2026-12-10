from __future__ import annotations

import json
import os

import pytest

from agents.agent_b.checkpoint import (
    FINAL,
    CheckpointError,
    CheckpointStore,
    base_run_id,
)
from agents.agent_b.planner import build_plan
from agents.common.jsonio import sha256_hex

ENTITY_ID, ENTITY_PATH = 4, "Root > Acme > India > Engineering"
FIXED = lambda: "2026-12-10T10:00:00Z"  # noqa: E731


@pytest.fixture
def plan(csv_file, computers, maps_proves):
    return build_plan(ENTITY_ID, ENTITY_PATH, csv_file.rows, computers, maps_proves)


@pytest.fixture
def store(tmp_path):
    return CheckpointStore(tmp_path, clock=FIXED)


def make(store, plan, csv_sha="c" * 64):
    return store.create(ENTITY_PATH, ENTITY_ID, csv_sha, plan)


def test_run_id_format_and_first_run(store, plan):
    cp = make(store, plan)
    assert cp.run_id == base_run_id(ENTITY_ID, "c" * 64) + "-1"
    assert cp.run_id == "b-" + sha256_hex(f"4|{'c' * 64}")[:12] + "-1"
    assert cp.phase == "planned" and cp.plan_sha256 == plan.sha256
    assert cp.path == store.dir / f"{cp.run_id}.json" and cp.path.exists()
    assert set(cp.data["ops"]) == {o["op_id"] for o in plan.ops}
    assert all(s["status"] == "pending" for s in cp.data["ops"].values())


def test_checkpoint_matches_contract_schema(store, plan):
    data = json.loads(make(store, plan).path.read_text(encoding="utf-8"))
    assert data["schema"] == 2
    assert {"run_id", "entity_path", "entity_id", "csv_sha256", "phase", "plan_sha256", "plan", "approval", "ops"} <= set(data)
    upd = next(o for o in data["plan"] if o["op_id"] == "upd-1")
    assert {"op_id", "kind", "computer_id", "expected", "target", "csv_lines"} <= set(upd)
    tk = next(o for o in data["plan"] if o["op_id"] == "ticket-duplicate_serial")
    assert {"op_id", "kind", "group_key", "marker", "items_marker", "items"} <= set(tk)


def test_lifecycle_yes_path(store, plan):
    cp = make(store, plan)
    cp.set_phase("asked")
    cp.record_answer("yes", "flag")
    assert cp.phase == "approved"
    assert cp.approval == {"answer": "yes", "source": "flag", "plan_sha256": plan.sha256, "at": "2026-12-10T10:00:00Z"}
    cp.set_phase("finalising")
    for o in plan.ops:
        cp.record_op(o["op_id"], "applied" if o["kind"] == "update_computer" else "matched_existing", glpi_id=7)
    assert cp.all_final() and not cp.pending_ops()
    cp.set_phase("done")
    assert store.load(cp.run_id).phase == "done"


def test_lifecycle_decline_path(store, plan):
    cp = make(store, plan)
    cp.set_phase("asked")
    cp.record_answer("no", "stdin")
    assert cp.phase == "declined"
    with pytest.raises(CheckpointError):
        cp.set_phase("finalising")


@pytest.mark.parametrize("bad", ["approved", "finalising", "done", "declined"])
def test_cannot_skip_the_question(store, plan, bad):
    cp = make(store, plan)
    with pytest.raises(CheckpointError):
        cp.set_phase(bad)
    with pytest.raises(CheckpointError):
        cp.record_answer("yes", "flag")  # still `planned`, never asked
    assert cp.phase == "planned"


def test_cannot_finish_with_pending_ops(store, plan):
    cp = make(store, plan)
    cp.set_phase("asked")
    cp.record_answer("yes", "flag")
    cp.set_phase("finalising")
    with pytest.raises(CheckpointError, match="pending"):
        cp.set_phase("done")
    first = plan.ops[0]["op_id"]
    cp.record_op(first, "unknown")
    assert first in {o["op_id"] for o in cp.pending_ops()}  # unknown is not final


def test_final_status_cannot_be_rewritten(store, plan):
    cp = make(store, plan)
    op = plan.ops[0]["op_id"]
    cp.record_op(op, "applied", glpi_id=3)
    cp.record_op(op, "applied")  # same status again is harmless (a replayed result)
    assert cp.op_state(op)["glpi_id"] == 3  # kept
    with pytest.raises(CheckpointError):
        cp.record_op(op, "conflict")
    with pytest.raises(CheckpointError):
        cp.record_op("upd-9999", "applied")
    with pytest.raises(CheckpointError):
        cp.record_op(plan.ops[1]["op_id"], "bogus")


def test_pending_ops_are_in_plan_order_and_skip_final(store, plan):
    cp = make(store, plan)
    ids = [o["op_id"] for o in plan.ops]
    cp.record_op(ids[0], "applied")
    cp.record_op(ids[2], "already_applied")
    assert [o["op_id"] for o in cp.pending_ops()] == [i for i in ids if i not in (ids[0], ids[2])]
    assert {"applied", "already_applied"} <= FINAL


def test_resume_picks_latest_unfinished_run_and_starts_n_plus_1_after_done(store, plan):
    base = base_run_id(ENTITY_ID, "c" * 64)
    assert store.resumable(base) is None
    cp1 = make(store, plan)
    assert store.resumable(base).run_id == cp1.run_id  # planned: resume
    cp1.set_phase("asked")
    assert store.resumable(base).run_id == cp1.run_id  # asked: resume (re-present, never answered)
    cp1.record_answer("no", "flag")
    assert store.resumable(base) is None  # declined: a new run
    cp2 = make(store, plan)
    assert cp2.run_id == base + "-2"
    cp2.set_phase("asked")
    cp2.record_answer("yes", "flag")
    cp2.set_phase("finalising")
    assert store.resumable(base).run_id == cp2.run_id  # finalising: resume
    for o in plan.ops:
        cp2.record_op(o["op_id"], "applied")
    cp2.set_phase("done")
    assert store.resumable(base) is None
    assert make(store, plan).run_id == base + "-3"


def test_runs_with_other_csv_or_entity_are_independent(store, plan):
    a = make(store, plan, "a" * 64)
    b = make(store, plan, "b" * 64)
    assert a.run_id.split("-")[1] != b.run_id.split("-")[1]
    assert store.resumable(base_run_id(ENTITY_ID, "a" * 64)).run_id == a.run_id


def test_reload_round_trip_keeps_hash_valid(store, plan):
    cp = make(store, plan)
    cp.set_phase("asked")
    again = store.load(cp.run_id)
    assert again.phase == "asked" and again.plan_sha256 == plan.sha256 and again.ops_plan == plan.ops


def test_tampered_plan_is_detected(store, plan):
    cp = make(store, plan)
    data = json.loads(cp.path.read_text(encoding="utf-8"))
    data["plan"][0]["target"] = {"states_id": 4}
    cp.path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(CheckpointError, match="plan_sha256"):
        store.load(cp.run_id)


def test_approval_bound_to_a_different_plan_is_refused(store, plan):
    cp = make(store, plan)
    cp.set_phase("asked")
    cp.record_answer("yes", "flag")
    data = json.loads(cp.path.read_text(encoding="utf-8"))
    data["approval"]["plan_sha256"] = "0" * 64
    cp.path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(CheckpointError, match="approval"):
        store.load(cp.run_id)


def test_torn_or_foreign_files_raise_checkpointerror(store, plan):
    cp = make(store, plan)
    cp.path.write_text('{"schema": 2, "run_', encoding="utf-8")
    with pytest.raises(CheckpointError):
        store.load(cp.run_id)
    with pytest.raises(CheckpointError):
        store.load("b-000000000000-1")


def test_save_is_atomic_when_serialisation_fails(store, plan):
    cp = make(store, plan)
    before = cp.path.read_bytes()
    cp.data["approval"] = {"bad": object()}
    with pytest.raises(TypeError):
        cp.save()
    assert cp.path.read_bytes() == before
    assert [p.name for p in cp.path.parent.iterdir()] == [cp.path.name]  # no temp files left


def test_unfinished_lists_only_resumable_runs(store, plan):
    a = make(store, plan, "a" * 64)
    b = make(store, plan, "b" * 64)
    b.set_phase("asked")
    b.record_answer("no", "flag")
    assert [cp.run_id for cp in store.unfinished()] == [a.run_id]
    assert os.path.isdir(store.dir)
