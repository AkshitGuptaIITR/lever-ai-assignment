import json
from datetime import datetime, timezone

import pytest

from agents.agent_a.report import RowResult, build_report, new_run_id, render_markdown, write_report


def sample_rows():
    return [
        RowResult("Locations", 2, "Root > Acme > India | Mumbai Office", "matched_existing", glpi_id=4),
        RowResult("Locations", 3, "Root > Acme > India > Engineering | Pune Lab", "created", glpi_id=21, notes=["a | b"]),
        RowResult(
            "Locations", 4, "Root > Acme > India | Hyderabad Hub", "skipped_with_reason",
            code="MISSING_REQUIRED_FIELD", reason="Required field(s) blank", resolve_hint="Fill it in",
        ),
        RowResult("Users", 9, "jonas.weber", "unknown", glpi_id=None, reason="504 injected_timeout"),
    ]


def make_report(**over):
    kw = dict(
        run_id="a-20261210T101500Z", entity="Root > Acme", workbook="workbook.xlsx", workbook_sha256="ab" * 32,
        rows=sample_rows(), writes=2, started_at="2026-12-10T10:15:00Z", finished_at="2026-12-10T10:16:00Z", exit_code=0,
    )
    kw.update(over)
    return build_report(**kw)


def test_run_id_format():
    assert new_run_id(datetime(2026, 12, 10, 10, 15, 0, tzinfo=timezone.utc)) == "a-20261210T101500Z"


def test_counts_cover_all_four_statuses_even_when_zero():
    rep = make_report()
    assert rep["counts"] == {
        "created": 1, "matched_existing": 1, "skipped_with_reason": 1, "unknown": 1, "transient": 0, "rows": 4,
    }
    assert rep["counts_by_sheet"]["Users"] == {"created": 0, "matched_existing": 0, "skipped_with_reason": 0, "unknown": 1}


def test_every_row_carries_the_contract_keys():
    row = make_report()["rows"][0]
    assert set(row) == {"sheet", "row", "key", "status", "code", "reason", "resolve_hint", "glpi_id", "notes", "details"}
    assert row["details"] == {}  # always present, an empty object when the tool sent none


def test_writes_none_is_kept_as_null_not_zero():
    assert make_report(writes=None)["writes"] is None
    assert make_report(writes=0)["writes"] == 0


def test_an_unknown_status_is_refused():
    with pytest.raises(ValueError):
        RowResult("Users", 2, "x", "done")


def test_markdown_lists_each_row_and_escapes_pipes():
    md = render_markdown(make_report())
    assert "# Agent A report a-20261210T101500Z" in md
    assert "**4 rows:** 1 created, 1 matched existing, 1 skipped with reason, 1 unknown. Run again:" in md
    assert "| 4 | Root > Acme > India \\| Hyderabad Hub | skipped_with_reason | MISSING_REQUIRED_FIELD |" in md
    assert "Note: a \\| b" in md
    assert "Writes forwarded to GLPI: 2" in md


def transient_rows():
    return [
        RowResult("Groups", 2, "Root > Acme | A", "created", glpi_id=1),
        RowResult("Groups", 3, "Root > Acme | B", "skipped_with_reason", code="UPSTREAM_UNAVAILABLE", reason="502s"),
        RowResult("Groups", 4, "Root > Acme | C", "skipped_with_reason", code="SESSION_FAILED", reason="no session"),
        RowResult("Groups", 5, "Root > Acme | D", "skipped_with_reason", code="INTERNAL", reason="boom"),
        RowResult("Groups", 6, "Root > Acme | E", "skipped_with_reason", code="GLPI_RIGHT_MISSING", reason="no right"),
        RowResult("Groups", 7, "Root > Acme | F", "skipped_with_reason", code="CONFLICT", reason="differs"),
    ]


def test_transient_counts_only_the_three_transient_codes_on_skipped_rows():
    counts = make_report(rows=transient_rows())["counts"]
    assert counts["transient"] == 3
    assert counts["skipped_with_reason"] == 5  # transient is a subset of the skips, not an extra status
    assert counts["unknown"] == 0


def test_an_unknown_row_with_a_transient_looking_code_is_not_counted_as_transient():
    rows = [RowResult("Groups", 2, "x", "unknown", code="INTERNAL")]
    assert make_report(rows=rows)["counts"]["transient"] == 0


def test_markdown_summary_says_run_again_when_rows_are_transient_and_not_otherwise():
    md = render_markdown(make_report(rows=transient_rows()))
    assert "5 skipped with reason, 0 unknown, 3 transient. Run again:" in md
    clean = [RowResult("Groups", 2, "x", "created", glpi_id=1), RowResult("Groups", 3, "y", "skipped_with_reason", code="CONFLICT")]
    md = render_markdown(make_report(rows=clean))
    assert "Run again" not in md and "transient" not in md
    assert "**2 rows:** 1 created, 0 matched existing, 1 skipped with reason, 0 unknown." in md


def test_a_rows_details_are_a_structured_field_in_json_and_short_ones_show_in_markdown():
    rows = [
        RowResult("Users", 3, "rajesh.menon", "skipped_with_reason", code="GLPI_RIGHT_MISSING", details={"profile": "Technician", "written": False}),
        RowResult("Users", 9, "jonas.weber", "skipped_with_reason", code="CONFLICT", details={"existing": ["x" * 100], "written": False}),
    ]
    rep = make_report(rows=rows)
    assert rep["rows"][0]["details"] == {"profile": "Technician", "written": False}  # machine-checkable
    md = render_markdown(rep)
    assert 'Details: {"profile":"Technician","written":false}' in md
    assert "x" * 100 not in md  # too long for the .md; the .json has it
    assert rep["rows"][1]["details"]["existing"] == ["x" * 100]


def test_write_report_writes_json_and_md_that_agree(tmp_path):
    rep = make_report()
    json_path, md_path = write_report(rep, tmp_path / "reports" / "agent-a")
    assert json_path.name == "a-20261210T101500Z.json" and md_path.name == "a-20261210T101500Z.md"
    assert json.loads(json_path.read_text(encoding="utf-8")) == rep
    assert "Hyderabad Hub" in md_path.read_text(encoding="utf-8")


def test_the_same_inputs_give_the_same_report_bytes(tmp_path):
    a, _ = write_report(make_report(), tmp_path / "a")
    b, _ = write_report(make_report(), tmp_path / "b")
    assert a.read_bytes() == b.read_bytes()
