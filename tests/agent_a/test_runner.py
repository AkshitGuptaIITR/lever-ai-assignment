"""The runner on FakeClient: the whole workbook against a stateful fake GLPI (contract v3.1)."""

import json
import time
from pathlib import Path

import openpyxl
import pytest

from agents.agent_a import runner
from agents.common.transcript import read_transcript
from mcp_server.testing.fake_client import FakeClient, fixture, ok, refused, unknown

WORKBOOK = Path(__file__).resolve().parents[2] / "workbook.xlsx"


def do_run(client, tmp_path, workbook=WORKBOOK, **kw):
    code = runner.run(
        client, workbook, reports_dir=tmp_path / "reports", transcripts_dir=tmp_path / "transcripts", **kw
    )
    reports = sorted((tmp_path / "reports").glob("*.json"))
    report = json.loads(reports[-1].read_text(encoding="utf-8")) if reports else None
    return code, report


def rows_by(report):
    return {(r["sheet"], r["row"]): r for r in report["rows"]}


@pytest.fixture()
def first(glpi, tmp_path):
    client = glpi.client()
    code, report = do_run(client, tmp_path)
    return code, report, rows_by(report), client


# --- first run, against the seed -----------------------------------------------------------------


def test_first_run_totals_match_contract_v31(first):
    code, report, _, _ = first
    assert code == 0
    assert report["counts"] == {
        "created": 23, "matched_existing": 14, "skipped_with_reason": 17, "unknown": 0, "transient": 0, "rows": 54,
    }


def test_first_run_totals_per_sheet(first):
    c = first[1]["counts_by_sheet"]

    def pick(s):
        return (c[s]["created"], c[s]["matched_existing"], c[s]["skipped_with_reason"])

    assert pick("Entities") == (0, 1, 2)
    assert pick("Locations") == (4, 2, 3)
    assert pick("Groups") == (2, 3, 1)
    assert pick("Users") == (10, 3, 11)
    assert pick("Suppliers") == (2, 3, 0)
    assert pick("Categories") == (5, 2, 0)


def test_the_report_has_one_entry_per_workbook_row_in_order(first):
    rows = first[1]["rows"]
    assert len(rows) == 54
    assert [r["sheet"] for r in rows][:3] == ["Entities"] * 3
    assert [r["row"] for r in rows if r["sheet"] == "Users"] == list(range(2, 26))


def test_missing_required_fields_are_reported_first(first):
    by = first[2]
    for sheet, row, field in [
        ("Locations", 4, "Visible to child entities"),
        ("Users", 10, "Profile"),
        ("Users", 23, "Visible to child entities"),
    ]:
        r = by[(sheet, row)]
        assert (r["status"], r["code"]) == ("skipped_with_reason", "MISSING_REQUIRED_FIELD")
        assert field in r["reason"]


def test_entities_r2_r3_cannot_be_created_and_r4_is_matched(first):
    by = first[2]
    assert by[("Entities", 2)]["code"] == by[("Entities", 3)]["code"] == "GLPI_RIGHT_MISSING"
    assert (by[("Entities", 4)]["status"], by[("Entities", 4)]["glpi_id"]) == ("matched_existing", 4)


def test_rows_in_entities_that_do_not_exist_name_the_entities_row(first):
    by = first[2]
    cases = [
        (("Locations", 10), 2), (("Groups", 6), 2), (("Users", 12), 2), (("Users", 13), 2),
        (("Locations", 7), 3), (("Users", 14), 3), (("Users", 15), 3),
    ]
    for key, entities_row in cases:
        r = by[key]
        assert r["code"] == "NOT_FOUND", key
        assert f"Entities row {entities_row}" in r["resolve_hint"], key


def test_users_r11_misspelt_entity_names_engineering_as_the_likely_fix(first):
    r = first[2][("Users", 11)]
    assert r["code"] == "NOT_FOUND"
    assert "Root > Acme > India > Engineering" in r["resolve_hint"]


def test_users_r9_is_a_conflict_and_technicians_are_right_missing(first):
    by = first[2]
    assert by[("Users", 9)]["code"] == "CONFLICT"
    for row in (3, 20, 22):  # rajesh.menon, sameer.qureshi, felix.braun: T6
        r = by[("Users", row)]
        assert (r["status"], r["code"]) == ("skipped_with_reason", "GLPI_RIGHT_MISSING"), row
        assert "Technician" in r["resolve_hint"]


def test_maya_iyer_is_created_as_admin(first):
    assert first[2][("Users", 21)]["status"] == "created"


def test_same_name_in_another_scope_is_created_not_matched(first):
    by = first[2]
    assert by[("Locations", 3)]["status"] == "created"  # Pune Lab in Engineering
    assert by[("Groups", 2)]["status"] == "created"  # Support in India
    assert by[("Locations", 2)]["status"] == "matched_existing"  # Mumbai Office in India


def test_a_child_is_created_after_its_parent(first):
    by, client = first[2], first[3]
    assert by[("Locations", 5)]["status"] == by[("Locations", 6)]["status"] == "created"
    order = [a["name"] for a in client.calls_to("ensure_location")]
    assert order.index("Floor 5 Lab") < order.index("Server Room")
    cats = [a["name"] for a in client.calls_to("ensure_category")]
    assert cats.index("Security") < cats.index("Phishing")


def test_blank_workbook_phone_keeps_glpis_value_and_says_so(first):
    r = first[2][("Suppliers", 3)]  # Redington
    assert r["status"] == "matched_existing"
    assert r["notes"] == ["blank phone in the input; GLPI keeps its value"]


def test_blank_cells_are_never_sent(first):
    client = first[3]
    assert all(v not in (None, "") for _, args in client.calls for v in args.values())
    redington = next(a for a in client.calls_to("ensure_supplier") if a["name"] == "Redington Distribution")
    assert "phone" not in redington and "type" not in redington


def test_recursive_is_sent_only_where_the_sheet_has_a_visible_column(first):
    client = first[3]
    for tool in ("ensure_supplier", "ensure_category"):
        assert all("recursive" not in a for a in client.calls_to(tool)), tool
    for tool in ("ensure_location", "ensure_group", "ensure_user"):
        assert all(isinstance(a["recursive"], bool) for a in client.calls_to(tool)), tool


def test_rows_stopped_by_a_rule_or_the_entity_check_never_reach_a_tool(first):
    client = first[3]
    sent = [a["login"] for a in client.calls_to("ensure_user")]
    assert not set(sent) & {"harish.babu", "zara.ahmed", "pranav.desai", "elena.novak", "tom.becker", "nandini.rao"}
    assert sent.count("neha.kapoor") == 1  # r2 only: r10 is missing its Profile


def test_writes_is_the_delta_of_session_info_writes(first, glpi):
    assert first[1]["writes"] == 23 == glpi.writes


def test_the_report_files_and_transcript_exist(first, tmp_path):
    report = first[1]
    assert (tmp_path / "reports" / f"{report['run_id']}.json").is_file()
    assert (tmp_path / "reports" / f"{report['run_id']}.md").is_file()
    t = read_transcript(tmp_path / "transcripts" / f"{report['run_id']}.jsonl")
    events = [e["event"] for e in t.events]
    assert events[0] == "run_start" and events[-1] == "run_end" and "report_written" in events
    assert t.events[-1]["exit_code"] == 0
    assert events.count("tool_call") == events.count("tool_result") == len(first[3].calls)


# --- second run: nothing changes -----------------------------------------------------------------


def test_second_run_changes_nothing(glpi, tmp_path):
    _, r1 = do_run(glpi.client(), tmp_path)
    time.sleep(1.1)  # the second run needs its own run_id
    code, r2 = do_run(glpi.client(), tmp_path)
    assert code == 0
    assert r2["run_id"] != r1["run_id"]
    assert r2["writes"] == 0
    assert r2["counts"] == {
        "created": 0, "matched_existing": 37, "skipped_with_reason": 17, "unknown": 0, "transient": 0, "rows": 54,
    }
    b1, b2 = rows_by(r1), rows_by(r2)
    for key, row in b1.items():
        if row["status"] == "created":
            assert b2[key]["status"] == "matched_existing", key
            assert b2[key]["glpi_id"] == row["glpi_id"], key
        else:
            assert (b2[key]["status"], b2[key]["code"]) == (row["status"], row["code"]), key


# --- unknown, refusals and exit codes ------------------------------------------------------------


def one_location_workbook(tmp_path):
    wb = openpyxl.load_workbook(WORKBOOK)
    for name in wb.sheetnames:
        ws = wb[name]
        ws.delete_rows(2, ws.max_row)
    wb["Locations"].append(["Root > Acme > India", "Kolkata Office", None, "Yes"])
    path = tmp_path / "one.xlsx"
    wb.save(path)
    return path


def session_client(handler):
    return FakeClient(
        {
            "session_info": fixture("session_info"),
            "list_entity_tree": fixture("list_entity_tree"),
            "ensure_location": handler,
        }
    )


def test_unknown_then_found_on_the_retry_is_created_with_a_note(tmp_path):
    client = session_client([fixture("ensure_location", "unknown"), fixture("ensure_location", "ok_matched")])
    code, report = do_run(client, tmp_path, one_location_workbook(tmp_path))
    row = report["rows"][0]
    assert code == 0 and len(client.calls_to("ensure_location")) == 2
    assert row["status"] == "created" and row["glpi_id"] == 5
    assert any("in-run retry" in n for n in row["notes"])


def test_unknown_twice_is_unknown_and_exit_4(tmp_path):
    client = session_client(unknown("504 injected_timeout", 77))
    code, report = do_run(client, tmp_path, one_location_workbook(tmp_path))
    row = report["rows"][0]
    assert code == 4 and len(client.calls_to("ensure_location")) == 2
    assert (row["status"], row["glpi_id"]) == ("unknown", 77)
    assert report["counts"]["unknown"] == 1


def test_unknown_then_created_stays_created_without_the_note(tmp_path):
    client = session_client([fixture("ensure_location", "unknown"), fixture("ensure_location", "ok")])
    _, report = do_run(client, tmp_path, one_location_workbook(tmp_path))
    assert report["rows"][0]["status"] == "created" and report["rows"][0]["notes"] == []


def test_a_refusal_is_copied_over_with_its_details_as_a_structured_field(tmp_path):
    env = refused("CONFLICT", "readback differs", "check it by hand", {"written": True, "id": 9})
    code, report = do_run(session_client(env), tmp_path, one_location_workbook(tmp_path))
    row = report["rows"][0]
    assert code == 0
    assert (row["status"], row["code"], row["resolve_hint"]) == ("skipped_with_reason", "CONFLICT", "check it by hand")
    assert "id 9" in row["notes"][0] and len(row["notes"]) == 1  # the details are no longer repeated as note text
    assert row["details"] == {"written": True, "id": 9}


def test_a_refusal_without_details_has_an_empty_details_object_and_no_note(tmp_path):
    client = session_client(fixture("ensure_location", "refused_not_found"))
    _, report = do_run(client, tmp_path, one_location_workbook(tmp_path))
    row = report["rows"][0]
    assert row["code"] == "NOT_FOUND" and row["notes"] == [] and row["details"] == {}


def test_rows_stopped_by_the_runner_itself_carry_empty_details(first):
    assert first[2][("Users", 12)]["details"] == {}  # NOT_FOUND on the missing Operations entity: no tool was called


def test_rows_stopped_by_a_rule_carry_the_rules_details(first):
    assert first[2][("Users", 10)]["details"] == {"fields": ["Profile"]}
    assert first[2][("Locations", 4)]["details"] == {"fields": ["Visible to child entities"]}


def test_technician_refusals_carry_written_false_as_a_machine_checkable_field(first):
    for row in (3, 20, 22):
        assert first[2][("Users", row)]["details"]["written"] is False


def test_a_malformed_ok_result_is_unknown_not_created(tmp_path):
    code, report = do_run(session_client(ok({"id": 3})), tmp_path, one_location_workbook(tmp_path))
    assert code == 4 and report["rows"][0]["status"] == "unknown"


def test_exit_3_for_an_unreadable_workbook(glpi, tmp_path):
    bad = tmp_path / "bad.xlsx"
    bad.write_bytes(b"nope")
    client = glpi.client()
    code, report = do_run(client, tmp_path, bad)
    assert code == 3 and report is None and client.calls == []


def test_exit_3_when_the_session_entity_is_not_the_configured_one(glpi, tmp_path):
    code, report = do_run(glpi.client(), tmp_path, entity="Root > Acme > Europe")
    assert code == 3 and report is None


def test_exit_1_when_session_info_fails(tmp_path):
    client = FakeClient({"session_info": refused("SESSION_FAILED", "cannot log in", "check credentials")})
    code, report = do_run(client, tmp_path)
    assert code == 1 and report is None


def test_exit_1_and_a_run_end_event_when_the_client_blows_up(tmp_path):
    def boom(_args):
        raise RuntimeError("transport died")

    code, _ = do_run(FakeClient({"session_info": boom}), tmp_path)
    assert code == 1
    t = read_transcript(next((tmp_path / "transcripts").glob("*.jsonl")))
    assert t.events[-1]["event"] == "run_end" and t.events[-1]["exit_code"] == 1


def test_writes_is_null_not_zero_when_session_info_cannot_be_read_at_the_end(tmp_path):
    client = FakeClient(
        {
            "session_info": [fixture("session_info"), refused("UPSTREAM_UNAVAILABLE", "down", "retry")],
            "list_entity_tree": fixture("list_entity_tree"),
            "ensure_location": fixture("ensure_location", "ok"),
        }
    )
    _, report = do_run(client, tmp_path, one_location_workbook(tmp_path))
    assert report["writes"] is None


# --- audit follow-ups: branches the seed workbook never reaches -------------------------------------


def make_workbook(tmp_path, **sheets):
    """workbook.xlsx with every data row removed, then the given rows appended per sheet."""
    wb = openpyxl.load_workbook(WORKBOOK)
    for name in wb.sheetnames:
        wb[name].delete_rows(2, wb[name].max_row)
    for name, rows in sheets.items():
        for r in rows:
            wb[name].append(r)
    path = tmp_path / "w.xlsx"
    wb.save(path)
    return path


ENG = "Root > Acme > India > Engineering"


def test_a_child_listed_before_its_parent_is_created_after_it(glpi, tmp_path):
    path = make_workbook(
        tmp_path,
        Locations=[[ENG, "Server Room", "Floor 5 Lab", "No"], [ENG, "Floor 5 Lab", None, "No"]],
    )
    client = glpi.client()
    _, report = do_run(client, tmp_path, path)
    assert [a["name"] for a in client.calls_to("ensure_location")] == ["Floor 5 Lab", "Server Room"]
    assert [r["status"] for r in report["rows"]] == ["created", "created"]  # still reported in workbook order
    assert [r["row"] for r in report["rows"]] == [2, 3]


def test_a_child_of_a_skipped_parent_row_is_not_found_and_names_the_parent_row(glpi, tmp_path):
    path = make_workbook(
        tmp_path,
        Locations=[[ENG, "Floor 5 Lab", None, None], [ENG, "Server Room", "Floor 5 Lab", "No"]],  # parent lacks Visible*
    )
    client = glpi.client()
    _, report = do_run(client, tmp_path, path)
    child = report["rows"][1]
    assert (child["status"], child["code"]) == ("skipped_with_reason", "NOT_FOUND")
    assert "Locations row 2" in child["reason"] and "Locations row 2" in child["resolve_hint"]
    assert client.calls_to("ensure_location") == []


def test_two_workbook_rows_that_could_be_the_parent_are_not_guessed_between(glpi, tmp_path):
    path = make_workbook(
        tmp_path,
        Locations=[
            [ENG, "Lab", "Mumbai Office", "No"],
            [ENG, "Lab", "Chennai Lab", "No"],
            [ENG, "Bench", "Lab", "No"],
        ],
    )
    client = glpi.client()
    do_run(client, tmp_path, path)
    # The dependency check does not pick one of the two "Lab" rows; the tool is asked and decides.
    assert "Bench" in [a["name"] for a in client.calls_to("ensure_location")]


def test_a_visible_value_that_is_not_yes_or_no_is_invalid_and_never_sent(glpi, tmp_path):
    path = make_workbook(tmp_path, Groups=[["Root > Acme", "Ops Two", "Maybe"]])
    client = glpi.client()
    _, report = do_run(client, tmp_path, path)
    assert report["rows"][0]["code"] == "INVALID_VALUE" and "Yes or No" in report["rows"][0]["resolve_hint"]
    assert client.calls_to("ensure_group") == []


def test_an_entity_outside_the_session_subtree_is_refused_before_any_tool_call(glpi, tmp_path):
    path = make_workbook(tmp_path, Groups=[["Root > Other", "Ops Two", "Yes"]])
    client = glpi.client()
    _, report = do_run(client, tmp_path, path)
    assert report["rows"][0]["code"] == "OUT_OF_SCOPE"
    assert client.calls_to("ensure_group") == []


def test_a_profile_that_can_create_entities_still_has_no_tool_to_do_it(fake_glpi_class, tmp_path):
    _, report = do_run(fake_glpi_class(can_create_entity=True).client(), tmp_path)
    r = rows_by(report)[("Entities", 2)]
    assert (r["status"], r["code"]) == ("skipped_with_reason", "TOOL_NOT_AVAILABLE")


def tree_envelope(*paths):
    env = fixture("list_entity_tree")
    env["result"]["entities"] = [{"id": i, "name": p.split(" > ")[-1], "path": p} for i, p in enumerate(paths, start=1)]
    return env


def test_a_path_missing_from_the_tree_is_looked_up_again_once_before_it_is_refused(glpi, tmp_path):
    path = make_workbook(tmp_path, Groups=[[ENG, "Ops Two", "Yes"]])
    client = glpi.client()
    client.handlers["list_entity_tree"] = [tree_envelope("Root > Acme"), tree_envelope("Root > Acme", ENG)]
    _, report = do_run(client, tmp_path, path)
    assert len(client.calls_to("list_entity_tree")) == 2
    assert report["rows"][0]["status"] == "created"


def test_a_path_that_is_still_missing_after_the_refresh_is_not_found(glpi, tmp_path):
    path = make_workbook(tmp_path, Groups=[[ENG, "Ops Two", "Yes"]])
    client = glpi.client()
    client.handlers["list_entity_tree"] = [tree_envelope("Root > Acme")]
    _, report = do_run(client, tmp_path, path)
    assert len(client.calls_to("list_entity_tree")) == 2
    assert report["rows"][0]["code"] == "NOT_FOUND"


def test_a_failed_tree_refresh_is_not_reported_as_does_not_exist(glpi, tmp_path):
    path = make_workbook(tmp_path, Groups=[[ENG, "Ops Two", "Yes"]])
    client = glpi.client()
    client.handlers["list_entity_tree"] = [tree_envelope("Root > Acme"), refused("UPSTREAM_UNAVAILABLE", "502s", "retry")]
    _, report = do_run(client, tmp_path, path)
    row = report["rows"][0]
    assert row["code"] == "UPSTREAM_UNAVAILABLE" and "not a decision" in row["notes"][0]
    assert client.calls_to("ensure_group") == []


def test_unknown_then_refused_on_the_retry_is_a_skip(tmp_path):
    client = session_client([fixture("ensure_location", "unknown"), fixture("ensure_location", "refused_not_found")])
    code, report = do_run(client, tmp_path, one_location_workbook(tmp_path))
    assert code == 0 and report["rows"][0]["code"] == "NOT_FOUND"


def test_the_id_seen_on_the_first_unknown_is_kept_when_the_retry_has_none(tmp_path):
    client = session_client([unknown("504 injected_timeout", 55), unknown("504 again", None)])
    code, report = do_run(client, tmp_path, one_location_workbook(tmp_path))
    assert code == 4 and report["rows"][0]["glpi_id"] == 55


def test_a_transient_refusal_says_it_is_not_a_decision_about_the_row(tmp_path):
    client = session_client(refused("UPSTREAM_UNAVAILABLE", "502s", "retry"))
    _, report = do_run(client, tmp_path, one_location_workbook(tmp_path))
    assert report["rows"][0]["notes"] == ["Transient failure, not a decision about this row; run again."]


@pytest.mark.parametrize("code", ["UPSTREAM_UNAVAILABLE", "SESSION_FAILED", "INTERNAL"])
def test_a_row_skipped_on_a_transient_code_makes_the_run_exit_4_and_is_counted(code, tmp_path):
    client = session_client(refused(code, "transient", "retry"))
    exit_code, report = do_run(client, tmp_path, one_location_workbook(tmp_path))
    assert exit_code == 4
    assert report["exit_code"] == 4 and report["complete"] is True
    assert report["counts"]["transient"] == 1 and report["counts"]["unknown"] == 0
    assert report["rows"][0]["status"] == "skipped_with_reason"  # still a skip in the row, per section 7
    md = next((tmp_path / "reports").glob("*.md")).read_text(encoding="utf-8")
    assert "1 transient. Run again:" in md


@pytest.mark.parametrize("code", ["GLPI_RIGHT_MISSING", "CONFLICT", "NOT_FOUND", "INVALID_VALUE", "OUT_OF_SCOPE"])
def test_a_final_skip_still_exits_0(code, tmp_path):
    client = session_client(refused(code, "final", "fix it"))
    exit_code, report = do_run(client, tmp_path, one_location_workbook(tmp_path))
    assert exit_code == 0 and report["counts"]["transient"] == 0


def test_a_failed_tree_refresh_makes_the_run_exit_4(glpi, tmp_path):
    path = make_workbook(tmp_path, Groups=[[ENG, "Ops Two", "Yes"]])
    client = glpi.client()
    client.handlers["list_entity_tree"] = [tree_envelope("Root > Acme"), refused("UPSTREAM_UNAVAILABLE", "502s", "retry")]
    exit_code, report = do_run(client, tmp_path, path)
    assert exit_code == 4 and report["counts"]["transient"] == 1


def test_a_clean_run_has_zero_transient_and_exits_0(first):
    assert first[0] == 0 and first[1]["counts"]["transient"] == 0


def test_the_closing_session_info_is_retried_so_writes_is_still_measured(tmp_path):
    def with_writes(n):
        env = fixture("session_info")
        env["result"]["writes"] = n
        return env

    client = FakeClient(
        {
            "session_info": [with_writes(4), refused("UPSTREAM_UNAVAILABLE", "down", "retry"), with_writes(5)],
            "list_entity_tree": fixture("list_entity_tree"),
            "ensure_location": fixture("ensure_location", "ok"),
        }
    )
    _, report = do_run(client, tmp_path, one_location_workbook(tmp_path))
    assert report["writes"] == 1


def test_a_call_that_raises_mid_run_still_leaves_a_partial_report_with_the_row_in_flight_unknown(glpi, tmp_path):
    client = glpi.client()
    inner = client.handlers["ensure_location"]
    calls = []

    def flaky(args):
        calls.append(args["name"])
        if len(calls) == 2:
            raise RuntimeError("transport died")
        return inner(args)

    client.handlers["ensure_location"] = flaky
    code, report = do_run(client, tmp_path)
    assert code == 1
    assert report["complete"] is False and report["exit_code"] == 1
    by = rows_by(report)
    in_flight = next(r for r in report["rows"] if r["status"] == "unknown")
    assert "in flight" in in_flight["reason"] and "a write may have happened" in in_flight["reason"]
    assert all(s in ("Entities", "Locations") for s, _ in by)  # later sheets were never tried
    assert ("Users", 2) not in by
    md = next((tmp_path / "reports").glob("*.md")).read_text(encoding="utf-8")
    assert "INCOMPLETE" in md


def test_a_complete_run_says_so(first):
    assert first[1]["complete"] is True


# --- contract 4.3: a write whose readback is listed but wrong ---------------------------------------


def test_a_readback_mismatch_is_a_final_skip_that_names_the_record_and_is_not_retried(fake_glpi_class, tmp_path):
    glpi = fake_glpi_class(readback_mismatch=frozenset({"Kolkata Office"}))
    path = make_workbook(tmp_path, Locations=[["Root > Acme > India", "Kolkata Office", None, "Yes"]])
    client = glpi.client()
    code, report = do_run(client, tmp_path, path)
    row = report["rows"][0]
    assert code == 0  # a refusal is a skip, not an unknown
    assert (row["status"], row["code"]) == ("skipped_with_reason", "CONFLICT")
    record_id = glpi.records[("ensure_location", "Root > Acme > India", None, "Kolkata Office")]["id"]
    assert f"id {record_id}" in row["notes"][0] and "must not be created again" in row["notes"][0]
    assert "fields_match=False" in row["notes"][0]
    assert row["details"]["written"] is True and row["details"]["id"] == record_id
    assert len(client.calls_to("ensure_location")) == 1  # never retried as a create
    assert report["writes"] == 1  # the write did happen, and the report says so


def test_the_next_run_matches_the_record_a_mismatch_left_behind_instead_of_creating_it_again(fake_glpi_class, tmp_path):
    glpi = fake_glpi_class(readback_mismatch=frozenset({"Kolkata Office"}))
    path = make_workbook(tmp_path, Locations=[["Root > Acme > India", "Kolkata Office", None, "Yes"]])
    do_run(glpi.client(), tmp_path, path)
    time.sleep(1.1)
    _, second = do_run(glpi.client(), tmp_path, path)
    assert second["rows"][0]["status"] == "matched_existing"
    assert second["writes"] == 0
    assert sum(1 for k in glpi.records if k[0] == "ensure_location" and k[3] == "Kolkata Office") == 1


def test_a_rejected_write_with_written_false_is_a_skip_whose_details_are_kept(tmp_path):
    env = refused("CONFLICT", "GLPI rejected the write", "see GLPI", {"written": False})
    _, report = do_run(session_client(env), tmp_path, one_location_workbook(tmp_path))
    row = report["rows"][0]
    assert (row["status"], row["code"]) == ("skipped_with_reason", "CONFLICT")
    assert row["notes"] == []  # no "record exists" claim
    assert row["details"] == {"written": False}


def test_a_permission_rejection_is_right_missing_and_not_transient(tmp_path):
    env = refused("GLPI_RIGHT_MISSING", "GLPI answered ERROR_RIGHT_MISSING", "use an account with the right")
    _, report = do_run(session_client(env), tmp_path, one_location_workbook(tmp_path))
    row = report["rows"][0]
    assert row["code"] == "GLPI_RIGHT_MISSING" and row["notes"] == []
