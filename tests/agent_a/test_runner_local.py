"""Runner logic that needs no tool envelopes: the right check, fail-closed, and the unique run_id.

Envelope-driven runner tests are in test_runner.py, on mcp_server.testing.fake_client.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from agents.agent_a.runner import Run, unique_run_id
from agents.agent_a.workbook import load_workbook
from mcp_server.testing.fake_client import FakeClient

WORKBOOK = Path(__file__).resolve().parents[2] / "workbook.xlsx"


@pytest.fixture()
def state():
    wb = load_workbook(WORKBOOK)
    client = FakeClient()  # no handlers: any tool call would be TOOL_NOT_AVAILABLE and show in .calls
    run = Run(client, wb, "Root > Acme")
    run.tree = {
        "Root > Acme": 1,
        "Root > Acme > India": 2,
        "Root > Acme > India > Sales": 3,
        "Root > Acme > India > Engineering": 4,
        "Root > Acme > Europe": 5,
        "Root > Acme > Europe > Berlin": 6,
    }
    run.tree_refreshed = True
    yield run
    assert client.calls == [], "these rows must be decided without calling a tool"


def row_result(run, sheet, row_no):
    row = next(r for r in run.wb.sheets[sheet].rows if r.row_no == row_no)
    return run._row(row)


FULL = {"entity": False, "location": True, "group": True, "user": True, "supplier": True, "category": True}


def test_a_false_right_skips_the_row_without_calling_a_tool(state):
    state.can_create = dict(FULL, group=False)
    r = row_result(state, "Groups", 2)  # Support in India
    assert (r.status, r.code) == ("skipped_with_reason", "GLPI_RIGHT_MISSING")
    assert r.resolve_hint


def test_a_missing_can_create_key_is_read_as_no_right_and_is_named(state):
    state.can_create = {k: v for k, v in FULL.items() if k != "group"}
    r = row_result(state, "Groups", 2)
    assert r.code == "GLPI_RIGHT_MISSING"
    assert "'group'" in r.reason and "no 'group' key" in r.reason


def test_the_not_checked_note_names_each_unresolved_reference(state):
    state.can_create = dict(FULL, user=False)
    r = row_result(state, "Users", 3)  # rajesh.menon, Technician
    assert r.code == "GLPI_RIGHT_MISSING"
    assert r.notes == ["Not checked: Profile 'Technician' (the right is checked before references are resolved)."]


def test_no_note_when_the_row_has_no_reference_to_check(state):
    state.can_create = dict(FULL, group=False)
    assert row_result(state, "Groups", 2).notes == []


def test_entities_r2_is_right_missing_when_the_right_is_false(state):
    state.can_create = FULL  # entity: False
    r = row_result(state, "Entities", 2)  # Operations
    assert (r.status, r.code) == ("skipped_with_reason", "GLPI_RIGHT_MISSING")
    assert "Root > Acme > India > Operations" in r.reason


def test_entities_r2_is_right_missing_when_the_key_is_absent(state):
    state.can_create = {k: v for k, v in FULL.items() if k != "entity"}
    r = row_result(state, "Entities", 2)
    assert r.code == "GLPI_RIGHT_MISSING"
    assert "no 'entity' key" in r.reason


def test_entities_r4_engineering_is_matched_whatever_the_right(state):
    state.can_create = {}
    r = row_result(state, "Entities", 4)
    assert (r.status, r.glpi_id) == ("matched_existing", 4)


def test_rows_in_a_missing_entity_name_the_entities_row(state):
    state.can_create = FULL
    state.results[("Entities", 2)] = row_result(state, "Entities", 2)
    r = row_result(state, "Locations", 10)  # Mumbai Office in India > Operations
    assert r.code == "NOT_FOUND"
    assert "Entities row 2" in r.resolve_hint and "GLPI_RIGHT_MISSING" in r.resolve_hint


def test_a_misspelt_entity_path_names_the_likely_fix_but_is_not_used(state):
    state.can_create = FULL
    r = row_result(state, "Users", 11)  # harish.babu in "India > Eng"
    assert (r.status, r.code) == ("skipped_with_reason", "NOT_FOUND")
    assert "Root > Acme > India > Engineering" in r.resolve_hint


# --- unique run_id -----------------------------------------------------------------------------


def fixed_clock(*times):
    it = iter(times)
    last = []

    def clock():
        try:
            last[:] = [next(it)]
        except StopIteration:
            pass
        return last[0]

    return clock


T0 = datetime(2026, 12, 10, 10, 15, 0, tzinfo=timezone.utc)


def test_run_id_is_used_as_is_when_nothing_exists(tmp_path):
    slept = []
    assert unique_run_id(tmp_path / "t", tmp_path / "r", clock=lambda: T0, sleep=slept.append) == "a-20261210T101500Z"
    assert slept == []


@pytest.mark.parametrize("taken", ["t/{id}.jsonl", "r/{id}.json", "r/{id}.md"])
def test_run_id_waits_a_second_when_a_transcript_or_report_exists(tmp_path, taken):
    first = "a-20261210T101500Z"
    f = tmp_path / taken.format(id=first)
    f.parent.mkdir(parents=True)
    f.write_text("x")
    slept = []
    run_id = unique_run_id(
        tmp_path / "t", tmp_path / "r", clock=fixed_clock(T0, T0, T0 + timedelta(seconds=1)), sleep=slept.append
    )
    assert run_id == "a-20261210T101501Z"
    assert slept == [1.0, 1.0]  # clock() answered T0 twice, then the next second


def test_the_run_id_keeps_the_contract_format(tmp_path):
    import re

    assert re.fullmatch(r"a-\d{8}T\d{6}Z", unique_run_id(tmp_path / "t", tmp_path / "r"))
