"""Finalise, including the three kill windows (design 3.5, contract section 11 gate).

A simulated kill is a BaseException raised at one of three points; then a fresh finalise on the same
state dir must end with no duplicate ticket and one effective update per field.
"""

from __future__ import annotations

import pytest

from agents.agent_b import adapters
from agents.agent_b.checkpoint import CheckpointStore
from agents.agent_b.finalise import finalise, status_from_envelope, tool_call_for
from agents.agent_b.planner import build_plan

PATH, ENTITY_ID = "Root > Acme > India > Engineering", 4


@pytest.fixture
def plan(csv_file, computers, maps_fail_closed):
    # Contract v3.1: T1 failed, so the real plan is the 16-op column (16 updates, then 6 tickets = 22 ops).
    return build_plan(ENTITY_ID, PATH, csv_file.rows, computers, maps_fail_closed)


@pytest.fixture
def approved(tmp_path, plan):
    store = CheckpointStore(tmp_path)
    cp = store.create(PATH, ENTITY_ID, "c" * 64, plan)
    cp.set_phase("asked")
    cp.record_answer("yes", "flag")
    return store, cp


def new_events():
    events: list[tuple[str, dict]] = []

    def emit(event, **fields):
        events.append((event, fields))

    return events, emit


def kinds(events):
    return [e for e, _ in events]


def target_state(plan, computers):
    out = {c.id: {"states_id": c.states_id, "locations_id": c.locations_id, "users_id": c.users_id} for c in computers}
    for o in plan.ops:
        if o["kind"] == "update_computer":
            out[o["computer_id"]].update(o["target"])
    return out


def assert_converged(glpi, plan, computers, cp):
    ticket_kinds = [o["ticket_kind"] for o in plan.ops if o["kind"] == "ticket"]
    assert glpi.computers == target_state(plan, computers)  # every target value reached
    assert all(n == 1 for n in glpi.puts.values())  # one effective update per computer
    assert len(glpi.puts) == sum(1 for o in plan.ops if o["kind"] == "update_computer")
    for k in ticket_kinds:
        assert len(glpi.tickets_of(k)) == 1, f"duplicate or missing ticket for {k}"
    assert glpi.posts == len(ticket_kinds)  # no followup either: the item sets did not change
    assert cp.phase == "done" and cp.all_final()


def test_happy_path(plan, computers, approved, glpi_cls):
    store, cp = approved
    glpi = glpi_cls(computers)
    events, emit = new_events()
    res = finalise(cp, glpi.client().call, emit)
    assert res.done and res.exit_code == 0
    assert_converged(glpi, plan, computers, cp)
    # Every op has op_start then op_result, in plan order, updates before tickets.
    ids = [f["op_id"] for e, f in events if e == "op_start"]
    assert ids == [o["op_id"] for o in plan.ops]
    assert [f["op_id"] for e, f in events if e == "op_result"] == ids
    assert kinds(events)[0] == "phase" and kinds(events)[-1] == "phase"
    assert cp.counts() == {"applied": len(plan.ops)}


def test_op_start_is_written_before_the_call_and_op_result_after_the_checkpoint(plan, computers, approved, glpi_cls):
    store, cp = approved
    glpi = glpi_cls(computers)
    seen = []
    first = plan.ops[0]["op_id"]

    def emit(event, **f):
        if f.get("op_id") == first:
            seen.append((event, len(glpi.calls), cp.status(first)))

    finalise(cp, glpi.client().call, emit)
    assert seen == [("op_start", 0, "pending"), ("op_result", 1, "applied")]


# ---- the three kill windows -------------------------------------------------------------------------

def resume_and_check(store, run_id, glpi, plan, computers):
    cp = store.load(run_id)
    events, emit = new_events()
    res = finalise(cp, glpi.client().call, emit)
    assert res.done
    assert_converged(glpi, plan, computers, store.load(run_id))
    return events


N_OPS_PICKS = [0, 1, 8, 15, 16, 17, 20, 21]  # first and second update, mid updates, last update, first ticket, two mid tickets, last ticket


@pytest.mark.parametrize("nth", N_OPS_PICKS)
def test_kill_window_1_before_op_start(nth, plan, computers, approved, glpi_cls):
    """Killed before op_start: GLPI is unchanged for that op, the op is still pending."""
    store, cp = approved
    glpi = glpi_cls(computers)
    count = {"n": 0}

    def emit(event, **f):
        if event == "op_start":
            if count["n"] == nth:
                raise glpi_cls.Kill()
            count["n"] += 1

    with pytest.raises(glpi_cls.Kill):
        finalise(cp, glpi.client().call, emit)
    reloaded = store.load(cp.run_id)
    victim = plan.ops[nth]["op_id"]
    assert reloaded.status(victim) == "pending" and reloaded.phase == "finalising"
    events = resume_and_check(store, cp.run_id, glpi, plan, computers)
    assert [f["op_id"] for e, f in events if e == "op_start"][0] == victim


@pytest.mark.parametrize("nth", N_OPS_PICKS)
def test_kill_window_2_after_the_write_before_the_checkpoint(nth, plan, computers, approved, glpi_cls):
    """Killed after GLPI committed the write but before the checkpoint recorded it."""
    store, cp = approved
    glpi = glpi_cls(computers)
    writes = {"n": 0}

    def after_write(tool, args):
        if writes["n"] == nth:
            raise glpi_cls.Kill()
        writes["n"] += 1

    glpi.after_write = after_write
    with pytest.raises(glpi_cls.Kill):
        finalise(cp, glpi.client().call, lambda *a, **k: None)
    victim = plan.ops[nth]["op_id"]
    assert store.load(cp.run_id).status(victim) == "pending"  # written in GLPI, unknown to the checkpoint
    glpi.after_write = None
    events = resume_and_check(store, cp.run_id, glpi, plan, computers)
    result = {f["op_id"]: f["status"] for e, f in events if e == "op_result"}[victim]
    assert result in ("already_applied", "matched_existing")  # GLPI said it was already done


@pytest.mark.parametrize("nth", N_OPS_PICKS)
def test_kill_window_3_after_the_checkpoint(nth, plan, computers, approved, glpi_cls):
    """Killed after the checkpoint saved the result: the op is final and is not touched again."""
    store, cp = approved
    glpi = glpi_cls(computers)
    count = {"n": 0}

    def emit(event, **f):
        if event == "op_result":
            if count["n"] == nth:
                raise glpi_cls.Kill()
            count["n"] += 1

    with pytest.raises(glpi_cls.Kill):
        finalise(cp, glpi.client().call, emit)
    victim = plan.ops[nth]["op_id"]
    assert store.load(cp.run_id).status(victim) in ("applied", "matched_existing")
    calls_before = len(glpi.calls)
    events = resume_and_check(store, cp.run_id, glpi, plan, computers)
    assert victim not in [f["op_id"] for e, f in events if e == "op_start"]
    assert len(glpi.calls) - calls_before == len(plan.ops) - nth - 1


def test_repeated_kills_still_converge(plan, computers, approved, glpi_cls):
    """Kill in every window of every op, one after another, resuming each time."""
    store, cp = approved
    glpi = glpi_cls(computers)
    run_id = cp.run_id
    state = {"n": 0}

    def after_write(tool, args):
        state["n"] += 1
        if state["n"] % 3 == 0:
            raise glpi_cls.Kill()

    glpi.after_write = after_write
    for _ in range(50):
        cp = store.load(run_id)
        try:
            finalise(cp, glpi.client().call, lambda *a, **k: None)
            break
        except glpi_cls.Kill:
            continue
    glpi.after_write = None
    assert store.load(run_id).phase == "done"
    assert_converged(glpi, plan, computers, store.load(run_id))


# ---- a lost response (504): the write happened, the answer did not arrive ---------------------------

def test_lost_response_is_unknown_then_resolved_by_the_end_of_the_run(plan, computers, approved, glpi_cls):
    store, cp = approved
    glpi = glpi_cls(computers)
    lost = {"update_computer": 0, "ensure_discrepancy_ticket": 0}

    def after_write(tool, args):
        lost[tool] += 1
        if lost[tool] == 2:  # the 2nd write of each tool loses its response
            return {"status": "unknown", "reason": "504 injected_timeout after write", "glpi_id": None, "safe_to_retry": True}

    glpi.after_write = after_write
    events, emit = new_events()
    res = finalise(cp, glpi.client().call, emit)
    assert res.done
    assert_converged(glpi, plan, computers, cp)
    results = [f for e, f in events if e == "op_result"]
    assert [r["status"] for r in results].count("unknown") == 2  # the two lost responses were recorded as unknown
    # ...and retried once at the end, finding the work already done.
    retried = [f for e, f in events if e == "op_start"][len(plan.ops):]
    assert len(retried) == 2


def test_unknown_that_stays_unknown_ends_with_exit_4_and_is_resumable(plan, computers, approved, glpi_cls):
    store, cp = approved
    glpi = glpi_cls(computers)
    first = plan.ops[0]["op_id"]
    real = glpi.call

    def call(tool, args):
        if tool == "update_computer" and args["computer_id"] == plan.ops[0]["computer_id"]:
            glpi.calls.append((tool, args))
            return {"status": "unknown", "reason": "504", "glpi_id": None, "safe_to_retry": True}
        return real(tool, args)

    events, emit = new_events()
    res = finalise(cp, call, emit)
    assert not res.done and res.exit_code == 4
    assert cp.phase == "finalising" and cp.status(first) == "unknown"
    assert [f["op_id"] for e, f in events if e == "op_start"].count(first) == 2  # tried, then retried once
    assert store.resumable(cp.run_id.rsplit("-", 1)[0]).run_id == cp.run_id
    # The next start resumes it and, once the tool answers, finishes.
    cp2 = store.load(cp.run_id)
    assert finalise(cp2, glpi.call, lambda *a, **k: None).done


def test_transient_refusal_is_unknown_not_final(plan, approved):
    op = plan.ops[0]
    assert status_from_envelope(op, {"status": "refused", "code": "UPSTREAM_UNAVAILABLE", "reason": "r"}) == ("unknown", None)
    assert status_from_envelope(op, {"status": "refused", "code": "SESSION_FAILED"}) == ("unknown", None)


def test_conflict_and_other_refusals_are_final(plan):
    op = plan.ops[0]
    assert status_from_envelope(op, {"status": "refused", "code": "CONFLICT"})[0] == "conflict"
    assert status_from_envelope(op, {"status": "refused", "code": "NOT_FOUND"})[0] == "refused"
    assert status_from_envelope(op, {"nonsense": 1})[0] == "unknown"


def test_a_conflict_does_not_stop_the_other_ops(plan, computers, approved, glpi_cls):
    store, cp = approved
    glpi = glpi_cls(computers)
    victim = plan.ops[2]["computer_id"]
    glpi.computers[victim]["states_id"] = 4  # someone changed it: neither expected nor target
    res = finalise(cp, glpi.client().call, lambda *a, **k: None)
    assert res.done  # conflict is final: reported in the audit, not retried
    assert cp.status(plan.ops[2]["op_id"]) == "conflict"
    assert cp.counts()["applied"] == len(plan.ops) - 1


def test_stale_ticket_gets_one_followup_and_a_rerun_adds_none(plan, computers, approved, glpi_cls):
    store, cp = approved
    glpi = glpi_cls(computers)
    # A ticket for one kind already exists from an earlier run with a different item set (D8).
    glpi.tickets.append({"id": 50, "kind": "unknown_serial", "items_markers": {"RECONITEMS-old"}})
    finalise(cp, glpi.client().call, lambda *a, **k: None)
    assert cp.status("ticket-unknown_serial") == "followup_added"
    assert len(glpi.tickets_of("unknown_serial")) == 1 and len(glpi.tickets[0]["items_markers"]) == 2
    # The same plan again (a new run) matches that followup and adds nothing.
    cp2 = CheckpointStore(store.dir.parent).create(PATH, ENTITY_ID, "d" * 64, plan)
    cp2.set_phase("asked")
    cp2.record_answer("yes", "flag")
    posts = glpi.posts
    finalise(cp2, glpi.call, lambda *a, **k: None)
    assert glpi.posts == posts and set(cp2.counts()) <= {"already_applied", "matched_existing"}


def test_finalise_refuses_an_unapproved_run(plan, approved, computers, glpi_cls, tmp_path):
    cp = CheckpointStore(tmp_path / "other").create(PATH, ENTITY_ID, "e" * 64, plan)
    with pytest.raises(ValueError):
        finalise(cp, glpi_cls(computers).call, lambda *a, **k: None)


def test_tool_call_shapes_follow_the_contract(plan):
    upd = next(o for o in plan.ops if o["kind"] == "update_computer")
    assert tool_call_for(upd) == ("update_computer", {"computer_id": upd["computer_id"], "expected": upd["expected"], "target": upd["target"]})
    tk = next(o for o in plan.ops if o["kind"] == "ticket")
    tool, args = tool_call_for(tk)
    assert tool == "ensure_discrepancy_ticket" and set(args) == {"kind", "title", "items"}
    assert all(set(i) == {"item_key", "line"} for i in args["items"])


# ---- contract 4.3: a failed readback is CONFLICT with details.written ---------------------------------------

def conflict_env(written, **extra):
    details = {"written": written, **extra}
    return {"status": "refused", "code": "CONFLICT", "reason": "r", "resolve_hint": "h", "details": details}


def test_conflict_written_true_keeps_the_id_and_is_not_applied(plan):
    op = plan.ops[0]
    env = conflict_env(True, id=op["computer_id"], listed=True, fields_match=False, child_checked=None)
    assert status_from_envelope(op, env) == ("conflict", op["computer_id"])
    from agents.agent_b.finalise import written_from_envelope

    assert written_from_envelope(env) is True and written_from_envelope(conflict_env(False)) is False
    assert written_from_envelope({"status": "refused", "code": "CONFLICT"}) is None  # the envelope does not say
    assert written_from_envelope({"status": "ok", "result": {}}) is None


def test_conflict_written_false_has_no_id(plan):
    assert status_from_envelope(plan.ops[0], conflict_env(False)) == ("conflict", None)


def test_readback_conflict_is_final_recorded_with_written_and_never_retried(plan, computers, approved, glpi_cls):
    store, cp = approved
    glpi = glpi_cls(computers)
    victim = plan.ops[3]
    glpi.readback_wrong.add(victim["computer_id"])
    events, emit = new_events()
    res = finalise(cp, glpi.client().call, emit)
    assert res.done  # a final refusal ends the run `done`; the audit reports it
    entry = cp.op_state(victim["op_id"])
    assert (entry["status"], entry["glpi_id"], entry["written"]) == ("conflict", victim["computer_id"], True)
    result = next(f for e, f in events if e == "op_result" and f["op_id"] == victim["op_id"])
    assert result["status"] == "conflict" and result["written"] is True and result["glpi_id"] == victim["computer_id"]
    assert cp.counts().get("applied") == len(plan.ops) - 1 and "unknown" not in cp.counts()
    assert glpi.puts[victim["computer_id"]] == 1 and [t for t, a in glpi.calls if t == "update_computer"
                                                       and a["computer_id"] == victim["computer_id"]] == ["update_computer"]
    # A resume of the same run does not touch it again.
    before = len(glpi.calls)
    cp2 = store.load(cp.run_id)
    assert cp2.pending_ops() == [] and glpi.puts[victim["computer_id"]] == 1 and len(glpi.calls) == before


def test_rejected_write_is_conflict_written_false_and_changes_nothing(plan, computers, approved, glpi_cls):
    store, cp = approved
    glpi = glpi_cls(computers)
    victim = plan.ops[1]
    glpi.rejected.add(victim["computer_id"])
    before = dict(glpi.computers[victim["computer_id"]])
    assert finalise(cp, glpi.client().call, lambda *a, **k: None).done
    entry = cp.op_state(victim["op_id"])
    assert entry["status"] == "conflict" and entry["written"] is False and "glpi_id" not in entry
    assert glpi.computers[victim["computer_id"]] == before and victim["computer_id"] not in glpi.puts


def test_an_unmarked_conflict_is_recorded_without_a_written_flag(plan, computers, approved, glpi_cls):
    store, cp = approved
    glpi = glpi_cls(computers)
    glpi.computers[plan.ops[2]["computer_id"]]["states_id"] = 4  # the fake's own CONFLICT carries empty details
    finalise(cp, glpi.client().call, lambda *a, **k: None)
    assert "written" not in cp.op_state(plan.ops[2]["op_id"])


def test_expected_is_the_current_value_even_when_it_is_zero(csv_file, computers, maps_fail_closed):
    from dataclasses import replace

    first = next(c for c in computers if c.serial == plan_first_serial(csv_file, computers, maps_fail_closed))
    unset = [replace(c, states_id=0) if c.id == first.id else c for c in computers]
    p = build_plan(ENTITY_ID, PATH, csv_file.rows, unset, maps_fail_closed)
    op = next(o for o in p.ops if o["kind"] == "update_computer" and o["computer_id"] == first.id)
    assert op["expected"]["states_id"] == 0 and op["target"]["states_id"] >= 1  # contract 5.2


def plan_first_serial(csv_file, computers, maps):
    return build_plan(ENTITY_ID, PATH, csv_file.rows, computers, maps).ops[0]["serial"]


# ---- audit review: unrecognised outcomes, and the followup path under a kill ----------------------------------

def test_an_ok_envelope_with_an_unrecognised_outcome_is_unknown_not_applied(plan):
    upd = next(o for o in plan.ops if o["kind"] == "update_computer")
    tk = next(o for o in plan.ops if o["kind"] == "ticket")
    for env in ({"status": "ok", "result": {"outcome": "partially_applied", "computer_id": 3}},
                {"status": "ok", "result": {"computer_id": 3}}, {"status": "ok", "result": {}}, {"status": "ok"}):
        assert status_from_envelope(upd, env)[0] == "unknown", env
    for env in ({"status": "ok", "result": {"outcome": "reopened", "ticket_id": 9}}, {"status": "ok", "result": {"ticket_id": 9}}):
        assert status_from_envelope(tk, env)[0] == "unknown", env
    # The outcomes the contract names are unchanged.
    assert status_from_envelope(upd, {"status": "ok", "result": {"outcome": "applied", "computer_id": 3}}) == ("applied", 3)
    assert status_from_envelope(upd, {"status": "ok", "result": {"outcome": "already_applied", "computer_id": 3}}) == ("already_applied", 3)
    for outcome, status in (("created", "applied"), ("matched_existing", "matched_existing"), ("followup_added", "followup_added")):
        assert status_from_envelope(tk, {"status": "ok", "result": {"outcome": outcome, "ticket_id": 9}}) == (status, 9)


def test_an_unrecognised_ok_outcome_ends_exit_4_and_the_op_is_retried_once(plan, computers, approved, glpi_cls):
    store, cp = approved
    glpi = glpi_cls(computers)
    first = plan.ops[0]
    real = glpi.client().call

    def call(tool, args):
        if tool == "update_computer" and args["computer_id"] == first["computer_id"]:
            return {"status": "ok", "result": {"outcome": "queued", "computer_id": first["computer_id"]}}
        return real(tool, args)

    events, emit = new_events()
    res = finalise(cp, call, emit)
    assert not res.done and res.exit_code == 4 and cp.status(first["op_id"]) == "unknown"
    assert [f["op_id"] for e, f in events if e == "op_start"].count(first["op_id"]) == 2


@pytest.mark.parametrize("window", ["before_op_start", "after_the_write", "after_the_checkpoint"])
def test_a_kill_around_a_followup_adds_exactly_one_followup(window, plan, computers, approved, glpi_cls):
    """The followup_added path (D8): an earlier run opened this kind's ticket with another item set, so this run's write is a
    followup. A kill in any window must leave one ticket, one followup, and no marker twice in it."""
    store, cp = approved
    glpi = glpi_cls(computers)
    glpi.tickets.append({"id": 50, "kind": "unknown_serial", "items_markers": {"RECONITEMS-old"}})
    victim = "ticket-unknown_serial"

    def emit(event, **f):
        if f.get("op_id") == victim and ((window == "before_op_start" and event == "op_start")
                                          or (window == "after_the_checkpoint" and event == "op_result")):
            raise glpi_cls.Kill()

    if window == "after_the_write":
        def after_write(tool, args):
            if tool == "ensure_discrepancy_ticket" and args["kind"] == "unknown_serial":
                raise glpi_cls.Kill()

        glpi.after_write = after_write
    with pytest.raises(glpi_cls.Kill):
        finalise(cp, glpi.client().call, emit)
    glpi.after_write = None
    after_kill = store.load(cp.run_id).status(victim)
    assert after_kill == {"before_op_start": "pending", "after_the_write": "pending", "after_the_checkpoint": "followup_added"}[window]
    assert finalise(store.load(cp.run_id), glpi.client().call, lambda *a, **k: None).done
    final = store.load(cp.run_id).status(victim)
    assert final == {"before_op_start": "followup_added", "after_the_write": "matched_existing",
                     "after_the_checkpoint": "followup_added"}[window]
    (ticket,) = glpi.tickets_of("unknown_serial")
    assert len(ticket["followup_log"]) == 1  # exactly one followup was ever written
    (read,) = [t for t in adapters.tickets_from(glpi.client().call("list_discrepancy_tickets", {})) if t["id"] == 50]
    assert set(read["item_marker_counts"].values()) == {1} and len(read["item_marker_counts"]) == 2
