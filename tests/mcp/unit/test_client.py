"""Step 3.2d: FakeClient, the fixtures, and the synchronous ToolClient (client.py)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from mcp.client.client import Client

from mcp_server.app import AppContext, build_server
from mcp_server.client import ConnectError, McpToolClient, connect
from mcp_server.config import Config
from mcp_server.envelope import ok, refused, unknown
from mcp_server.logsetup import JsonlLog
from mcp_server.roles import ROLE_TOOLS, TOOL_KINDS, WRITE_TOOLS
from mcp_server.testing.fake_client import FIXTURE_DIR, FakeClient, check_envelope, fixture
from mcp_server.tools.registry import ToolSpec, _object_schema


class SimulatedKill(BaseException):
    pass


# --- FakeClient and fixtures ---------------------------------------------------------------


def test_fake_client_logs_calls_and_answers_fixed_function_and_sequence_handlers():
    seq = [ok({"n": 1}), ok({"n": 2})]
    fake = FakeClient({"session_info": ok({"x": 1}), "list_users": lambda a: ok({"echo": a}), "list_groups": seq})
    assert fake.call("session_info", {}) == ok({"x": 1})
    assert fake.call("list_users", {"entity_path": "Root"})["result"] == {"echo": {"entity_path": "Root"}}
    assert [fake.call("list_groups")["result"]["n"] for _ in range(3)] == [1, 2, 2]  # the last one repeats
    assert fake.calls[0] == ("session_info", {}) and len(fake.calls_to("list_groups")) == 3
    assert sorted(fake.list_tools()) == ["list_groups", "list_users", "session_info"]
    fake.close()
    assert fake.closed


def test_fake_client_answers_TOOL_NOT_AVAILABLE_for_a_tool_without_a_handler():
    env = FakeClient({}).call("ensure_user", {"login": "x"})
    assert env["status"] == "refused" and env["code"] == "TOOL_NOT_AVAILABLE"


def test_fake_client_does_not_let_a_caller_mutate_its_fixed_answers():
    fake = FakeClient({"session_info": ok({"x": [1]})})
    fake.call("session_info")["result"]["x"].append(2)
    assert fake.call("session_info")["result"] == {"x": [1]}


def test_fake_client_rejects_a_handler_that_is_not_an_envelope():
    with pytest.raises(ValueError):
        FakeClient({"session_info": {"result": 1}}).call("session_info")
    with pytest.raises(ValueError):
        FakeClient({"x": {"status": "refused", "code": "CONFLICT"}}).call("x")


def test_fake_client_lets_a_simulated_kill_pass_through():
    def die(args):
        raise SimulatedKill()

    with pytest.raises(SimulatedKill):
        FakeClient({"update_computer": die}).call("update_computer", {})


def test_envelope_builders_have_the_section_3_shapes():
    assert ok({"a": 1}, readback={"id": 1})["readback"] == {"id": 1}
    r = refused("CONFLICT", "why", "how", {"field": "x"})
    assert set(r) == {"status", "code", "reason", "resolve_hint", "details"}
    u = unknown("lost", 7)
    assert u == {"status": "unknown", "reason": "lost", "glpi_id": 7, "safe_to_retry": True}
    with pytest.raises(ValueError):
        refused("NOT_A_CODE", "x")


def test_there_is_one_fixture_file_per_tool_and_every_variant_is_a_valid_envelope():
    assert {p.stem for p in FIXTURE_DIR.glob("*.json")} == set(TOOL_KINDS)
    for tool in TOOL_KINDS:
        variants = json.loads((FIXTURE_DIR / f"{tool}.json").read_text(encoding="utf-8"))
        assert "ok" in variants or "ok_inventory" in variants
        for name in variants:
            check_envelope(fixture(tool, name), f"{tool}/{name}")


def test_every_write_tool_fixture_covers_ok_a_refusal_and_unknown():
    for tool in WRITE_TOOLS:
        variants = json.loads((FIXTURE_DIR / f"{tool}.json").read_text(encoding="utf-8"))
        statuses = {v["status"] for v in variants.values()}
        assert statuses == {"ok", "refused", "unknown"}, tool
        assert any(v.get("readback") for v in variants.values() if v["status"] == "ok"), f"{tool} has no readback example"


def test_every_list_fixture_reports_total_and_empty_verified_and_session_info_has_six_can_create_keys():
    for tool, kind in TOOL_KINDS.items():
        if tool.startswith("list_") and tool != "list_entity_tree":
            for name in ("ok", "empty"):
                result = fixture(tool, name)["result"]
                assert {"total", "empty_verified"} <= result.keys(), (tool, name)
            assert fixture(tool, "empty")["result"]["empty_verified"] is True
    for name in ("ok", "ok_inventory"):
        keys = fixture("session_info", name)["result"]["can_create"]
        assert set(keys) == {"entity", "location", "group", "user", "supplier", "category"}


# --- McpToolClient (in memory, no GLPI) ----------------------------------------------------


def make_app(tmp_path: Path, role: str = "onboarding", budget: float = 5) -> AppContext:
    cfg = Config(role=role, entity_path="Root > Acme", tool_budget_s=budget)
    return AppContext(config=cfg, log=JsonlLog(tmp_path / "c.jsonl", secrets=[]), version={"commit": "x", "dirty": False})


def client_for(app: AppContext, timeout_s: float = 5) -> McpToolClient:
    return McpToolClient(lambda: Client(build_server(app)), timeout_s=timeout_s)


def test_client_lists_exactly_the_role_map_and_returns_envelopes(tmp_path):
    for role in ("onboarding", "inventory"):
        with client_for(make_app(tmp_path, role)) as c:
            assert sorted(c.list_tools()) == sorted(ROLE_TOOLS[role])
            env = c.call("session_info", {})
            assert env["status"] == "refused" and env["code"] == "INTERNAL"  # a skeleton stub, but an envelope


def test_client_returns_TOOL_NOT_AVAILABLE_not_an_exception_for_a_tool_outside_the_role(tmp_path):
    with client_for(make_app(tmp_path, "inventory")) as c:
        env = c.call("ensure_user", {"login": "x"})
    assert env["code"] == "TOOL_NOT_AVAILABLE"


def test_client_timeout_on_a_write_tool_is_unknown_and_on_a_read_tool_is_UPSTREAM_UNAVAILABLE(tmp_path):
    app = make_app(tmp_path, budget=30)

    async def slow(ctx, args):
        await asyncio.sleep(3)
        return ok()

    app.tools["ensure_user"] = ToolSpec("ensure_user", "write", "w", _object_schema(), slow)
    app.tools["list_users"] = ToolSpec("list_users", "read", "r", _object_schema(), slow)
    with client_for(app, timeout_s=0.3) as c:
        write = c.call("ensure_user", {})
        read = c.call("list_users", {})
    assert write["status"] == "unknown" and write["safe_to_retry"] is True and "no answer within" in write["reason"]
    assert read["status"] == "refused" and read["code"] == "UPSTREAM_UNAVAILABLE"


def test_client_after_close_answers_with_envelopes_and_close_is_idempotent(tmp_path):
    c = client_for(make_app(tmp_path))
    c.close()
    c.close()
    assert c.call("ensure_user", {})["status"] == "unknown"
    assert c.call("list_users", {})["code"] == "UPSTREAM_UNAVAILABLE"


def test_client_passes_arguments_through_the_wrapper(tmp_path):
    app = make_app(tmp_path)

    async def echo(ctx, args):
        return ok({"echo": args})

    app.tools["list_groups"] = ToolSpec("list_groups", "read", "r", _object_schema({"entity_path": {"type": "string"}}), echo)
    with client_for(app) as c:
        assert c.call("list_groups", {"entity_path": "Root > Acme"})["result"]["echo"] == {"entity_path": "Root > Acme"}
        assert c.call("list_groups", {"entity_path": ""})["result"]["echo"] == {}  # a blank is dropped
        assert c.call("list_groups", {"bogus": 1})["code"] == "INVALID_VALUE"


def test_connect_refuses_an_unknown_role_before_starting_anything(tmp_path):
    with pytest.raises(ConnectError):
        connect("admin", "Root", log_file=tmp_path / "x.jsonl")
