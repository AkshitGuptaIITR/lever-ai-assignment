"""M2 audit: a failed readback is never ok (contract 4.3), a rejected write is never INTERNAL, list_users per role."""

from __future__ import annotations

import pytest

from mcp_server.backend.base import NotApplied
from mcp_server.testing.mock_glpi import INJECTED_502, jr
from mcp_server.tools.common import refusal_from_outcome
from mcp_server.tools.tickets import ticket_marker

ENG = "Root > Acme > India > Engineering"


def wrong_value(field, value):
    def mutate(row, mock):
        row[field] = value

    return mutate


def wrong_entity(row, mock):
    # Listed under the entity (an ancestor's recursive row), but not OWNED by it.
    row["entities_id"], row["is_recursive"] = 2, 1


def not_listed(row, mock):
    row["entities_id"] = 3  # Sales: invisible from Engineering


def assert_written_conflict(env, *, listed, fields_match):
    assert env["status"] == "refused" and env["code"] == "CONFLICT", env
    d = env["details"]
    assert d["written"] is True and d["id"] and d["listed"] is listed, d
    if fields_match is not None:
        assert d["fields_match"] is fields_match, d


CASES = [  # tool, args, itemtype, field to corrupt
    ("ensure_location", {"entity_path": ENG, "name": "RB Loc", "recursive": False}, "Location", "name"),
    ("ensure_group", {"entity_path": ENG, "name": "RB Group", "recursive": False}, "Group", "name"),
    ("ensure_supplier", {"entity_path": ENG, "name": "RB Supplier", "phone": "+91 1"}, "Supplier", "phonenumber"),
    ("ensure_category", {"entity_path": ENG, "name": "RB Cat"}, "ITILCategory", "name"),
]


@pytest.mark.parametrize("tool, args, itemtype, field", CASES)
def test_ensure_tool_listed_with_a_wrong_value_is_CONFLICT_written_true(onboarding, tool, args, itemtype, field):
    onboarding.mock.mutate_after[f"POST {itemtype}"] = wrong_value(field, "somebody else")
    assert_written_conflict(onboarding.call(tool, args), listed=True, fields_match=False)
    assert onboarding.backend.writes == 1


@pytest.mark.parametrize("tool, args, itemtype, field", CASES)
def test_ensure_tool_listed_in_the_wrong_entity_is_CONFLICT(onboarding, tool, args, itemtype, field):
    onboarding.mock.mutate_after[f"POST {itemtype}"] = wrong_entity
    assert_written_conflict(onboarding.call(tool, args), listed=False, fields_match=None)


@pytest.mark.parametrize("tool, args, itemtype, field", CASES)
def test_ensure_tool_not_listed_at_all_is_unknown_with_the_id(onboarding, tool, args, itemtype, field):
    onboarding.mock.mutate_after[f"POST {itemtype}"] = not_listed
    env = onboarding.call(tool, args)
    assert env["status"] == "unknown" and env["glpi_id"], env


def test_a_readback_listing_that_fails_after_the_write_is_unknown_with_the_id(onboarding):
    def break_listing(row, mock):
        mock.script("GET", "/Location", *[INJECTED_502() for _ in range(30)])

    onboarding.mock.mutate_after["POST Location"] = break_listing
    env = onboarding.call("ensure_location", {"entity_path": ENG, "name": "RB Loc", "recursive": False})
    assert env["status"] == "unknown" and env["glpi_id"], env


def test_recursive_record_not_seen_from_the_child_entity_is_CONFLICT(onboarding):
    def hide_from_children(row, mock):
        row["is_recursive"] = 0  # GLPI stored it as not recursive although recursive was asked

    onboarding.mock.mutate_after["POST Group"] = hide_from_children
    env = onboarding.call("ensure_group", {"entity_path": "Root > Acme > India", "name": "RB Group", "recursive": True})
    assert env["code"] == "CONFLICT" and env["details"]["written"] is True


USER = {"entity_path": ENG, "login": "rb.user", "first_name": "Rb", "last_name": "User", "email": "rb@acme.example", "profile": "Self-Service", "recursive": False}


def test_ensure_user_wrong_stored_name_is_CONFLICT_written_true(onboarding):
    onboarding.mock.mutate_after["POST User"] = wrong_value("firstname", "Other")
    assert_written_conflict(onboarding.call("ensure_user", USER), listed=True, fields_match=False)


def test_ensure_user_compares_the_email_it_wrote(onboarding):
    def other_email(row, mock):
        for m in mock.data["UserEmail"]:
            if m["users_id"] == row["id"]:
                m["email"] = "someone.else@acme.example"

    onboarding.mock.mutate_after["POST User"] = other_email
    assert_written_conflict(onboarding.call("ensure_user", USER), listed=True, fields_match=False)


def test_ensure_user_not_listed_is_unknown_with_the_id(onboarding):
    def hide(row, mock):
        for a in mock.data["Profile_User"]:
            if a["users_id"] == row["id"]:
                a["entities_id"] = 3  # an authorization elsewhere: the user is not in the Engineering listing

    onboarding.mock.mutate_after["POST User"] = hide
    env = onboarding.call("ensure_user", USER)
    assert env["status"] == "unknown" and env["glpi_id"]


def test_ensure_user_substituted_profile_keeps_its_details_and_gains_the_id(onboarding):
    onboarding.mock.substitute_profile = {3: 1}
    env = onboarding.call("ensure_user", {**USER, "profile": "Admin", "recursive": False})
    d = env["details"]
    assert env["code"] == "CONFLICT" and d["written"] is True and d["user_id"] == d["id"] and d["granted_profile"] == "Self-Service"


def test_update_computer_listed_with_a_wrong_value_is_CONFLICT(inventory):
    inventory.mock.mutate_after["PUT Computer"] = wrong_value("states_id", 3)
    env = inventory.call("update_computer", {"computer_id": 2, "expected": {"states_id": 1}, "target": {"states_id": 2}})
    assert_written_conflict(env, listed=True, fields_match=False)


def test_update_computer_listed_in_the_wrong_entity_is_CONFLICT(inventory):
    inventory.mock.mutate_after["PUT Computer"] = wrong_entity
    env = inventory.call("update_computer", {"computer_id": 2, "expected": {"states_id": 1}, "target": {"states_id": 2}})
    assert_written_conflict(env, listed=False, fields_match=None)


def test_update_computer_not_listed_is_unknown_with_the_id(inventory):
    inventory.mock.mutate_after["PUT Computer"] = not_listed
    env = inventory.call("update_computer", {"computer_id": 2, "expected": {"states_id": 1}, "target": {"states_id": 2}})
    assert env["status"] == "unknown" and env["glpi_id"] == 2


TICKET = {"kind": "unmapped_state", "title": "RB ticket", "items": [{"item_key": "S1|unmapped_state", "line": "S1"}]}


def test_ticket_create_listed_with_a_wrong_title_is_CONFLICT(inventory):
    inventory.mock.mutate_after["POST Ticket"] = wrong_value("name", "another title")
    assert_written_conflict(inventory.call("ensure_discrepancy_ticket", TICKET), listed=True, fields_match=False)


def test_ticket_create_listed_in_the_wrong_entity_is_CONFLICT(inventory):
    inventory.mock.mutate_after["POST Ticket"] = wrong_entity
    assert_written_conflict(inventory.call("ensure_discrepancy_ticket", TICKET), listed=False, fields_match=None)


def test_ticket_create_not_listed_is_unknown_with_the_id(inventory):
    inventory.mock.mutate_after["POST Ticket"] = not_listed
    env = inventory.call("ensure_discrepancy_ticket", TICKET)
    assert env["status"] == "unknown" and env["glpi_id"]


def test_followup_with_the_ticket_listed_in_the_wrong_entity_is_CONFLICT(inventory):
    inventory.call("ensure_discrepancy_ticket", TICKET)
    ticket = next(t for t in inventory.mock.data["Ticket"] if ticket_marker(4, "unmapped_state") in t.get("content", ""))

    def move_ticket(row, mock):
        ticket["entities_id"], ticket["is_recursive"] = 2, 1

    inventory.mock.mutate_after["POST ITILFollowup"] = move_ticket
    more = TICKET["items"] + [{"item_key": "S2|unmapped_state", "line": "S2"}]
    assert_written_conflict(inventory.call("ensure_discrepancy_ticket", {**TICKET, "items": more}), listed=False, fields_match=None)


def test_followup_not_listed_under_its_ticket_is_unknown_with_the_ticket_id(inventory):
    inventory.call("ensure_discrepancy_ticket", TICKET)

    def lose(row, mock):
        row["items_id"] = 9999

    inventory.mock.mutate_after["POST ITILFollowup"] = lose
    more = TICKET["items"] + [{"item_key": "S2|unmapped_state", "line": "S2"}]
    env = inventory.call("ensure_discrepancy_ticket", {**TICKET, "items": more})
    assert env["status"] == "unknown" and env["glpi_id"]


# --- rejected writes are never INTERNAL (contract 4.3, M2 audit) ----------------------------------------


def test_permission_text_on_ERROR_GLPI_ADD_is_GLPI_RIGHT_MISSING(onboarding):
    onboarding.mock.script("POST", "/Location", jr(400, ["ERROR_GLPI_ADD", "You don't have permission to perform this action."]))
    env = onboarding.call("ensure_location", {"entity_path": ENG, "name": "X", "recursive": False})
    assert env["code"] == "GLPI_RIGHT_MISSING" and env["details"]["written"] is False


def test_put_answered_false_is_CONFLICT_written_false(inventory):
    inventory.mock.script("PUT", "/Computer/2", jr(200, [{"2": False, "message": "refused by a rule"}]))
    env = inventory.call("update_computer", {"computer_id": 2, "expected": {"states_id": 1}, "target": {"states_id": 2}})
    assert env["code"] == "CONFLICT" and env["details"]["written"] is False


def test_any_other_definitive_rejection_is_CONFLICT_not_INTERNAL(onboarding):
    onboarding.mock.script("POST", "/Group", jr(400, ["ERROR_GLPI_ADD", "Something odd happened"]))
    env = onboarding.call("ensure_group", {"entity_path": ENG, "name": "X", "recursive": False})
    assert env["code"] == "CONFLICT" and env["details"]["written"] is False and env["code"] != "INTERNAL"


def test_internal_stays_for_a_failure_with_no_glpi_answer_behind_it():
    env = refusal_from_outcome(NotApplied("INTERNAL", "boom"), what="x")
    assert env["code"] == "INTERNAL"


def test_a_session_failure_hint_does_not_talk_about_rights():
    env = refusal_from_outcome(NotApplied("SESSION_FAILED", "initSession failed"), what="x")
    assert env["code"] == "SESSION_FAILED" and "right" not in env["resolve_hint"]


# --- list_users per role --------------------------------------------------------------------------------


def test_list_users_for_inventory_is_null_with_a_note_and_never_queries_the_partial_listings(inventory):
    env = inventory.call("list_users")
    users = env["result"]["users"]
    assert env["status"] == "ok" and env["result"]["total"] == len(users) == 2
    assert all(u["authorizations"] is None and u["email"] is None for u in users)
    assert any("does not read authorizations" in n for n in env["result"]["notes"])
    for itemtype in ("Profile_User", "UserEmail", "Profile"):
        assert inventory.calls("GET", f"/{itemtype}") == 0


def test_list_users_for_onboarding_is_unchanged_and_has_no_notes(onboarding):
    env = onboarding.call("list_users", {"entity_path": ENG})
    row = next(u for u in env["result"]["users"] if u["login"] == "aditya.kulkarni")
    assert row["email"] == "aditya.kulkarni@acme.example" and row["authorizations"][0]["profile"] == "Self-Service"
    assert "notes" not in env["result"]


def test_list_users_never_names_an_entity_outside_the_session_subtree(india):
    # India's session cannot see Acme (its parent): an authorization there has null entity fields.
    india.mock.data["Profile_User"].append({"id": 50, "users_id": 18, "profiles_id": 1, "entities_id": 1, "is_recursive": 1})
    users = india.call("list_users", {"entity_path": "Root > Acme > India > Engineering"})["result"]["users"]
    auths = next(u for u in users if u["login"] == "aditya.kulkarni")["authorizations"]
    inside = [a for a in auths if a["entity_id"] == 4]
    outside = [a for a in auths if a["entity_id"] is None]
    assert len(inside) == 1 and len(outside) == 1 and outside[0]["entity_path"] is None and outside[0]["profile_id"] == 1


# --- smaller points --------------------------------------------------------------------------------------


def test_two_ids_with_the_same_state_name_are_left_out_of_the_map_and_reported(inventory):
    inventory.mock.expand_names["states_id"][7] = "In use"  # a second state called 'In use'
    inventory.mock.data["Computer"][2]["states_id"] = 7
    r = inventory.call("resolve_computer_values")["result"]
    assert "In use" not in r["states"] and r["states"]["Certified 2026-Q4"] == 1
    assert any("'In use'" in n and "[2, 7]" in n for n in r["notes"])
    assert inventory.call("update_computer", {"computer_id": 2, "expected": {"states_id": 1}, "target": {"states_id": 2}})["code"] == "NOT_FOUND"


def test_update_computer_without_expected_is_a_conflict_when_the_value_differs(inventory):
    env = inventory.call("update_computer", {"computer_id": 2, "target": {"states_id": 2}})
    assert env["code"] == "CONFLICT" and env["details"]["expected"] is None and inventory.backend.writes == 0


def test_an_empty_target_is_INVALID_VALUE(inventory):
    assert inventory.call("update_computer", {"computer_id": 2, "target": {}})["code"] == "INVALID_VALUE"


def test_list_entity_tree_refuses_a_bad_path_before_any_glpi_call_even_with_refresh(india):
    before = len(india.mock.calls)
    env = india.call("list_entity_tree", {"entity_path": "Root > Acme > Europe", "refresh": True})
    assert env["code"] == "OUT_OF_SCOPE" and len(india.mock.calls) == before
