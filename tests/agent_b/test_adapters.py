"""adapters.py against the result shapes pinned in docs/contract.md section 5.5 (v3.1)."""

from __future__ import annotations

import pytest

from agents.agent_b import adapters


def ok(result):
    return {"status": "ok", "result": result}


def test_session_entity_has_no_id_and_the_id_comes_from_the_tree():
    info = ok({"entity_path": "Root > Acme > India > Engineering", "role": "inventory", "profile": "p", "can_create": {}, "writes": 3})
    assert adapters.session_entity(info) == ("Root > Acme > India > Engineering", 3)
    tree = ok({"entities": [{"id": 2, "name": "India", "path": "Root > Acme > India"},
                            {"id": 4, "name": "Engineering", "path": "Root > Acme > India > Engineering"}]})
    assert adapters.entity_id_from_tree(tree, "Root > Acme > India > Engineering") == 4
    with pytest.raises(adapters.ToolProblem, match="not in the tree"):
        adapters.entity_id_from_tree(tree, "Root > Acme > Europe")


def test_a_refusal_becomes_a_toolproblem_naming_code_and_reason():
    with pytest.raises(adapters.ToolProblem) as exc:
        adapters.session_entity({"status": "refused", "code": "SESSION_FAILED", "reason": "initSession failed"})
    assert "SESSION_FAILED" in str(exc.value) and "initSession failed" in str(exc.value)


def test_computers_raw_ids_and_unverified_empty():
    rows = [{"id": 1, "name": "A", "serial": "S", "entity_path": "x", "states_id": 2, "locations_id": 9, "users_id": 0}]
    (c,) = adapters.computers_from(ok({"computers": rows, "total": 1, "empty_verified": False}))
    assert (c.id, c.states_id, c.locations_id, c.users_id) == (1, 2, 9, 0)
    assert adapters.computers_from(ok({"computers": [], "total": 0, "empty_verified": True})) == []
    with pytest.raises(adapters.ToolProblem, match="did not verify"):
        adapters.computers_from(ok({"computers": [], "total": 0, "empty_verified": False}))


def test_maps_with_empty_locations_in_scope_leave_every_location_unproven():
    m = adapters.maps_from(ok({"states": {"In use": 2}, "locations": {"Floor 3 Lab": 9, "Berlin Office": 12},
                               "locations_in_scope": [], "users": {"a.b": 5}, "notes": []}))
    assert m.states == {"In use": 2} and m.users == {"a.b": 5}
    assert {n: v.scope for n, v in m.locations.items()} == {"Floor 3 Lab": "unproven", "Berlin Office": "unproven"}


def test_maps_mark_listed_locations_in_scope_by_id_or_name():
    m = adapters.maps_from(ok({"states": {}, "locations": {"A": 9, "B": 10, "C": 11}, "locations_in_scope": [9, "B"], "users": {}}))
    assert {n: v.scope for n, v in m.locations.items()} == {"A": "in", "B": "in", "C": "unproven"}


def test_tickets_use_marker_and_items_markers_and_scan_followups():
    k, a, b = "RECONKEY-" + "a" * 16, "RECONITEMS-" + "1" * 16, "RECONITEMS-" + "2" * 16
    env = ok({"tickets": [{"id": 7, "title": "t", "marker": k, "kind": "unknown_serial", "items_markers": [a],
                           "followups": [{"id": 1, "content": f"items {b}"}, "plain text"]}], "total": 1, "empty_verified": False})
    (t,) = adapters.tickets_from(env)
    assert t == {"id": 7, "kind": "unknown_serial", "keys": [k], "item_markers": [a, b]}


def test_a_ticket_title_is_never_used_as_a_marker():
    k = "RECONKEY-" + "a" * 16
    (t,) = adapters.tickets_from(ok({"tickets": [{"id": 1, "title": k, "marker": None, "kind": "k", "items_markers": [], "followups": []}]}))
    assert t["keys"] == []
