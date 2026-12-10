"""Step 3.3: a unit test group per onboarding tool (success, each refusal it can return, unknown)."""

from __future__ import annotations

from mcp_server.testing.mock_glpi import jr


def lost_uncommitted():
    return jr(504, {"error": "upstream_timeout"})  # a lost answer for a write GLPI never saw


# --- ensure_location -----------------------------------------------------------------------


def test_ensure_location_creates_and_reads_back_in_the_entitys_own_listing(onboarding):
    env = onboarding.call("ensure_location", {"entity_path": "Root > Acme > India", "name": "Floor 5 Lab", "recursive": True})
    assert env["status"] == "ok" and env["result"]["outcome"] == "created"
    assert env["readback"] == {"entity_path": "Root > Acme > India", "id": env["result"]["id"], "listed": True, "fields_match": True, "child_checked": True}
    assert onboarding.backend.writes == 1


def test_ensure_location_matches_by_scope_not_by_name_alone(onboarding):
    same_entity = onboarding.call("ensure_location", {"entity_path": "Root > Acme > India", "name": "Mumbai Office", "recursive": True})
    assert same_entity["result"] == {"outcome": "matched_existing", "id": 4, "notes": [], "entity_path": "Root > Acme > India"}
    assert onboarding.backend.writes == 0
    # Same name exists in Acme and India (inherited into Engineering), but not IN Engineering: it is created there.
    eng = onboarding.call("ensure_location", {"entity_path": "Root > Acme > India > Engineering", "name": "Mumbai Office", "recursive": False})
    assert eng["result"]["outcome"] == "created" and eng["result"]["id"] not in (1, 4)


def test_ensure_location_refuses_a_conflict_a_near_match_and_a_missing_parent(onboarding):
    conflict = onboarding.call("ensure_location", {"entity_path": "Root > Acme > India", "name": "Mumbai Office", "recursive": False})
    assert conflict["code"] == "CONFLICT" and conflict["details"]["field"] == "recursive"
    near = onboarding.call("ensure_location", {"entity_path": "Root > Acme > India > Sales", "name": "Mumbai Office", "recursive": False})
    assert near["code"] == "AMBIGUOUS" and near["details"]["ids"] == [7]
    parent = onboarding.call("ensure_location", {"entity_path": "Root > Acme > India", "name": "Server Room", "parent_location": "Floor 5 Lab", "recursive": False})
    assert parent["code"] == "NOT_FOUND" and onboarding.backend.writes == 0


def test_ensure_location_with_a_parent_in_the_same_entity(onboarding):
    onboarding.call("ensure_location", {"entity_path": "Root > Acme > India", "name": "Floor 5 Lab", "recursive": True})
    env = onboarding.call("ensure_location", {"entity_path": "Root > Acme > India", "name": "Server Room", "parent_location": "Floor 5 Lab", "recursive": True})
    assert env["status"] == "ok" and env["result"]["outcome"] == "created"


def test_ensure_location_required_scope_and_input_refusals(onboarding, india):
    assert onboarding.call("ensure_location", {"name": "X"})["code"] == "MISSING_REQUIRED_FIELD"
    assert onboarding.call("ensure_location", {"name": "X", "recursive": True, "entity_path": "Root > Acme > India > Eng"})["code"] == "NOT_FOUND"
    before = len(india.mock.calls)
    env = india.call("ensure_location", {"name": "X", "recursive": True, "entity_path": "Root > Acme > Europe"})
    assert env["code"] == "OUT_OF_SCOPE" and len(india.mock.calls) == before  # refused before any GLPI call


def test_ensure_location_lost_answer_is_resolved_by_lookup_and_never_duplicates(onboarding):
    onboarding.mock.script_dropped_write("POST", "/Location")
    env = onboarding.call("ensure_location", {"entity_path": "Root > Acme > India", "name": "Kolkata Office", "recursive": True})
    assert env["status"] == "ok" and env["result"]["outcome"] == "created" and "lost" in env["result"]["notes"][0]
    assert [r["name"] for r in onboarding.mock.data["Location"]].count("Kolkata Office") == 1
    again = onboarding.call("ensure_location", {"entity_path": "Root > Acme > India", "name": "Kolkata Office", "recursive": True})
    assert again["result"]["outcome"] == "matched_existing"


def test_ensure_location_unresolved_lost_answer_is_unknown_and_safe_to_retry(onboarding):
    onboarding.mock.script("POST", "/Location", lost_uncommitted())
    env = onboarding.call("ensure_location", {"entity_path": "Root > Acme > India", "name": "Kolkata Office", "recursive": True})
    assert env["status"] == "unknown" and env["safe_to_retry"] is True
    retry = onboarding.call("ensure_location", {"entity_path": "Root > Acme > India", "name": "Kolkata Office", "recursive": True})
    assert retry["result"]["outcome"] == "created"  # the retry checked first, found nothing, and created once


def test_ensure_location_right_missing_is_a_structured_refusal(onboarding):
    onboarding.mock.script("POST", "/Location", jr(403, ["ERROR_RIGHT_MISSING", "no"]))
    assert onboarding.call("ensure_location", {"entity_path": "Root > Acme > India", "name": "Z", "recursive": True})["code"] == "GLPI_RIGHT_MISSING"


# --- ensure_group --------------------------------------------------------------------------


def test_ensure_group_created_matched_and_conflict(onboarding):
    new = onboarding.call("ensure_group", {"entity_path": "Root > Acme > India", "name": "Data Team", "recursive": False})
    assert new["result"]["outcome"] == "created" and new["readback"]["fields_match"] is True
    # "Support" exists only in Europe: in India it is created, not matched.
    support = onboarding.call("ensure_group", {"entity_path": "Root > Acme > India", "name": "Support", "recursive": True})
    assert support["result"]["outcome"] == "created"
    assert onboarding.call("ensure_group", {"entity_path": "Root > Acme", "name": "IT Operations", "recursive": True})["result"]["outcome"] == "matched_existing"
    assert onboarding.call("ensure_group", {"entity_path": "Root > Acme", "name": "IT Operations", "recursive": False})["code"] == "CONFLICT"
    assert onboarding.call("ensure_group", {"entity_path": "Root > Acme > India > Engineering", "name": "Platform Team", "recursive": False})["result"]["id"] == 5


def test_ensure_group_unknown_after_a_lost_answer(onboarding):
    onboarding.mock.script("POST", "/Group", lost_uncommitted())
    assert onboarding.call("ensure_group", {"entity_path": "Root > Acme", "name": "Data Team", "recursive": True})["status"] == "unknown"


# --- ensure_supplier -----------------------------------------------------------------------


def test_ensure_supplier_created_with_type_and_phone_never_recursive(onboarding):
    env = onboarding.call("ensure_supplier", {"entity_path": "Root > Acme", "name": "Sify Technologies", "type": "Network", "phone": "+91 1"})
    assert env["result"]["outcome"] == "created" and env["readback"]["fields_match"] is True
    row = next(r for r in onboarding.mock.data["Supplier"] if r["name"] == "Sify Technologies")
    assert row["is_recursive"] == 0 and row["suppliertypes_id"] == 3 and row["phonenumber"] == "+91 1"


def test_ensure_supplier_blank_phone_keeps_glpis_value_and_says_so(onboarding):
    env = onboarding.call("ensure_supplier", {"entity_path": "Root > Acme > India", "name": "Redington Distribution", "type": "Distributor", "phone": ""})
    assert env["result"]["outcome"] == "matched_existing"
    assert any("phone" in n and "+91 44 4224 3353" in n for n in env["result"]["notes"])
    assert onboarding.backend.writes == 0


def test_ensure_supplier_refusals(onboarding):
    assert onboarding.call("ensure_supplier", {"entity_path": "Root > Acme > India", "name": "Redington Distribution", "phone": "+91 99"})["code"] == "CONFLICT"
    bad = onboarding.call("ensure_supplier", {"entity_path": "Root > Acme", "name": "N", "type": "Wizards"})
    assert bad["code"] == "INVALID_VALUE" and "Hardware" in bad["resolve_hint"]
    assert onboarding.call("ensure_supplier", {"entity_path": "Root > Acme", "name": "N", "recursive": True})["code"] == "INVALID_VALUE"  # not an input: D7 fixes it


# --- ensure_category -----------------------------------------------------------------------


def test_ensure_category_created_under_a_parent_matched_and_missing_parent(onboarding):
    new = onboarding.call("ensure_category", {"entity_path": "Root > Acme", "name": "Monitors", "parent_category": "Hardware"})
    assert new["result"]["outcome"] == "created" and new["readback"]["fields_match"] is True
    row = next(r for r in onboarding.mock.data["ITILCategory"] if r["name"] == "Monitors")
    assert row["is_recursive"] == 1 and row["itilcategories_id"] == 1
    assert onboarding.call("ensure_category", {"entity_path": "Root > Acme", "name": "Laptop", "parent_category": "Hardware"})["result"]["outcome"] == "matched_existing"
    assert onboarding.call("ensure_category", {"entity_path": "Root > Acme", "name": "VPN", "parent_category": "Network"})["code"] == "NOT_FOUND"


def test_ensure_category_same_name_under_another_parent_is_a_different_record(onboarding):
    onboarding.call("ensure_category", {"entity_path": "Root > Acme", "name": "Software"})
    env = onboarding.call("ensure_category", {"entity_path": "Root > Acme", "name": "Laptop", "parent_category": "Software"})
    assert env["result"]["outcome"] == "created" and env["result"]["id"] != 2


def test_ensure_category_near_match_and_lost_answer(onboarding):
    assert onboarding.call("ensure_category", {"entity_path": "Root > Acme", "name": "hardware"})["code"] == "AMBIGUOUS"
    onboarding.mock.script("POST", "/ITILCategory", lost_uncommitted())
    assert onboarding.call("ensure_category", {"entity_path": "Root > Acme", "name": "Security"})["status"] == "unknown"


# --- ensure_user ---------------------------------------------------------------------------

USER = {"entity_path": "Root > Acme > India > Engineering", "login": "kiran.naidu", "first_name": "Kiran", "last_name": "Naidu", "email": "kiran@acme.example", "profile": "Self-Service", "recursive": False}


def test_ensure_user_creates_user_and_authorization_in_one_write_and_reads_back(onboarding):
    env = onboarding.call("ensure_user", USER)
    assert env["status"] == "ok" and env["result"]["outcome"] == "created"
    assert env["readback"]["listed"] and env["readback"]["fields_match"]
    assert onboarding.calls("POST", "/User") == 1 and onboarding.calls("POST", "/Profile_User") == 0
    assert onboarding.backend.writes == 1


def test_ensure_user_second_run_matches_with_no_write(onboarding):
    onboarding.call("ensure_user", USER)
    before = onboarding.backend.writes
    again = onboarding.call("ensure_user", USER)
    assert again["result"]["outcome"] == "matched_existing" and onboarding.backend.writes == before


def test_ensure_user_admin_is_granted(onboarding):
    env = onboarding.call("ensure_user", {**USER, "login": "maya.iyer", "profile": "Admin", "entity_path": "Root > Acme", "recursive": True})
    assert env["result"]["outcome"] == "created"


def test_ensure_user_technician_is_refused_before_any_write_and_identically_on_the_second_run(onboarding):
    args = {**USER, "login": "omar.khan", "profile": "Technician"}
    first = onboarding.call("ensure_user", args)
    second = onboarding.call("ensure_user", args)
    assert first == second
    assert first["code"] == "GLPI_RIGHT_MISSING" and first["details"]["written"] is False
    assert "must create this user" in first["resolve_hint"]
    assert onboarding.calls("POST", "/User") == 0 and onboarding.backend.writes == 0  # ZERO write calls


def test_ensure_user_an_existing_user_with_an_ungrantable_profile_is_matched_as_usual(onboarding):
    onboarding.mock.data["Profile_User"].append({"id": 9, "users_id": 18, "profiles_id": 6, "entities_id": 4, "is_recursive": 0})
    # aditya.kulkarni already holds Technician at Engineering (added above): no grant is needed, so it matches.
    env = onboarding.call("ensure_user", {**USER, "login": "aditya.kulkarni", "first_name": "Aditya", "last_name": "Kulkarni", "email": "aditya.kulkarni@acme.example", "profile": "Technician"})
    assert env["result"]["outcome"] == "matched_existing" and onboarding.backend.writes == 0


def test_ensure_user_conflicts_when_the_login_exists_with_another_authorization_or_value(onboarding):
    other = onboarding.call("ensure_user", {**USER, "login": "aditya.kulkarni", "profile": "Admin"})
    assert other["code"] == "CONFLICT" and other["details"]["written"] is False
    name = onboarding.call("ensure_user", {**USER, "login": "aditya.kulkarni", "first_name": "Adi"})
    assert name["code"] == "CONFLICT" and name["details"]["field"] == "first_name"
    assert onboarding.backend.writes == 0


def test_ensure_user_safety_net_a_silently_substituted_profile_is_a_conflict_after_the_write(onboarding):
    onboarding.mock.substitute_profile = {3: 1}  # GLPI answers success but gives Self-Service instead of Admin (T6)
    env = onboarding.call("ensure_user", {**USER, "login": "maya.iyer", "profile": "Admin", "entity_path": "Root > Acme", "recursive": True})
    assert env["code"] == "CONFLICT"
    assert env["details"]["written"] is True and env["details"]["granted_profile"] == "Self-Service" and env["details"]["user_id"]


def test_ensure_user_input_refusals(onboarding):
    assert onboarding.call("ensure_user", {**USER, "profile": "Wizard"})["code"] == "INVALID_VALUE"
    near = onboarding.call("ensure_user", {**USER, "login": "Aditya.Kulkarni"})
    assert near["code"] == "AMBIGUOUS"
    assert onboarding.call("ensure_user", {"login": "x", "recursive": True})["code"] == "MISSING_REQUIRED_FIELD"
    assert onboarding.backend.writes == 0


def test_ensure_user_lost_answer_is_resolved_by_lookup_and_unresolved_is_unknown(onboarding):
    onboarding.mock.script_dropped_write("POST", "/User")
    env = onboarding.call("ensure_user", USER)
    assert env["result"]["outcome"] == "created" and len([u for u in onboarding.mock.data["User"] if u["name"] == "kiran.naidu"]) == 1
    onboarding.mock.script("POST", "/User", lost_uncommitted())
    assert onboarding.call("ensure_user", {**USER, "login": "second.user"})["status"] == "unknown"


# --- the list tools ------------------------------------------------------------------------


def test_list_locations_as_the_ui_lists_them_includes_inherited_recursive_ones(onboarding):
    env = onboarding.call("list_locations", {"entity_path": "Root > Acme > India > Engineering"})
    names = sorted((r["name"], r["entity_path"]) for r in env["result"]["locations"])
    assert ("Floor 3 Lab", "Root > Acme > India > Engineering") in names and ("Mumbai Office", "Root > Acme > India") in names
    assert env["result"]["total"] == len(env["result"]["locations"]) and env["result"]["empty_verified"] is False
    sub = onboarding.call("list_locations", {"entity_path": "Root > Acme > Europe", "subtree": True})
    assert [r["name"] for r in sub["result"]["locations"]] == ["Berlin Office"] or "Berlin Office" in [r["name"] for r in sub["result"]["locations"]]


def test_list_tools_report_a_verified_empty_list(onboarding):
    env = onboarding.call("list_groups", {"entity_path": "Root > Acme > Europe > Berlin"})
    assert env["status"] == "ok" and env["result"]["total"] == 0 or env["result"]["groups"]  # Support is recursive from Europe
    onboarding.mock.data["Group"] = []
    empty = onboarding.call("list_groups", {})
    assert empty["result"] == {"groups": [], "total": 0, "empty_verified": True}


def test_list_groups_suppliers_categories_rows(onboarding):
    groups = onboarding.call("list_groups", {"entity_path": "Root > Acme > India"})["result"]["groups"]
    assert {"id": 3, "name": "India Helpdesk", "entity_path": "Root > Acme > India", "recursive": True} in groups
    suppliers = onboarding.call("list_suppliers", {"entity_path": "Root > Acme > India"})["result"]["suppliers"]
    assert {"id": 4, "name": "Redington Distribution", "entity_path": "Root > Acme > India", "recursive": False, "type": "Distributor", "phone": "+91 44 4224 3353"} in suppliers
    cats = onboarding.call("list_categories", {})["result"]["categories"]
    assert {"id": 2, "name": "Laptop", "completename": "Hardware > Laptop", "entity_path": "Root > Acme", "recursive": True, "parent_id": 1} in cats


def test_list_users_includes_authorizations_and_email(onboarding):
    users = onboarding.call("list_users", {"entity_path": "Root > Acme > India > Engineering"})["result"]["users"]
    aditya = next(u for u in users if u["login"] == "aditya.kulkarni")
    assert aditya["email"] == "aditya.kulkarni@acme.example" and aditya["active"] is True
    assert aditya["authorizations"] == [{"profile": "Self-Service", "profile_id": 1, "entity_id": 4, "entity_path": "Root > Acme > India > Engineering", "recursive": False}]


def test_lists_refuse_a_path_outside_the_session_without_any_call(india):
    before = len(india.mock.calls)
    for tool in ("list_locations", "list_groups", "list_users", "list_suppliers", "list_categories"):
        assert india.call(tool, {"entity_path": "Root > Acme > Europe"})["code"] == "OUT_OF_SCOPE"
    assert len(india.mock.calls) == before
