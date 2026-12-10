from pathlib import Path

import pytest

from agents.agent_a.rules import (
    AMBIGUOUS,
    DUPLICATE_ROW,
    MISSING_REQUIRED_FIELD,
    check_required,
    check_sheet,
    check_workbook,
    display_key,
    key_of,
)
from agents.agent_a.workbook import Row, Sheet, load_workbook

WORKBOOK = Path(__file__).resolve().parents[2] / "workbook.xlsx"

GROUP_COLS = ["Entity path", "Name", "Visible to child entities"]
GROUP_REQ = frozenset(GROUP_COLS)
USER_COLS = ["Login", "First name", "Last name", "Email", "Entity path", "Profile", "Visible to child entities"]
USER_REQ = frozenset({"Login", "Entity path", "Profile", "Visible to child entities"})


def group_sheet(*rows):
    """rows: (entity, name, visible); row numbers start at 2."""
    s = Sheet("Groups", GROUP_COLS, GROUP_REQ)
    for i, vals in enumerate(rows, start=2):
        s.rows.append(Row("Groups", i, dict(zip(GROUP_COLS, vals)), GROUP_REQ))
    return s


def user_sheet(*rows):
    s = Sheet("Users", USER_COLS, USER_REQ)
    for i, vals in enumerate(rows, start=2):
        s.rows.append(Row("Users", i, dict(zip(USER_COLS, vals)), USER_REQ))
    return s


@pytest.fixture(scope="module")
def wb():
    return load_workbook(WORKBOOK)


@pytest.fixture(scope="module")
def verdicts(wb):
    return check_workbook(wb)


# --- on workbook.xlsx itself -------------------------------------------------------------------


def test_exactly_the_three_rows_with_a_blank_required_cell_are_stopped(verdicts):
    assert sorted(verdicts) == [("Locations", 4), ("Users", 10), ("Users", 23)]
    assert all(v.code == MISSING_REQUIRED_FIELD for v in verdicts.values())


def test_locations_r4_hyderabad_hub_is_missing_visible_first(verdicts):
    v = verdicts[("Locations", 4)]
    assert v.code == MISSING_REQUIRED_FIELD
    assert v.details == {"fields": ["Visible to child entities"]}
    assert "Visible to child entities" in v.reason and "row 4" in v.reason


def test_users_r10_is_missing_profile_not_a_duplicate_of_r2(verdicts):
    v = verdicts[("Users", 10)]
    assert v.code == MISSING_REQUIRED_FIELD
    assert v.details == {"fields": ["Profile"]}
    # r10 repeats r2's login; that is only a note, the missing field stays the reason.
    assert any("row(s) 2" in n for n in v.notes)
    assert ("Users", 2) not in verdicts


def test_users_r23_is_missing_visible(verdicts):
    v = verdicts[("Users", 23)]
    assert v.code == MISSING_REQUIRED_FIELD
    assert v.details == {"fields": ["Visible to child entities"]}


def test_users_r9_and_r11_pass_the_offline_rules(verdicts):
    # r9 (profile conflict) and r11 (entity path not found) are decided at steps 3-7, with GLPI.
    assert ("Users", 9) not in verdicts
    assert ("Users", 11) not in verdicts


def test_no_row_of_workbook_xlsx_is_a_step_2_duplicate_or_conflict(verdicts):
    assert not [v for v in verdicts.values() if v.code in (DUPLICATE_ROW, AMBIGUOUS)]


def test_same_name_in_different_scope_is_not_a_duplicate(wb):
    # Mumbai Office appears in India (r2) and in Operations (r10); Chennai Lab and Pune Lab once each.
    keys = [key_of(r) for r in wb.sheets["Locations"].rows if r.cells["Name"] == "Mumbai Office"]
    assert len(keys) == 2 and keys[0] != keys[1]


# --- step 1 ------------------------------------------------------------------------------------


def test_step_1_lists_every_blank_required_field_in_column_order():
    row = Row("Users", 7, dict(zip(USER_COLS, ["x", None, None, None, "Root > Acme", None, None])), USER_REQ)
    v = check_required(row)
    assert v.details["fields"] == ["Profile", "Visible to child entities"]
    assert "row 7" in v.reason


def test_a_blank_optional_cell_is_fine():
    row = Row("Users", 7, dict(zip(USER_COLS, ["x", None, None, None, "Root > Acme", "Admin", "Yes"])), USER_REQ)
    assert check_required(row) is None


def test_step_1_wins_over_step_2():
    sheet = user_sheet(
        ("a.b", "A", "B", None, "Root > Acme", "Admin", "Yes"),
        ("a.b", "A", "B", None, "Root > Acme", None, "Yes"),  # a repeat, but Profile is blank
    )
    out = check_sheet(sheet)
    assert list(out) == [3]
    assert out[3].code == MISSING_REQUIRED_FIELD


def test_a_row_with_a_missing_required_field_is_never_a_candidate_for_step_2():
    # The incomplete row would conflict with the full one, but it must not drag the full one down.
    sheet = user_sheet(
        ("a.b", "A", "B", None, "Root > Acme", "Admin", "Yes"),
        ("a.b", "A", "B", None, "Root > Acme", None, "No"),
    )
    assert 2 not in check_sheet(sheet)


def test_zero_and_none_text_are_values_not_blanks():
    sheet = group_sheet(("Root > Acme", "Ops", "0"), ("Root > Acme", "Dev", "none"))
    assert check_sheet(sheet) == {}


# --- step 2 ------------------------------------------------------------------------------------


def test_an_identical_later_row_is_a_duplicate_of_the_first():
    out = check_sheet(group_sheet(("Root > Acme", "Ops", "Yes"), ("Root > Acme", "Ops", "Yes")))
    assert list(out) == [3]
    assert out[3].code == DUPLICATE_ROW
    assert out[3].reason == "duplicate of row 2"
    assert out[3].details == {"duplicate_of": 2}


def test_a_later_row_with_fewer_cells_is_a_duplicate_subset():
    sheet = user_sheet(
        ("a.b", "A", "B", "a.b@x.example", "Root > Acme", "Admin", "Yes"),
        ("a.b", None, None, None, "Root > Acme", "Admin", "Yes"),
    )
    out = check_sheet(sheet)
    assert list(out) == [3] and out[3].code == DUPLICATE_ROW


def test_three_identical_rows_are_both_duplicates_of_the_first():
    row = ("Root > Acme", "Ops", "Yes")
    out = check_sheet(group_sheet(row, row, row))
    assert {n: (v.code, v.details["duplicate_of"]) for n, v in out.items()} == {
        3: (DUPLICATE_ROW, 2),
        4: (DUPLICATE_ROW, 2),
    }


def test_conflicting_rows_are_all_ambiguous_and_name_every_row():
    sheet = user_sheet(
        ("a.b", "A", "B", None, "Root > Acme", "Admin", "Yes"),
        ("a.b", "A", "B", None, "Root > Acme", "Technician", "Yes"),
    )
    out = check_sheet(sheet)
    assert sorted(out) == [2, 3]
    for v in out.values():
        assert v.code == AMBIGUOUS
        assert v.details == {"rows": [2, 3], "differing_columns": ["Profile"]}
        assert "2, 3" in v.reason and "Profile" in v.reason
        assert v.resolve_hint


def test_a_repeat_in_a_conflicting_group_is_ambiguous_too():
    row = ("a.b", "A", "B", None, "Root > Acme", "Admin", "Yes")
    sheet = user_sheet(row, row, ("a.b", "A", "B", None, "Root > Acme", "Technician", "Yes"))
    out = check_sheet(sheet)
    assert {n: v.code for n, v in out.items()} == {2: AMBIGUOUS, 3: AMBIGUOUS, 4: AMBIGUOUS}
    assert out[3].details["rows"] == [2, 3, 4]


def test_a_later_row_that_adds_information_is_ambiguous_never_merged():
    sheet = user_sheet(
        ("a.b", None, None, None, "Root > Acme", "Admin", "Yes"),
        ("a.b", "A", "B", None, "Root > Acme", "Admin", "Yes"),
    )
    out = check_sheet(sheet)
    assert {n: v.code for n, v in out.items()} == {2: AMBIGUOUS, 3: AMBIGUOUS}
    assert out[2].details["differing_columns"] == ["First name", "Last name"]


def test_keys_are_exact_case_and_inner_whitespace_matter():
    sheet = group_sheet(("Root > Acme", "Support", "Yes"), ("Root > Acme", "support", "Yes"), ("Root > Acme", "Sup port", "Yes"))
    assert check_sheet(sheet) == {}


def test_the_same_name_in_another_entity_is_not_a_duplicate():
    sheet = group_sheet(("Root > Acme", "Support", "Yes"), ("Root > Acme > India", "Support", "Yes"))
    assert check_sheet(sheet) == {}


def test_the_parent_is_part_of_a_location_key():
    cols = ["Entity path", "Name", "Parent location", "Visible to child entities"]
    req = frozenset({"Entity path", "Name", "Visible to child entities"})
    s = Sheet("Locations", cols, req)
    s.rows.append(Row("Locations", 2, dict(zip(cols, ["Root > Acme", "Server Room", "Floor 5 Lab", "No"])), req))
    s.rows.append(Row("Locations", 3, dict(zip(cols, ["Root > Acme", "Server Room", "Floor 6 Lab", "No"])), req))
    assert check_sheet(s) == {}


# --- keys --------------------------------------------------------------------------------------


def test_display_keys(wb):
    users = {r.row_no: r for r in wb.sheets["Users"].rows}
    assert display_key(users[9]) == "jonas.weber"
    locations = {r.row_no: r for r in wb.sheets["Locations"].rows}
    assert display_key(locations[6]) == "Root > Acme > India > Engineering | Floor 5 Lab > Server Room"
    entities = {r.row_no: r for r in wb.sheets["Entities"].rows}
    assert display_key(entities[4]) == "Root > Acme > India > Engineering"


def test_a_row_with_a_blank_required_key_cell_has_no_key():
    row = Row("Groups", 2, dict(zip(GROUP_COLS, ["Root > Acme", None, "Yes"])), GROUP_REQ)
    assert key_of(row) is None
    assert display_key(row) is None
