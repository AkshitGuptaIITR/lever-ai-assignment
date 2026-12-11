"""The golden runner end to end with stand-in agents (no GLPI): verdicts, skips, kills and the counts line."""

from __future__ import annotations

import json
import sys
import textwrap

import pytest

from harness.golden import Task, TaskResult, format_results, load_tasks, run_all, run_task

# Stand-in agent: writes `n` op_start events to transcripts/agent-b/<id>.jsonl, a report, then exits `code`.
AGENT = textwrap.dedent(
    """\
    import json, sys, time
    root, run_id, n, code = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    import pathlib
    t = pathlib.Path(root, "transcripts", "agent-b"); t.mkdir(parents=True, exist_ok=True)
    with open(t / f"{run_id}.jsonl", "ab", buffering=0) as f:
        for i in range(n):
            f.write((json.dumps({"event": "op_start", "op_id": f"upd-{i}"}) + "\\n").encode())
            time.sleep(0.03)
        f.write((json.dumps({"event": "question"}) + "\\n").encode())
    r = pathlib.Path(root, "reports", "agent-b"); r.mkdir(parents=True, exist_ok=True)
    (r / f"{run_id}.json").write_text(json.dumps({"writes": 0, "ops": []}))
    sys.exit(code)
    """
)


@pytest.fixture
def world(tmp_path):
    (tmp_path / "agent.py").write_text(AGENT, encoding="utf-8")
    return tmp_path


def task(world, tid, name, steps, asserts, requires=()):
    path = world / "golden" / f"{tid}-{name}.yaml"
    path.parent.mkdir(exist_ok=True)
    from harness.golden import Step

    return Task(tid, name, path, tuple(requires), tuple(steps), tuple(asserts))


def step(world, run_id, n, code, **kw):
    from harness.golden import Step

    return Step(("python", str(world / "agent.py"), str(world), run_id, str(n), str(code)), **kw)


def go(world, t, mcp=None, preconditions=None):
    (world / "golden").mkdir(exist_ok=True)
    if preconditions is not None:
        (world / "golden" / "preconditions.json").write_text(json.dumps(preconditions), encoding="utf-8")
    return run_all([t] if isinstance(t, Task) else t, root=world, state_dir=world / "state", transcripts_dir=world / "transcripts",
                   reports_dir=world / "reports", out_dir=world / "out", golden_dir=world / "golden", mcp=mcp,
                   out_file=world / "out" / "golden.txt", step_timeout_s=30)


def test_passing_task_writes_the_counts_line(world):
    t = task(world, "01", "ok", [step(world, "b-aaaaaaaaaaaa-1", 3, 0, expect_exit=0)],
             [("transcript", {"event": "op_start", "count": 3}), ("report", {"writes": 0}), ("exit_code", 0)])
    code, text = go(world, t)
    assert code == 0 and "[PASS] 01 ok" in text
    assert text.strip().splitlines()[-1] == "executed=1 passed=1 failed=0 skipped=0"
    assert (world / "out" / "golden.txt").read_text(encoding="utf-8") == text


def test_failing_assertion_is_named_and_exits_1(world):
    t = task(world, "02", "bad", [step(world, "b-aaaaaaaaaaaa-1", 2, 0)], [("transcript", {"event": "op_start", "count": 9})])
    code, text = go(world, t)
    assert code == 1 and "[FAIL] 02 bad" in text and "2 'op_start' event(s), expected 9" in text
    assert "failing tasks: 02 bad" in text and text.strip().splitlines()[-1] == "executed=1 passed=0 failed=1 skipped=0"


def test_wrong_exit_code_fails_the_step_and_skips_the_assertions(world):
    t = task(world, "03", "exit", [step(world, "b-aaaaaaaaaaaa-1", 1, 3, expect_exit=0)], [("exit_code", 0)])
    code, text = go(world, t)
    assert code == 1 and "step 1: exit 3, expected 0" in text


def test_kill_on_that_never_fires_fails_the_task(world):
    t = task(world, "04", "nokill", [step(world, "b-aaaaaaaaaaaa-1", 2, 0, kill_on={"event": "op_start", "match": "ticket-", "n": 1})],
             [("exit_code", 0)])
    code, text = go(world, t)
    assert code == 1 and "never fired" in text


def test_kill_then_resume_steps(world):
    t = task(world, "06", "kill", [step(world, "b-aaaaaaaaaaaa-1", 200, 0, kill_on={"event": "op_start", "n": 4}),
                                    step(world, "b-aaaaaaaaaaaa-1", 2, 0, expect_exit=0)],
             [("exit_code", {"step": 0, "code": 0})])
    code, text = go(world, t)
    assert code == 1  # step 1 was killed, so its exit code is None, not 0
    assert "step 0 exited None, expected 0" in text
    assert "never fired" not in text


def test_unmet_precondition_is_skipped_named_and_not_passed(world):
    t = task(world, "07", "needs-seed", [step(world, "b-aaaaaaaaaaaa-1", 1, 0)], [("exit_code", 0)], requires=["seed_computers"])
    pre = {"seed_computers": {"computers": 40, "rows": []}}
    mcp = lambda role, tool, args: (  # noqa: E731
        {"status": "ok", "result": {"computers": [{"id": 1, "name": "x", "serial": "s", "states_id": 1, "locations_id": 1, "users_id": 1}],
                                    "states": {"In use": 2}, "locations": {"Floor 3 Lab": 9}, "users": {}}}, 0)
    code, text = go(world, t, mcp=mcp, preconditions=pre)
    assert code == 1  # a skipped task makes the run non-green
    assert "[SKIP] 07 needs-seed" in text and "1 computers, expected 40" in text
    assert text.strip().splitlines()[-1] == "executed=0 passed=0 failed=0 skipped=1"
    assert not (world / "transcripts").exists()  # the steps never ran


def test_met_precondition_lets_the_task_run(world):
    t = task(world, "07", "needs-seed", [step(world, "b-aaaaaaaaaaaa-1", 1, 0)], [("exit_code", 0)], requires=["seed_computers"])
    pre = {"seed_computers": {"computers": 1, "states": ["In use"], "rows": [{"serial": "s", "name": "x", "state": "In use"}]}}
    mcp = lambda role, tool, args: (  # noqa: E731
        {"status": "ok", "result": {"computers": [{"id": 1, "name": "x", "serial": "s", "states_id": 2, "locations_id": 1, "users_id": 1}],
                                    "states": {"In use": 2}, "locations": {"Floor 3 Lab": 9}, "users": {}}}, 0)
    code, text = go(world, t, mcp=mcp, preconditions=pre)
    assert code == 0 and "[PASS] 07" in text


def test_unknown_precondition_name_skips(world):
    t = task(world, "07", "x", [step(world, "b-aaaaaaaaaaaa-1", 1, 0)], [("exit_code", 0)], requires=["nope"])
    code, text = go(world, t, mcp=lambda *a: ({}, 0))
    assert "unknown precondition 'nope'" in text and code == 1


def test_tasks_run_in_order_and_each_is_reported(world):
    a = task(world, "01", "a", [step(world, "b-aaaaaaaaaaaa-1", 1, 0)], [("exit_code", 0)])
    b = task(world, "02", "b", [step(world, "b-bbbbbbbbbbbb-1", 1, 1)], [("exit_code", 0)])
    code, text = go(world, [a, b])
    assert text.index("[PASS] 01") < text.index("[FAIL] 02") and code == 1
    assert text.strip().splitlines()[-1] == "executed=2 passed=1 failed=1 skipped=0"


def test_format_results_counts_skipped_separately():
    t = Task("01", "a", None)  # type: ignore[arg-type]
    text = format_results([TaskResult(t, "skipped", reason="r")])
    assert text.strip().splitlines()[-1] == "executed=0 passed=0 failed=0 skipped=1"


def test_the_shipped_golden_dir_loads():
    from pathlib import Path

    d = Path(__file__).resolve().parents[2] / "golden"
    if d.exists():
        tasks = load_tasks(d)
        assert len(tasks) >= 8  # the assignment asks for at least 8 golden tasks


def test_a_probe_that_finds_nothing_to_probe_is_skipped_not_passed(world):
    class NoEmpty:
        def __call__(self, role, tool, args):
            return {"status": "ok", "result": {"groups": [{"id": 1}], "empty_verified": False}}, 0

        def log_path(self, role):
            return world / "none.jsonl"

    t = task(world, "09", "probe", [], [("mcp", {"expiry_probe": {"max": 3, "candidates": [{"role": "onboarding", "tool": "list_groups"}]}})])
    code, text = go(world, t, mcp=NoEmpty())
    assert code == 1  # a skipped task is not a pass
    assert "[SKIP] 09 probe" in text and "none of the candidate listings is empty" in text
    assert text.strip().splitlines()[-1] == "executed=0 passed=0 failed=0 skipped=1"


# ---- audit review: tasks that read an earlier task's run, and evidence under a verdict -----------------------------

PRE = {"needs_done": {"agent_b_latest_phase": "done", "hint": "Run 06 first."},
       "needs_declined": {"agent_b_latest_phase": "declined", "hint": "Run 04 first."}}


def put_run(world, run_id, phase, events=()):
    from agents.common.transcript import TranscriptWriter

    (world / "state" / "agent-b").mkdir(parents=True, exist_ok=True)
    (world / "state" / "agent-b" / f"{run_id}.json").write_text(json.dumps({"phase": phase}), encoding="utf-8")
    with TranscriptWriter(world / "transcripts" / "agent-b" / f"{run_id}.jsonl", run_id, secrets=[]) as w:
        for name, fields in events:
            w.emit(name, **fields)


def test_a_task_that_needs_an_earlier_run_is_skipped_by_name_when_there_is_none(world):
    t = task(world, "07", "again", [], [("exit_code", 0)], requires=["needs_done"])
    code, text = go(world, t, preconditions=PRE)
    assert code == 1  # a skip is not a pass
    assert "[SKIP] 07 again" in text and "the latest agent-b run is absent in phase none" in text and "Run 06 first." in text
    assert text.strip().splitlines()[-1] == "executed=0 passed=0 failed=0 skipped=1"


def test_a_task_that_needs_a_finished_run_is_skipped_when_the_latest_run_is_only_declined(world):
    put_run(world, "b-aaaaaaaaaaaa-1", "declined")
    t = task(world, "07", "again", [], [("exit_code", 0)], requires=["needs_done"])
    _, text = go(world, t, preconditions=PRE)
    assert "[SKIP] 07 again" in text and "in phase declined, expected phase 'done'" in text


def test_the_task_runs_when_the_latest_run_has_the_phase_it_needs(world):
    put_run(world, "b-aaaaaaaaaaaa-1", "declined", events=[("run_start", {})])
    t = task(world, "05", "reads-04", [], [("transcript", {"run": "latest", "event": "run_start", "count": 1})], requires=["needs_declined"])
    code, text = go(world, t, preconditions=PRE)
    assert code == 0 and "[PASS] 05 reads-04" in text and text.strip().splitlines()[-1] == "executed=1 passed=1 failed=0 skipped=0"


def test_interrupted_evidence_is_printed_under_a_passing_task_and_a_missed_kill_fails_it(world):
    ev = [("run_start", {}), ("op_start", {"op_id": "upd-1", "kind": "update_computer"}), ("tool_call", {"tool": "update_computer", "args": {}}),
          ("run_start", {}), ("op_start", {"op_id": "upd-1", "kind": "update_computer"}), ("op_result", {"op_id": "upd-1", "status": "already_applied"})]
    put_run(world, "b-aaaaaaaaaaaa-1", "done", events=ev)
    ok = task(world, "06", "kills", [], [("transcript", {"run": "latest", "interrupted": [{"kind": "update_computer"}]})])
    code, text = go(world, ok)
    assert code == 0 and "[PASS] 06 kills" in text and "evidence: interrupted update_computer: upd-1 (tool call sent, no answer)" in text
    missed = task(world, "06", "kills", [], [("transcript", {"run": "latest", "interrupted": [{"kind": "update_computer"}, {"kind": "ticket"}]})])
    code, text = go(world, missed)
    assert code == 1 and "[FAIL] 06 kills" in text and "did not interrupt any ticket op" in text and "the window was missed" in text
