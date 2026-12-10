"""Step 3.3: unit tests for session_info, list_entity_tree, the inventory tools and the ticket tools."""

from __future__ import annotations

import re

from mcp_server.testing.mock_glpi import jr
from mcp_server.tools.tickets import KINDS, items_marker, ticket_marker

ENG = 4


def lost():
    return jr(504, {"error": "upstream_timeout"})


# --- session_info / list_entity_tree ---------------------------------------------------------


def test_session_info_always_has_all_six_can_create_keys(onboarding, inventory):
    for world, role in ((onboarding, "onboarding"), (inventory, "inventory")):
        env = world.call("session_info")
        assert env["status"] == "ok" and env["result"]["role"] == role
        assert sorted(env["result"]["can_create"]) == sorted(["entity", "location", "group", "user", "supplier", "category"])
        assert all(isinstance(v, bool) for v in env["result"]["can_create"].values())
        assert env["result"]["entity_id"] and env["result"]["writes"] == 0


def test_session_info_reports_what_the_profile_can_create(onboarding):
    onboarding.mock.rights = {"entity": 1, "location": 7, "group": 7, "user": 7, "contact_enterprise": 7, "itilcategory": 3}
    cc = onboarding.call("session_info")["result"]["can_create"]
    assert cc == {"entity": False, "location": True, "group": True, "user": True, "supplier": True, "category": False}


def test_session_info_with_a_dead_session_is_SESSION_FAILED_not_no_rights(onboarding):
    onboarding.mock.full_session_dead = True
    assert onboarding.call("session_info")["code"] == "SESSION_FAILED"


def test_list_entity_tree_is_the_session_subtree_in_input_spelling(onboarding, india):
    paths = [e["path"] for e in onboarding.call("list_entity_tree")["result"]["entities"]]
    assert "Root > Acme" in paths and "Root > Acme > India > Engineering" in paths and "Root > Acme > Europe > Berlin" in paths
    assert not any("Root entity" in p for p in paths)
    narrow = india.call("list_entity_tree")["result"]
    assert sorted(e["path"] for e in narrow["entities"]) == ["Root > Acme > India", "Root > Acme > India > Engineering", "Root > Acme > India > Sales"]
    assert narrow["total"] == 3


def test_list_entity_tree_refuses_outside_the_subtree_without_a_call(india):
    before = len(india.mock.calls)
    assert india.call("list_entity_tree", {"entity_path": "Root > Acme > Europe"})["code"] == "OUT_OF_SCOPE"
    assert len(india.mock.calls) == before
    assert india.call("list_entity_tree", {"entity_path": "Root > Acme > India > Nope"})["code"] == "NOT_FOUND"


# --- list_computers --------------------------------------------------------------------------


def test_list_computers_returns_raw_ids_for_the_session_entity_only(inventory):
    inventory.mock.data["Computer"].append({"id": 9, "name": "OTHER", "serial": "X", "entities_id": 3, "states_id": 1, "locations_id": 0, "users_id": 0, "is_deleted": 0, "is_template": 0})
    inventory.mock.data["Computer"].append({"id": 10, "name": "GONE", "serial": "Y", "entities_id": ENG, "states_id": 1, "locations_id": 0, "users_id": 0, "is_deleted": 1, "is_template": 0})
    env = inventory.call("list_computers")
    rows = env["result"]["computers"]
    assert [r["id"] for r in rows] == [1, 2, 3, 4, 5] and env["result"]["total"] == 5
    assert rows[0] == {"id": 1, "name": "ENG-LT-001", "serial": "5CG2307X13", "entity_path": "Root > Acme > India > Engineering", "states_id": 2, "locations_id": 9, "users_id": 19}


def test_list_computers_empty_is_verified_not_assumed(inventory):
    inventory.mock.data["Computer"] = []
    assert inventory.call("list_computers")["result"] == {"computers": [], "total": 0, "empty_verified": True}


def test_list_computers_after_session_expiry_never_reports_none(inventory):
    inventory.mock.expire_all()
    assert inventory.call("list_computers")["result"]["total"] == 5


def test_list_computers_upstream_failure_is_a_refusal_not_an_empty_list(inventory):
    inventory.mock.script("GET", "/Computer", *[jr(502, {"error": "injected_502"}) for _ in range(6)])
    assert inventory.call("list_computers")["code"] == "UPSTREAM_UNAVAILABLE"


# --- find_computers_by_serial ----------------------------------------------------------------


def test_find_by_serial_is_equality_not_substring_and_every_serial_is_a_key(inventory):
    env = inventory.call("find_computers_by_serial", {"serials": ["SN10", "NOPE", "DUP"]})
    matches = env["result"]["matches"]
    assert [r["id"] for r in matches["SN10"]] == [2]  # SN100 is NOT a match
    assert matches["NOPE"] == [] and [r["id"] for r in matches["DUP"]] == [4, 5]
    assert env["result"]["total_computers"] == 5


def test_find_by_serial_input_refusals(inventory):
    assert inventory.call("find_computers_by_serial", {})["code"] == "MISSING_REQUIRED_FIELD"
    assert inventory.call("find_computers_by_serial", {"serials": []})["code"] == "INVALID_VALUE"
    assert inventory.call("find_computers_by_serial", {"serials": [1]})["code"] == "INVALID_VALUE"


# --- resolve_computer_values -----------------------------------------------------------------


def test_resolve_values_builds_name_maps_and_never_proves_a_location(inventory):
    r = inventory.call("resolve_computer_values")["result"]
    assert r["states"] == {"Certified 2026-Q4": 1, "In use": 2, "In repair": 3}
    assert r["locations"] == {"Floor 3 Lab": 9, "Floor 4 Lab": 10}
    assert r["locations_in_scope"] == [] and r["users"]["nisha.menon"] == 19
    assert any("T1" in n for n in r["notes"])


def test_resolve_values_reports_ids_that_have_no_readable_name(inventory):
    inventory.mock.data["Computer"][0]["states_id"] = 77  # no name for it
    r = inventory.call("resolve_computer_values")["result"]
    assert 77 in r["unresolved_ids"]["states_id"] and 77 not in r["states"].values()


# --- update_computer -------------------------------------------------------------------------


def test_update_computer_applies_only_differing_fields_and_reads_back(inventory):
    env = inventory.call("update_computer", {"computer_id": 2, "expected": {"states_id": 1}, "target": {"states_id": 2, "users_id": 18}})
    assert env["result"] == {"outcome": "applied", "computer_id": 2, "changed": ["states_id"]}
    assert env["readback"]["fields_match"] is True and inventory.backend.writes == 1
    assert inventory.mock.data["Computer"][1]["states_id"] == 2


def test_update_computer_second_run_is_already_applied_with_no_write(inventory):
    args = {"computer_id": 2, "expected": {"states_id": 1}, "target": {"states_id": 2}}
    inventory.call("update_computer", args)
    again = inventory.call("update_computer", args)
    assert again["result"] == {"outcome": "already_applied", "computer_id": 2, "changed": []}
    assert inventory.backend.writes == 1


def test_update_computer_conflict_when_the_value_moved_underneath(inventory):
    env = inventory.call("update_computer", {"computer_id": 3, "expected": {"states_id": 1}, "target": {"states_id": 2}})
    assert env["code"] == "CONFLICT" and env["details"]["current"] == 3 and inventory.backend.writes == 0


def test_update_computer_refuses_every_location_target_out_of_scope(inventory):
    for loc in (9, 12, 99999):
        env = inventory.call("update_computer", {"computer_id": 2, "target": {"locations_id": loc}})
        assert env["code"] == "OUT_OF_SCOPE"
    assert inventory.backend.writes == 0


def test_update_computer_unresolvable_state_or_user_is_NOT_FOUND(inventory):
    assert inventory.call("update_computer", {"computer_id": 2, "target": {"states_id": 55}})["code"] == "NOT_FOUND"
    assert inventory.call("update_computer", {"computer_id": 2, "target": {"users_id": 55}})["code"] == "NOT_FOUND"
    assert inventory.call("update_computer", {"computer_id": 99, "target": {"states_id": 2}})["code"] == "NOT_FOUND"
    assert inventory.backend.writes == 0


def test_update_computer_input_refusals(inventory):
    assert inventory.call("update_computer", {"target": {"states_id": 2}})["code"] == "MISSING_REQUIRED_FIELD"
    assert inventory.call("update_computer", {"computer_id": 2})["code"] == "MISSING_REQUIRED_FIELD"
    assert inventory.call("update_computer", {"computer_id": 2, "target": {"name": "x"}})["code"] == "INVALID_VALUE"
    assert inventory.call("update_computer", {"computer_id": 2, "target": {}})["code"] in ("INVALID_VALUE", "MISSING_REQUIRED_FIELD")


def test_update_computer_lost_answer_that_did_commit_is_applied_by_lookup(inventory):
    inventory.mock.script_dropped_write("PUT", "/Computer/2")
    env = inventory.call("update_computer", {"computer_id": 2, "expected": {"states_id": 1}, "target": {"states_id": 2}})
    assert env["result"]["outcome"] == "applied" and inventory.backend.writes == 1
    assert inventory.calls("PUT", "/Computer/2") == 1  # never sent twice


def test_update_computer_lost_answer_that_did_not_commit_is_unknown(inventory):
    inventory.mock.script("PUT", "/Computer/2", lost())
    env = inventory.call("update_computer", {"computer_id": 2, "expected": {"states_id": 1}, "target": {"states_id": 2}})
    assert env["status"] == "unknown" and env["glpi_id"] == 2
    retry = inventory.call("update_computer", {"computer_id": 2, "expected": {"states_id": 1}, "target": {"states_id": 2}})
    assert retry["result"]["outcome"] == "applied"


def test_update_computer_right_missing_is_a_refusal(inventory):
    inventory.mock.script("PUT", "/Computer/2", jr(403, ["ERROR_RIGHT_MISSING", "no"]))
    assert inventory.call("update_computer", {"computer_id": 2, "expected": {"states_id": 1}, "target": {"states_id": 2}})["code"] == "GLPI_RIGHT_MISSING"


# --- discrepancy tickets -----------------------------------------------------------------------

ITEMS = [{"item_key": "SN1|unmapped_state", "line": "SN1: state 'Retired' is not in the vocabulary"}]


def ticket_args(**kw):
    return {"kind": "unmapped_state", "title": "Unmapped states in inventory.csv", "items": ITEMS, **kw}


def test_marker_shapes_are_hex_and_use_the_entity_id():
    key = ticket_marker(4, "unmapped_state")
    assert re.fullmatch(r"RECONKEY-[0-9a-f]{16}", key) and key != ticket_marker(3, "unmapped_state") and key != ticket_marker(4, "duplicate_serial")
    assert re.fullmatch(r"RECONITEMS-[0-9a-f]{16}", items_marker(["b", "a"])) and items_marker(["b", "a"]) == items_marker(["a", "b"])
    assert len({ticket_marker(4, k) for k in KINDS}) == 7


def test_ensure_ticket_creates_once_and_reads_back(inventory):
    env = inventory.call("ensure_discrepancy_ticket", ticket_args())
    assert env["status"] == "ok" and env["result"]["outcome"] == "created" and env["result"]["followup_id"] is None
    assert env["readback"]["listed"] and env["readback"]["fields_match"]
    row = inventory.mock.data["Ticket"][-1]
    assert env["result"]["marker"] in row["content"] and env["result"]["items_marker"] in row["content"] and "SN1|unmapped_state" in row["content"]


def test_ensure_ticket_same_items_again_matches_with_no_write(inventory):
    inventory.call("ensure_discrepancy_ticket", ticket_args())
    before = inventory.backend.writes
    again = inventory.call("ensure_discrepancy_ticket", ticket_args(title="A different title"))  # never matched by title
    assert again["result"]["outcome"] == "matched_existing" and inventory.backend.writes == before
    assert len([t for t in inventory.mock.data["Ticket"] if "RECONKEY" in t.get("content", "")]) == 1


def test_ensure_ticket_new_items_add_exactly_one_followup_and_repeat_matches(inventory):
    inventory.call("ensure_discrepancy_ticket", ticket_args())
    more = ITEMS + [{"item_key": "SN2|unmapped_state", "line": "SN2: state 'Gone'"}]
    env = inventory.call("ensure_discrepancy_ticket", ticket_args(items=more))
    assert env["result"]["outcome"] == "followup_added" and env["result"]["followup_id"]
    assert len(inventory.mock.data["ITILFollowup"]) == 1
    again = inventory.call("ensure_discrepancy_ticket", ticket_args(items=more))
    assert again["result"]["outcome"] == "matched_existing" and len(inventory.mock.data["ITILFollowup"]) == 1


def test_ensure_ticket_seed_tickets_that_mention_serials_are_never_matched(inventory):
    inventory.mock.data["Ticket"][0]["content"] = "ENG-LT-007 SN1 unmapped_state unmapped state"
    assert inventory.call("ensure_discrepancy_ticket", ticket_args())["result"]["outcome"] == "created"


def test_ensure_ticket_two_marked_tickets_are_AMBIGUOUS(inventory):
    key = ticket_marker(ENG, "unmapped_state")
    for i in (21, 22):
        inventory.mock.data["Ticket"].append({"id": i, "name": "t", "content": key, "entities_id": ENG, "is_deleted": 0})
    env = inventory.call("ensure_discrepancy_ticket", ticket_args())
    assert env["code"] == "AMBIGUOUS" and env["details"]["ids"] == [21, 22] and inventory.backend.writes == 0


def test_ensure_ticket_input_refusals(inventory):
    assert inventory.call("ensure_discrepancy_ticket", {"title": "t", "items": ITEMS})["code"] == "MISSING_REQUIRED_FIELD"
    assert inventory.call("ensure_discrepancy_ticket", ticket_args(kind="made_up"))["code"] == "INVALID_VALUE"
    assert inventory.call("ensure_discrepancy_ticket", ticket_args(items=ITEMS + ITEMS))["code"] == "INVALID_VALUE"
    assert inventory.call("ensure_discrepancy_ticket", ticket_args(items=[]))["code"] == "INVALID_VALUE"
    assert inventory.backend.writes == 0


def test_ensure_ticket_lost_create_answer_that_committed_is_found_not_duplicated(inventory):
    inventory.mock.script_dropped_write("POST", "/Ticket")
    env = inventory.call("ensure_discrepancy_ticket", ticket_args())
    assert env["result"]["outcome"] == "created"
    assert len([t for t in inventory.mock.data["Ticket"] if "RECONKEY" in t.get("content", "")]) == 1


def test_ensure_ticket_lost_create_answer_that_did_not_commit_is_unknown_then_retry_creates_once(inventory):
    inventory.mock.script("POST", "/Ticket", lost())
    assert inventory.call("ensure_discrepancy_ticket", ticket_args())["status"] == "unknown"
    assert inventory.call("ensure_discrepancy_ticket", ticket_args())["result"]["outcome"] == "created"
    assert len([t for t in inventory.mock.data["Ticket"] if "RECONKEY" in t.get("content", "")]) == 1


def test_ensure_ticket_lost_followup_answer_is_resolved_by_lookup(inventory):
    inventory.call("ensure_discrepancy_ticket", ticket_args())
    inventory.mock.script_dropped_write("POST", "/ITILFollowup")
    more = ITEMS + [{"item_key": "SN9|unmapped_state", "line": "SN9"}]
    assert inventory.call("ensure_discrepancy_ticket", ticket_args(items=more))["result"]["outcome"] == "followup_added"
    assert len(inventory.mock.data["ITILFollowup"]) == 1


def test_list_discrepancy_tickets_shows_only_marked_tickets_with_kind_and_followups(inventory):
    assert inventory.call("list_discrepancy_tickets")["result"]["tickets"] == []
    inventory.call("ensure_discrepancy_ticket", ticket_args())
    more = ITEMS + [{"item_key": "SN2|unmapped_state", "line": "SN2"}]
    inventory.call("ensure_discrepancy_ticket", ticket_args(items=more))
    result = inventory.call("list_discrepancy_tickets")["result"]
    assert result["total"] == 1 and result["empty_verified"] is False
    t = result["tickets"][0]
    assert t["kind"] == "unmapped_state" and t["marker"] == ticket_marker(ENG, "unmapped_state")
    assert len(t["followups"]) == 1 and t["followups"][0]["items_marker"] == items_marker(["SN1|unmapped_state", "SN2|unmapped_state"])
    assert len(t["items_markers"]) == 2


def test_list_discrepancy_tickets_empty_is_verified_when_the_entity_has_no_tickets(inventory):
    inventory.mock.data["Ticket"] = []
    assert inventory.call("list_discrepancy_tickets")["result"] == {"tickets": [], "total": 0, "empty_verified": True}


def test_each_role_sees_only_its_own_tools_in_the_wrapper(inventory, onboarding):
    assert inventory.call("ensure_user", {"login": "x", "profile": "Admin", "recursive": True})["code"] == "TOOL_NOT_AVAILABLE"
    assert onboarding.call("update_computer", {"computer_id": 1, "target": {"states_id": 1}})["code"] == "TOOL_NOT_AVAILABLE"


def test_update_computer_accepts_an_unset_expected_value_of_zero(inventory):
    # A computer whose state is unset has states_id 0 in GLPI; that is a legitimate "expected".
    env = inventory.call("update_computer", {"computer_id": 3, "expected": {"users_id": 0}, "target": {"users_id": 18}})
    assert env["status"] == "ok" and env["result"]["changed"] == ["users_id"]
