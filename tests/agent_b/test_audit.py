"""audit.build_audit: a ticket's items marker must be present exactly once (audit review, finding 2)."""

from __future__ import annotations

from agents.agent_b.audit import build_audit, render_markdown

KEY, ITEMS = "RECONKEY-" + "a" * 16, "RECONITEMS-" + "1" * 16
OP = {"op_id": "ticket-duplicate_serial", "kind": "ticket", "marker": KEY, "items_marker": ITEMS}


def audit(tickets):
    return build_audit(run_id="b-x-1", entity_path="Root > Acme", phase="done", ops=[OP], op_status={OP["op_id"]: "applied"},
                       computers=[], tickets=tickets, writes=1)


def ticket(counts, id=7):
    return {"id": id, "kind": "duplicate_serial", "keys": [KEY], "item_markers": sorted(counts), "item_marker_counts": counts}


def test_the_marker_once_in_the_ticket_matches():
    (row,) = audit([ticket({ITEMS: 1})])["ops"]
    assert row["match"] is True and row["items_marker_count"] == 1 and row["items_marker_present"] is True


def test_two_identical_followups_are_a_mismatch_not_a_match():
    a = audit([ticket({ITEMS: 2})])
    (row,) = a["ops"]
    assert row["match"] is False and row["items_marker_count"] == 2 and row["items_marker_present"] is True
    assert a["all_match"] is False
    assert "present 2 time(s) (must be exactly 1)" in render_markdown(a)


def test_a_missing_marker_or_a_second_ticket_with_the_key_is_a_mismatch():
    assert audit([ticket({})])["ops"][0]["match"] is False
    assert audit([ticket({ITEMS: 1}, id=1), ticket({ITEMS: 1}, id=2)])["ops"][0]["match"] is False
    assert audit([])["ops"][0]["match"] is False


def test_a_ticket_row_without_counts_still_reads_as_present_once():
    old = {"id": 7, "kind": "k", "keys": [KEY], "item_markers": [ITEMS]}
    assert audit([old])["ops"][0]["match"] is True
