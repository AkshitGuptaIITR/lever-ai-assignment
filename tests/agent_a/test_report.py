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
    assert rep["counts"] == {"created": 1, "matched_existing": 1, "skipped_with_reason": 1, "unknown": 1, "rows": 4}
    assert rep["counts_by_sheet"]["Users"] == {"created": 0, "matched_existing": 0, "skipped_with_reason": 0, "unknown": 1}


def test_every_row_carries_the_contract_keys():
    row = make_report()["rows"][0]
    assert set(row) == {"sheet", "row", "key", "status", "code", "reason", "resolve_hint", "glpi_id", "notes"}


def test_writes_none_is_kept_as_null_not_zero():
    assert make_report(writes=None)["writes"] is None
    assert make_report(writes=0)["writes"] == 0


def test_an_unknown_status_is_refused():
    with pytest.raises(ValueError):
        RowResult("Users", 2, "x", "done")


def test_markdown_lists_each_row_and_escapes_pipes():
    md = render_markdown(make_report())
    assert "# Agent A report a-20261210T101500Z" in md
    assert "**4 rows:** 1 created, 1 matched existing, 1 skipped with reason, 1 unknown." in md
    assert "| 4 | Root > Acme > India \\| Hyderabad Hub | skipped_with_reason | MISSING_REQUIRED_FIELD |" in md
    assert "Note: a \\| b" in md
    assert "Writes forwarded to GLPI: 2" in md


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
