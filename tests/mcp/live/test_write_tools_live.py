"""Step 3.3 live: one test per write tool through the real stack (proxy on, faults on).

Each test runs the tool in one in-process server (connect_inprocess) against GLPI behind the proxy,
creates a scratch record (names `zz-p3-<8hex>`, serials `ZZTEST-<8hex>`), checks the result, the readback and
the second run, and removes every scratch record in teardown. Seed records are never written.

Preconditions that can be missing, and what happens then:
  * the stack is down                -> the first connect fails; that is a failure, not a skip (a gate must not pass blind).
  * every discrepancy kind already has a ticket in Engineering -> ensure_discrepancy_ticket cannot get a clean kind;
    that single test skips with a reason (the only skip path here).
"""

from __future__ import annotations

import asyncio
import secrets

import pytest

from mcp_server.backend.legacy_rest import LegacyRestBackend
from mcp_server.config import Config, load_credentials
from mcp_server.live_checks.common import Ctx
from mcp_server.logsetup import JsonlLog
from mcp_server.testing.inprocess import connect_inprocess
from mcp_server.tools.tickets import KINDS
from tests.mcp.recording import RecordingClient

pytestmark = pytest.mark.live

ENGINEERING = "Root > Acme > India > Engineering"
ONBOARDING_SESSION = "Root > Acme"


def name() -> str:
    return f"zz-p3-{secrets.token_hex(4)}"


@pytest.fixture(scope="module")
def onboarding(tmp_path_factory):
    client = connect_inprocess("onboarding", ONBOARDING_SESSION, log_file=tmp_path_factory.mktemp("lo") / "onboarding.jsonl")
    yield RecordingClient(client)
    client.close()


@pytest.fixture(scope="module")
def inventory(tmp_path_factory):
    client = connect_inprocess("inventory", ENGINEERING, log_file=tmp_path_factory.mktemp("li") / "inventory.jsonl")
    yield RecordingClient(client)
    client.close()


@pytest.fixture
def scratch(tmp_path):
    """Collects (role, itemtype, id); purges them all afterwards, newest first, even if the test failed."""
    items: list[tuple[str, str, int]] = []
    yield items

    async def purge() -> None:
        ctx = Ctx(log_dir=tmp_path)
        ctx.cleanup_items.extend(items)
        try:
            await ctx.cleanup()
        finally:
            await ctx.close()

    asyncio.run(purge())


def writes(client) -> int:
    return client.call("session_info", {})["result"]["writes"]


def created_then_matched(client, tool, args, itemtype, scratch, *, role="onboarding"):
    """The common shape: created with a readback, then matched_existing with no further write."""
    first = client.call(tool, args)
    assert first["status"] == "ok", first
    scratch.append((role, itemtype, first["result"]["id"]))
    assert first["result"]["outcome"] == "created"
    assert first["readback"]["listed"] is True and first["readback"]["fields_match"] is True, first["readback"]
    before = writes(client)
    second = client.call(tool, args)
    assert second["status"] == "ok" and second["result"]["outcome"] == "matched_existing", second
    assert second["result"]["id"] == first["result"]["id"]
    assert writes(client) == before  # a second run changes nothing
    return first


def test_ensure_location_live(onboarding, scratch):
    args = {"entity_path": ENGINEERING, "name": name(), "recursive": False}
    created_then_matched(onboarding, "ensure_location", args, "Location", scratch)
    listed = onboarding.call("list_locations", {"entity_path": ENGINEERING})["result"]["locations"]
    assert args["name"] in [r["name"] for r in listed]  # the matching read tool sees it as the UI does


def test_ensure_group_live(onboarding, scratch):
    args = {"entity_path": ENGINEERING, "name": name(), "recursive": False}
    created_then_matched(onboarding, "ensure_group", args, "Group", scratch)
    assert args["name"] in [r["name"] for r in onboarding.call("list_groups", {"entity_path": ENGINEERING})["result"]["groups"]]


def test_ensure_supplier_live(onboarding, scratch):
    args = {"entity_path": ENGINEERING, "name": name(), "type": "Hardware", "phone": "+91 00 0000 0000"}
    created_then_matched(onboarding, "ensure_supplier", args, "Supplier", scratch)
    rows = onboarding.call("list_suppliers", {"entity_path": ENGINEERING})["result"]["suppliers"]
    row = next(r for r in rows if r["name"] == args["name"])
    assert row["type"] == "Hardware" and row["phone"] == "+91 00 0000 0000" and row["recursive"] is False


def test_ensure_category_live(onboarding, scratch):
    args = {"entity_path": ENGINEERING, "name": name()}
    created_then_matched(onboarding, "ensure_category", args, "ITILCategory", scratch)
    assert args["name"] in [r["completename"] for r in onboarding.call("list_categories", {"entity_path": ENGINEERING})["result"]["categories"]]


def test_ensure_user_live_self_service_and_technician_refusal(onboarding, scratch):
    login = name()
    args = {"entity_path": ENGINEERING, "login": login, "first_name": "Zz", "last_name": "Scratch", "profile": "Self-Service", "recursive": False}
    created_then_matched(onboarding, "ensure_user", args, "User", scratch)
    row = next(u for u in onboarding.call("list_users", {"entity_path": ENGINEERING})["result"]["users"] if u["login"] == login)
    assert [(a["profile"], a["recursive"]) for a in row["authorizations"]] == [("Self-Service", False)]
    # T6: Technician is refused BEFORE any write, so nothing is created and the write count does not move.
    before = writes(onboarding)
    tech = onboarding.call("ensure_user", {**args, "login": name(), "profile": "Technician"})
    assert tech["status"] == "refused" and tech["code"] == "GLPI_RIGHT_MISSING", tech
    assert writes(onboarding) == before


def test_update_computer_live(inventory, scratch):
    from mcp_server.live_checks.common import scratch_serial

    values = inventory.call("resolve_computer_values", {})["result"]
    assert values["states"], "the seed's computers should reveal at least one state"
    (state_name, state_id), *_ = sorted(values["states"].items())
    serial = scratch_serial()
    # inventory.bot creates its own scratch computer (live check T2 showed it may); no seed computer is changed.
    ctx_items = scratch

    async def make():
        cfg = Config(role="inventory", entity_path=ENGINEERING)
        creds = load_credentials("inventory")
        backend = LegacyRestBackend(cfg, creds, JsonlLog(__import__("pathlib").Path("logs") / "mcp" / "live-scratch.jsonl", secrets=creds.secrets()))
        await backend.open()
        try:
            from mcp_server.backend.base import Applied

            out = await backend.create("Computer", {"name": name(), "serial": serial, "entities_id": 4}, (4, True))
            assert isinstance(out, Applied), out
            return out.id
        finally:
            await backend.close()

    computer_id = asyncio.run(make())
    ctx_items.append(("inventory", "Computer", computer_id))

    found = inventory.call("find_computers_by_serial", {"serials": [serial]})["result"]["matches"][serial]
    assert [c["id"] for c in found] == [computer_id]
    args = {"computer_id": computer_id, "expected": {"states_id": found[0]["states_id"]}, "target": {"states_id": state_id}}
    first = inventory.call("update_computer", args)
    assert first["status"] == "ok" and first["result"]["outcome"] == "applied" and first["result"]["changed"] == ["states_id"], first
    assert first["readback"]["fields_match"] is True
    before = writes(inventory)
    second = inventory.call("update_computer", args)
    assert second["result"]["outcome"] == "already_applied" and writes(inventory) == before
    # T1: no location can be proven in scope, so a location target is refused and nothing is written.
    refused = inventory.call("update_computer", {"computer_id": computer_id, "target": {"locations_id": 1}})
    assert refused["code"] == "OUT_OF_SCOPE" and writes(inventory) == before


def test_ensure_discrepancy_ticket_live(inventory, scratch):
    existing = inventory.call("list_discrepancy_tickets", {})["result"]["tickets"]
    taken = {t["kind"] for t in existing}
    free = [k for k in KINDS if k not in taken]
    if not free:
        pytest.skip("every discrepancy kind already has a ticket in Engineering; this test needs a kind with none")
    kind = free[0]
    serial = f"ZZTEST-{secrets.token_hex(4)}"
    items = [{"item_key": f"{serial}|{kind}", "line": f"{serial}: scratch discrepancy"}]
    args = {"kind": kind, "title": name(), "items": items}
    first = inventory.call("ensure_discrepancy_ticket", args)
    assert first["status"] == "ok" and first["result"]["outcome"] == "created", first
    scratch.append(("onboarding", "Ticket", first["result"]["ticket_id"]))  # purged by the role that may delete tickets
    assert first["readback"]["listed"] is True and first["readback"]["fields_match"] is True
    before = writes(inventory)
    again = inventory.call("ensure_discrepancy_ticket", args)
    assert again["result"]["outcome"] == "matched_existing" and writes(inventory) == before
    more = items + [{"item_key": f"{serial}|second", "line": f"{serial}: second item"}]
    added = inventory.call("ensure_discrepancy_ticket", {**args, "items": more})
    assert added["result"]["outcome"] == "followup_added" and added["result"]["followup_id"], added
    assert inventory.call("ensure_discrepancy_ticket", {**args, "items": more})["result"]["outcome"] == "matched_existing"
    listed = next(t for t in inventory.call("list_discrepancy_tickets", {})["result"]["tickets"] if t["id"] == first["result"]["ticket_id"])
    assert listed["kind"] == kind and len(listed["followups"]) == 1


def test_whoami_reports_the_real_session_keys(tmp_path):
    """Audit 8: pin the key names the backend reads to what the real getFullSession returns."""
    async def go():
        creds = load_credentials("inventory")
        backend = LegacyRestBackend(Config(role="inventory", entity_path=ENGINEERING), creds, JsonlLog(tmp_path / "w.jsonl", secrets=creds.secrets()))
        await backend.open()
        try:
            await backend.set_session_scope(4)
            return await backend.whoami()
        finally:
            await backend.close()

    info = asyncio.run(go())
    assert info.alive and info.active_entity == 4 and info.recursive is True
    assert isinstance(info.profile_name, str) and isinstance(info.rights.get("user"), int)


def test_list_users_for_inventory_is_null_with_a_note_live(inventory):
    """Shape only, no counts of authorizations: inventory.bot reads a partial Profile_User, so the tool reports null."""
    env = inventory.call("list_users", {})
    assert env["status"] == "ok", env
    users = env["result"]["users"]
    assert users and env["result"]["total"] == len(users)
    assert all(u["authorizations"] is None and u["email"] is None for u in users)
    assert any("does not read authorizations" in n for n in env["result"]["notes"])
