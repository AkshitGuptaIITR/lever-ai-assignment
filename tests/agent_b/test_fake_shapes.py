"""The stateful fake answers in the same shapes as the shared fixtures (mcp_server/testing/fixtures), so Agent B
is tested against what the MCP team recorded, not against shapes of its own invention."""

from __future__ import annotations

import pytest

from agents.agent_b.planner import build_plan
from mcp_server.testing.fake_client import fixture

PATH = "Root > Acme > India > Engineering"


@pytest.fixture
def glpi(glpi_cls, computers, maps_fail_closed):
    return glpi_cls(computers, maps=maps_fail_closed)


def keys(env):
    return {"status": env["status"], "result": set(env["result"])}


@pytest.mark.parametrize("tool", ["session_info", "list_entity_tree", "list_computers", "resolve_computer_values"])
def test_read_tools_have_the_fixtures_result_keys(glpi, tool):
    mine = glpi.call(tool, {})
    assert keys(mine)["result"] == keys(fixture(tool))["result"] or tool == "list_entity_tree"
    if tool == "list_entity_tree":  # the fixture also carries empty_verified and total; Agent B reads only `entities`
        assert {"entities"} <= set(mine["result"]) <= set(fixture(tool)["result"])
        assert set(mine["result"]["entities"][0]) == set(fixture(tool)["result"]["entities"][0])


def test_computer_rows_have_the_fixtures_keys(glpi):
    assert set(glpi.call("list_computers", {})["result"]["computers"][0]) == set(fixture("list_computers")["result"]["computers"][0])


def test_ticket_envelopes_have_the_fixtures_keys(glpi, csv_file, computers, maps_fail_closed):
    plan = build_plan(4, PATH, csv_file.rows, computers, maps_fail_closed)
    t = next(o for o in plan.ops if o["kind"] == "ticket")
    args = {"kind": t["ticket_kind"], "title": t["title"], "items": t["items"]}
    created = glpi.call("ensure_discrepancy_ticket", args)
    assert set(created["result"]) == set(fixture("ensure_discrepancy_ticket")["result"])
    assert set(glpi.call("ensure_discrepancy_ticket", args)["result"]) == set(fixture("ensure_discrepancy_ticket", "ok_matched")["result"])
    listed = glpi.call("list_discrepancy_tickets", {})["result"]
    assert set(listed) == set(fixture("list_discrepancy_tickets")["result"])
    assert set(listed["tickets"][0]) == set(fixture("list_discrepancy_tickets")["result"]["tickets"][0])


def test_update_computer_envelope_has_the_fixtures_result_keys(glpi):
    env = glpi.call("update_computer", {"computer_id": 1, "expected": {"states_id": 2}, "target": {"states_id": 1}})
    assert set(env["result"]) == set(fixture("update_computer")["result"]) and env["result"]["outcome"] == "applied"
    again = glpi.call("update_computer", {"computer_id": 1, "expected": {"states_id": 2}, "target": {"states_id": 1}})
    assert set(again["result"]) == set(fixture("update_computer", "ok_already_applied")["result"])


def test_location_targets_are_refused_like_the_fixture(glpi):
    env = glpi.call("update_computer", {"computer_id": 1, "target": {"locations_id": 10}})
    fx = fixture("update_computer", "refused_out_of_scope")
    assert (env["status"], env["code"]) == (fx["status"], fx["code"])


def test_adapters_read_the_fixtures_themselves():
    from agents.agent_b import adapters

    (c,) = adapters.computers_from(fixture("list_computers"))
    assert (c.id, c.serial, c.states_id) == (23, "5CG2461X08", 1)
    maps = adapters.maps_from(fixture("resolve_computer_values"))
    assert maps.states["In use"] == 2 and all(v.scope == "unproven" for v in maps.locations.values())
    assert adapters.session_entity(fixture("session_info", "ok_inventory"))[0].startswith("Root")
    (t,) = adapters.tickets_from(fixture("list_discrepancy_tickets"))
    assert t["keys"] == ["RECONKEY-0123456789abcdef"]
    assert t["item_markers"] == ["RECONITEMS-00112233445566aa", "RECONITEMS-fedcba9876543210"]  # content marker + followup marker
    assert adapters.entity_id_from_tree(fixture("list_entity_tree"), "Root > Acme > India > Engineering") == 4
    assert adapters.computers_from(fixture("list_computers", "empty")) == []
