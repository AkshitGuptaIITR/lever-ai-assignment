from pathlib import Path

import openpyxl
import pytest

from agents.agent_a.workbook import SHEET_ORDER, WorkbookError, clean_cell, load_workbook

WORKBOOK = Path(__file__).resolve().parents[2] / "workbook.xlsx"


@pytest.fixture(scope="module")
def wb():
    return load_workbook(WORKBOOK)


def make_xlsx(path, sheets):
    """Write a workbook from {sheet: [header, *rows]}, filling in the six expected sheets."""
    book = openpyxl.Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        ws = book.create_sheet(name)
        for r in rows:
            ws.append(r)
    book.save(path)
    return path


def test_the_six_sheets_load_in_contract_order(wb):
    assert tuple(wb.sheets) == SHEET_ORDER


def test_row_counts_per_sheet_match_the_workbook(wb):
    # Counts of the data rows in workbook.xlsx (findings.md "Agent A"): 54 rows in all.
    counts = {name: len(s.rows) for name, s in wb.sheets.items()}
    assert counts == {"Entities": 3, "Locations": 9, "Groups": 6, "Users": 24, "Suppliers": 5, "Categories": 7}


def test_row_numbers_are_the_excel_row_numbers(wb):
    assert [r.row_no for r in wb.sheets["Users"].rows] == list(range(2, 26))
    assert [r.row_no for r in wb.sheets["Locations"].rows] == list(range(2, 11))


def test_required_columns_come_from_the_star_in_the_header(wb):
    assert wb.sheets["Locations"].required == {"Entity path", "Name", "Visible to child entities"}
    assert wb.sheets["Users"].required == {"Login", "Entity path", "Profile", "Visible to child entities"}
    assert wb.sheets["Entities"].required == {"Name", "Parent path"}
    assert "Parent location" not in wb.sheets["Locations"].required
    assert "Locations" in wb.sheets and "Name*" not in wb.sheets["Locations"].columns


def test_a_blank_cell_is_none_and_is_not_filled_from_a_neighbour(wb):
    locations = {r.row_no: r for r in wb.sheets["Locations"].rows}
    assert locations[4].cells["Name"] == "Hyderabad Hub"
    assert locations[4].cells["Visible to child entities"] is None  # r3 above says "No", r5 below says "No"
    assert locations[4].cells["Parent location"] is None


def test_users_r10_has_no_profile_and_no_email_even_though_r2_has_both(wb):
    users = {r.row_no: r for r in wb.sheets["Users"].rows}
    assert users[2].cells["Login"] == users[10].cells["Login"] == "neha.kapoor"
    assert users[2].cells["Profile"] == "Self-Service"
    assert users[10].cells["Profile"] is None
    assert users[10].cells["Email"] is None
    assert users[10].blank_required() == ["Profile"]


def test_users_r23_has_no_visible_flag(wb):
    r23 = {r.row_no: r for r in wb.sheets["Users"].rows}[23]
    assert r23.cells["Login"] == "nandini.rao"
    assert r23.blank_required() == ["Visible to child entities"]


def test_workbook_hash_is_the_sha256_of_the_file(wb):
    import hashlib

    assert wb.sha256 == hashlib.sha256(WORKBOOK.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    "raw, expected",
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("\t\n", None),
        ("  Yes ", "Yes"),
        ("0", "0"),
        (0, "0"),  # a zero is a value, never "unset"
        (12.0, "12"),
        ("none", "none"),
        ("same as above", "same as above"),
        ("Mumbai  Office", "Mumbai  Office"),  # inner whitespace is not normalised
        ("mumbai office", "mumbai office"),  # case is not normalised
    ],
)
def test_clean_cell(raw, expected):
    assert clean_cell(raw) == expected


def _minimal():
    return {
        "Entities": [["Name*", "Parent path*", "Comment"]],
        "Locations": [["Entity path*", "Name*", "Parent location", "Visible to child entities*"]],
        "Groups": [["Entity path*", "Name*", "Visible to child entities*"]],
        "Users": [["Login*", "First name", "Last name", "Email", "Entity path*", "Profile*", "Visible to child entities*"]],
        "Suppliers": [["Entity path*", "Name*", "Type", "Phone"]],
        "Categories": [["Entity path*", "Name*", "Parent category"]],
    }


def test_fully_blank_rows_are_not_records_but_keep_row_numbers(tmp_path):
    sheets = _minimal()
    sheets["Groups"] += [["Root > Acme", "A", "Yes"], [None, None, None], ["  ", " ", None], ["Root > Acme", "B", "No"]]
    wb = load_workbook(make_xlsx(tmp_path / "w.xlsx", sheets))
    assert [(r.row_no, r.cells["Name"]) for r in wb.sheets["Groups"].rows] == [(2, "A"), (5, "B")]


def test_a_missing_sheet_is_a_workbook_error(tmp_path):
    sheets = _minimal()
    del sheets["Suppliers"]
    with pytest.raises(WorkbookError, match="Suppliers"):
        load_workbook(make_xlsx(tmp_path / "w.xlsx", sheets))


def test_a_missing_column_is_a_workbook_error(tmp_path):
    sheets = _minimal()
    sheets["Users"] = [["Login*", "Entity path*"]]
    with pytest.raises(WorkbookError, match="Profile"):
        load_workbook(make_xlsx(tmp_path / "w.xlsx", sheets))


def test_a_duplicate_column_is_a_workbook_error(tmp_path):
    sheets = _minimal()
    sheets["Groups"] = [["Entity path*", "Name*", "Name", "Visible to child entities*"]]
    with pytest.raises(WorkbookError, match="duplicate column"):
        load_workbook(make_xlsx(tmp_path / "w.xlsx", sheets))


def test_a_file_that_is_not_a_workbook_is_a_workbook_error(tmp_path):
    bad = tmp_path / "bad.xlsx"
    bad.write_bytes(b"this is not a zip file")
    with pytest.raises(WorkbookError, match="cannot read"):
        load_workbook(bad)


def test_a_missing_file_is_a_workbook_error(tmp_path):
    with pytest.raises(WorkbookError, match="cannot read"):
        load_workbook(tmp_path / "nope.xlsx")
