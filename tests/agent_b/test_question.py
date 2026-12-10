from __future__ import annotations

import io

import pytest

from agents.agent_b.planner import build_plan
from agents.agent_b.question import QUESTION, ask, normalise_answer, question_already_recorded, render_plan

ENTITY_PATH = "Root > Acme > India > Engineering"


@pytest.fixture
def plan(csv_file, computers, maps_proves):
    return build_plan(4, ENTITY_PATH, csv_file.rows, computers, maps_proves)


@pytest.fixture
def text(plan):
    return render_plan(run_id="b-abc-1", entity_path=ENTITY_PATH, plan_sha256=plan.sha256, ops=plan.ops, report=plan.report)


def test_render_lists_updates_downgrades_and_tickets(text):
    assert "COMPUTER UPDATES: 18 computers" in text
    assert "STATE DOWNGRADES (Certified -> other): 6" in text
    assert "DISCREPANCY TICKETS: 6" in text
    assert text.rstrip().endswith(QUESTION)


def test_downgrades_are_listed_separately(text):
    updates, rest = text.split("STATE DOWNGRADES")
    downgrades, _tickets = rest.split("DISCREPANCY TICKETS")
    for n in (23, 26, 27, 28, 29, 30):
        assert f"ENG-LT-0{n} (" in downgrades
        assert f"ENG-LT-0{n} (" not in updates  # their only change is the downgrade
    assert "Certified 2026-Q4 -> In use" in downgrades
    assert "ENG-LT-009" in updates and "state: In use -> Certified 2026-Q4" in updates


def test_render_shows_blocked_and_skipped_reasons(text):
    for fragment in ("duplicate_serial", "unknown_serial", "missing_required_field", "unmapped_state",
                     "out_of_scope_value", "asset_name_mismatch", "ENG-LT-023-OLD", "Berlin Office"):
        assert fragment in text


def test_render_is_deterministic(plan):
    kw = dict(run_id="b-abc-1", entity_path=ENTITY_PATH, plan_sha256=plan.sha256, ops=plan.ops, report=plan.report)
    assert render_plan(**kw) == render_plan(**kw)


def test_render_in_fail_closed_mode_names_unresolved_values(csv_file, computers, maps_fail_closed):
    p = build_plan(4, ENTITY_PATH, csv_file.rows, computers, maps_fail_closed)
    t = render_plan(run_id="r", entity_path=ENTITY_PATH, plan_sha256=p.sha256, ops=p.ops, report=p.report)
    assert "COMPUTER UPDATES: 16 computers" in t and "unresolved_value: 8 item(s)" in t


@pytest.mark.parametrize("raw,expected", [("yes", "yes"), (" YES \n", "yes"), ("Yes", "yes"),
                                          ("y", "no"), ("no", "no"), ("", "no"), (None, "no"), ("yes please", "no")])
def test_only_an_exact_yes_approves(raw, expected):
    assert normalise_answer(raw) == expected


def test_ask_with_flag_prints_the_question_and_does_not_read_stdin():
    out = io.StringIO()
    stdin = io.StringIO("yes\n")
    assert ask("PLAN\n" + QUESTION, answer_flag="no", stdin=stdin, stdout=out) == ("no", "flag", "no")
    assert "PLAN" in out.getvalue() and QUESTION in out.getvalue()
    assert stdin.read() == "yes\n"  # untouched


def test_ask_reads_stdin_when_there_is_no_flag():
    out = io.StringIO()
    assert ask("Q", stdin=io.StringIO("yes\n"), stdout=out) == ("yes", "stdin", "yes")
    assert ask("Q", stdin=io.StringIO("maybe\n"), stdout=out) == ("no", "stdin", "maybe")


def test_ask_at_eof_declines():
    assert ask("Q", stdin=io.StringIO(""), stdout=io.StringIO()) == ("no", "stdin", None)


def test_ask_can_print_through_a_callback():
    lines = []
    ask("Q", answer_flag="yes", print_fn=lines.append)
    assert lines == ["Q"]


def test_question_is_recorded_once_per_plan():
    ev = [{"event": "run_start"}, {"event": "question", "plan_sha256": "abc"}]
    assert question_already_recorded(ev, "abc")
    assert not question_already_recorded(ev, "def")
    assert not question_already_recorded([], "abc")


def test_header_count_and_listed_rows_agree_and_skipped_rows_are_counted(text, plan):
    # Audit finding 7: 18 computers are counted, fewer are listed because the 6 downgrades have their own section.
    updates_part = text.split("STATE DOWNGRADES")[0]
    listed = sum(1 for line in updates_part.splitlines() if line.startswith("  ENG-LT-"))
    assert listed == 12  # 18 updates, minus the 6 whose only change is the downgrade
    assert f"  {listed} listed here; 6 state downgrades are counted above but listed in the next section" in text
    assert len(plan.report["skipped"]) > 0
    assert f"SKIPPED ROWS: {len(plan.report['skipped'])} CSV rows get no update" in text
