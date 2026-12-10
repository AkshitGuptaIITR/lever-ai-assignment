from __future__ import annotations

import sys
import textwrap

import pytest

from agents.agent_b.checkpoint import CheckpointStore
from harness.__main__ import main
from harness.golden import GoldenError, expand_argv, load_tasks, unfinished_state

EXAMPLE = textwrap.dedent(
    """\
    id: "06"
    name: b-kill-resume
    requires: [seed_computers]
    steps:
      - run: [python, -m, agents.agent_b, run, --csv, inventory.csv, --answer, "yes", --state-dir, "{state}"]
        kill_on: {event: op_start, n: 6}
      - run: [python, -m, agents.agent_b, run, --csv, inventory.csv, --state-dir, "{state}"]
        kill_on: {event: op_start, match: "ticket-", n: 1}
      - run: [python, -m, agents.agent_b, run, --csv, inventory.csv, --state-dir, "{state}"]
        expect_exit: 0
    assert:
      - transcript: {run: latest, event: question, count: 1}
      - checkpoint: {phase: done}
      - mcp: {role: inventory, tool: list_discrepancy_tickets, each_marker_count: 1}
      - report: {file: audit, all: "match == true"}
      - server_log: {rule: forwarded_puts_per_op}
    """
)


def write(tmp_path, name, text):
    (tmp_path / name).write_text(text, encoding="utf-8")


def test_the_design_example_loads(tmp_path):
    write(tmp_path, "06-b-kill-resume.yaml", EXAMPLE)
    (t,) = load_tasks(tmp_path)
    assert (t.id, t.name, t.requires) == ("06", "b-kill-resume", ("seed_computers",))
    assert [s.kill_on for s in t.steps] == [{"event": "op_start", "n": 6}, {"event": "op_start", "match": "ticket-", "n": 1}, None]
    assert t.steps[2].expect_exit == 0
    assert [k for k, _ in t.asserts] == ["transcript", "checkpoint", "mcp", "report", "server_log"]


def test_tasks_load_in_file_order(tmp_path):
    for n in ("10", "02", "01"):
        write(tmp_path, f"{n}-x.yaml", f'id: "{n}"\nname: x\nassert:\n  - exit_code: 0\n')
    assert [t.id for t in load_tasks(tmp_path)] == ["01", "02", "10"]


def test_assert_only_task_is_allowed(tmp_path):
    write(tmp_path, "02-a-refusals.yaml", 'id: "02"\nname: a-refusals\nassert:\n  - report: {file: a-first-run}\n')
    assert load_tasks(tmp_path)[0].steps == ()


@pytest.mark.parametrize(
    "text,fragment",
    [
        ("- not a mapping\n", "mapping"),
        ('id: 6\nname: x\nassert:\n  - exit_code: 0\n', "'id' must be"),
        ('id: "01"\nname: x\nbogus: 1\nassert:\n  - exit_code: 0\n', "unknown key"),
        ('id: "01"\nname: x\nassert:\n  - nonsense: 1\n', "unknown kind 'nonsense'"),
        ('id: "01"\nname: x\nassert:\n  - exit_code: 0\n    report: {}\n', "exactly one kind"),
        ('id: "01"\nname: x\n', "at least one assertion"),
        ('id: "01"\nname: x\nsteps:\n  - run: []\nassert:\n  - exit_code: 0\n', "non-empty list"),
        ('id: "01"\nname: x\nsteps:\n  - run: [a]\n    kill_on: {n: 2}\nassert:\n  - exit_code: 0\n', "needs 'event'"),
        ('id: "01"\nname: x\nsteps:\n  - run: [a]\n    kill_on: {event: e, n: 0}\nassert:\n  - exit_code: 0\n', "positive"),
        ('id: "01"\nname: x\nsteps:\n  - run: [a]\n    extra: 1\nassert:\n  - exit_code: 0\n', "keys must be"),
        ('id: "01"\nname: x\nrequires: seed\nassert:\n  - exit_code: 0\n', "'requires'"),
        ("id: [unclosed\n", "not valid YAML"),
    ],
)
def test_malformed_files_fail_the_load_and_name_the_file(tmp_path, text, fragment):
    write(tmp_path, "01-x.yaml", text)
    with pytest.raises(GoldenError) as exc:
        load_tasks(tmp_path)
    assert "01-x.yaml" in str(exc.value) and fragment in str(exc.value)


def test_file_name_must_match_the_id(tmp_path):
    write(tmp_path, "07-x.yaml", 'id: "01"\nname: x\nassert:\n  - exit_code: 0\n')
    with pytest.raises(GoldenError, match="start with the id"):
        load_tasks(tmp_path)


def test_duplicate_ids_are_refused(tmp_path):
    write(tmp_path, "01-a.yaml", 'id: "01"\nname: a\nassert:\n  - exit_code: 0\n')
    write(tmp_path, "01-b.yaml", 'id: "01"\nname: b\nassert:\n  - exit_code: 0\n')
    with pytest.raises(GoldenError, match="also used"):
        load_tasks(tmp_path)


def test_expand_argv_replaces_leading_python_and_placeholders():
    argv = expand_argv(("python", "-m", "agents.agent_b", "--state-dir", "{state}"), {"state": "S"})
    assert argv == [sys.executable, "-m", "agents.agent_b", "--state-dir", "S"]
    assert expand_argv(("echo", "python"), {}) == ["echo", "python"]  # only a leading python


def test_cli_list_and_only(tmp_path, capsys):
    write(tmp_path, "06-b-kill-resume.yaml", EXAMPLE)
    write(tmp_path, "01-a.yaml", 'id: "01"\nname: a\nassert:\n  - exit_code: 0\n')
    assert main(["golden", "--golden-dir", str(tmp_path), "--list"]) == 0
    out = capsys.readouterr().out
    assert out.index("01  a") < out.index("06  b-kill-resume")
    assert main(["golden", "--golden-dir", str(tmp_path), "--list", "--only", "06"]) == 0
    assert "01  a" not in capsys.readouterr().out
    assert main(["golden", "--golden-dir", str(tmp_path), "--only", "99"]) == 3


def test_cli_reports_a_malformed_file_with_exit_3(tmp_path, capsys):
    write(tmp_path, "01-x.yaml", "id: [unclosed\n")
    assert main(["golden", "--golden-dir", str(tmp_path), "--list"]) == 3
    assert "01-x.yaml" in capsys.readouterr().err


def test_golden_refuses_to_start_with_an_unfinished_run(tmp_path, tiny_plan, capsys):
    write(tmp_path, "01-a.yaml", 'id: "01"\nname: a\nassert:\n  - exit_code: 0\n')
    state = tmp_path / "state"
    cp = CheckpointStore(state).create("Root > Acme > India > Engineering", 4, "c" * 64, tiny_plan)
    assert unfinished_state(state) == [cp.run_id]
    assert main(["golden", "--golden-dir", str(tmp_path), "--state-dir", str(state)]) == 3
    assert cp.run_id in capsys.readouterr().err


def test_golden_run_is_honest_about_not_being_built(tmp_path, capsys):
    write(tmp_path, "01-a.yaml", 'id: "01"\nname: a\nassert:\n  - exit_code: 0\n')
    assert main(["golden", "--golden-dir", str(tmp_path), "--state-dir", str(tmp_path / "state")]) == 1
    assert "not implemented" in capsys.readouterr().err
