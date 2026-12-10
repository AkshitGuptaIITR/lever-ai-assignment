"""Step 3.2a: registration, the wrapper, /version, config and the masked log."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

import httpx
import pytest
from mcp.client.client import Client

from mcp_server import version as version_mod
from mcp_server.app import AppContext, build_app, build_server, run_tool
from mcp_server.config import Config, ConfigError, load_credentials
from mcp_server.logsetup import JsonlLog
from mcp_server.roles import ROLE_TOOLS, TOOL_KINDS, WRITE_READ_PAIRS, WRITE_TOOLS
from mcp_server.tools.registry import REGISTRY, ToolSpec, _object_schema

ENTITY = "Root > Acme"


def make_app(tmp_path: Path, role: str = "onboarding", **extra: object) -> AppContext:
    cfg = Config(role=role, entity_path=ENTITY, log_file=tmp_path / "log.jsonl", **extra)  # type: ignore[arg-type]
    log = JsonlLog(tmp_path / "log.jsonl", secrets=[])
    return AppContext(config=cfg, log=log, version={"commit": "abc", "dirty": False})


def run(coro):
    return asyncio.run(coro)


def call(app: AppContext, tool: str, args: dict | None = None) -> dict:
    async def go():
        async with Client(build_server(app)) as c:
            res = await c.call_tool(tool, args or {})
            return res.structured_content

    return run(go())


def listed(app: AppContext) -> list[str]:
    async def go():
        async with Client(build_server(app)) as c:
            return [t.name for t in (await c.list_tools()).tools]

    return run(go())


# --- registration, one per role (contract section 11) -------------------------------------


@pytest.mark.parametrize("role", ["onboarding", "inventory"])
def test_registration_lists_exactly_the_role_map(tmp_path, role):
    assert sorted(listed(make_app(tmp_path, role))) == sorted(ROLE_TOOLS[role])


def test_registration_inventory_cannot_call_ensure_user(tmp_path):
    env = call(make_app(tmp_path, "inventory"), "ensure_user", {"login": "x"})
    assert env["status"] == "refused" and env["code"] == "TOOL_NOT_AVAILABLE"


def test_registration_onboarding_cannot_call_update_computer(tmp_path):
    env = call(make_app(tmp_path, "onboarding"), "update_computer", {})
    assert env["code"] == "TOOL_NOT_AVAILABLE"


def test_registration_unknown_tool_name_is_our_envelope_not_the_sdks(tmp_path):
    env = call(make_app(tmp_path), "no_such_tool")
    assert env["status"] == "refused" and env["code"] == "TOOL_NOT_AVAILABLE"


def test_registration_unknown_role_stops_startup():
    with pytest.raises(ConfigError):
        Config.from_env({"GLPI_MCP_ROLE": "admin", "GLPI_MCP_ENTITY": ENTITY})
    with pytest.raises(ConfigError):
        Config.from_env({"GLPI_MCP_ENTITY": ENTITY})


def test_main_exits_2_for_an_unknown_role(monkeypatch, capsys):
    from mcp_server import __main__ as entry

    monkeypatch.setenv("GLPI_MCP_ROLE", "admin")
    monkeypatch.setenv("GLPI_MCP_ENTITY", ENTITY)
    assert entry.main() == 2
    assert "GLPI_MCP_ROLE" in capsys.readouterr().err


def test_role_map_is_consistent_with_the_registry():
    assert set(REGISTRY) == set(TOOL_KINDS)
    assert all(REGISTRY[n].kind == TOOL_KINDS[n] for n in TOOL_KINDS)
    assert len(TOOL_KINDS) == 18 and len(WRITE_TOOLS) == 7
    assert set(WRITE_READ_PAIRS) == WRITE_TOOLS


def test_every_role_that_can_write_can_also_read_back_through_the_paired_tool():
    for role, tools in ROLE_TOOLS.items():
        for w in WRITE_TOOLS & set(tools):
            assert WRITE_READ_PAIRS[w] in tools, f"{role} has {w} without {WRITE_READ_PAIRS[w]}"


# --- /version ------------------------------------------------------------------------------


def _get(app: AppContext, path: str) -> httpx.Response:
    async def go():
        starlette_app = build_app(app)
        async with starlette_app.router.lifespan_context(starlette_app):
            transport = httpx.ASGITransport(app=starlette_app)
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8765") as h:
                return await h.get(path)

    return run(go())


def test_version_endpoint_returns_the_git_commit(tmp_path):
    app = make_app(tmp_path)
    app.version = version_mod.read_version()
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=version_mod.REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    res = _get(app, "/version")
    assert res.status_code == 200
    assert res.json()["commit"] == head
    assert isinstance(res.json()["dirty"], bool)


def test_version_outside_a_git_checkout_is_null_not_invented(monkeypatch):
    monkeypatch.setattr(version_mod, "_git", lambda *a: None)
    assert version_mod.read_version() == {"commit": None, "dirty": None}


# --- the wrapper ---------------------------------------------------------------------------


def _with_tool(app: AppContext, schema: dict, handler) -> None:
    app.tools["probe"] = ToolSpec("probe", "read", "probe", schema, handler)


async def _ok(ctx, args):
    return {"status": "ok", "result": {"echo": args}}


def test_wrapper_missing_required_is_MISSING_REQUIRED_FIELD(tmp_path):
    app = make_app(tmp_path)
    _with_tool(app, _object_schema({"name": {"type": "string"}, "kind": {"type": "string"}}, ["name", "kind"]), _ok)
    env = run(run_tool(app, "probe", {"kind": "x"}))
    assert env["code"] == "MISSING_REQUIRED_FIELD" and env["details"]["fields"] == ["name"]


def test_wrapper_blank_required_is_MISSING_REQUIRED_FIELD_and_reported_before_a_type_error(tmp_path):
    app = make_app(tmp_path)
    _with_tool(app, _object_schema({"name": {"type": "string"}, "n": {"type": "integer"}}, ["name"]), _ok)
    env = run(run_tool(app, "probe", {"name": "   ", "n": "not-an-int"}))
    assert env["code"] == "MISSING_REQUIRED_FIELD" and env["details"]["fields"] == ["name"]


def test_wrapper_wrong_type_unknown_value_and_unknown_argument_are_INVALID_VALUE(tmp_path):
    app = make_app(tmp_path)
    schema = _object_schema({"n": {"type": "integer"}, "p": {"enum": ["a", "b"]}})
    _with_tool(app, schema, _ok)
    for bad in ({"n": "x"}, {"p": "zzz"}, {"surprise": 1}):
        env = run(run_tool(app, "probe", bad))
        assert env["status"] == "refused" and env["code"] == "INVALID_VALUE", bad
    assert run(run_tool(app, "probe", {"n": 3, "p": "a"}))["status"] == "ok"
    assert run(run_tool(app, "probe", "not a dict"))["code"] == "INVALID_VALUE"


def test_wrapper_treats_null_and_blank_optional_arguments_as_omitted(tmp_path):
    app = make_app(tmp_path)
    _with_tool(app, _object_schema({"name": {"type": "string"}, "phone": {"type": "string"}, "n": {"type": "integer"}}, ["name"]), _ok)
    env = run(run_tool(app, "probe", {"name": "x", "phone": "", "n": None}))
    assert env["status"] == "ok" and env["result"]["echo"] == {"name": "x"}  # the handler never sees a blank
    assert run(run_tool(app, "probe", {"name": None, "phone": "1"}))["details"]["fields"] == ["name"]


def test_wrapper_turns_an_exception_into_INTERNAL_without_leaking_it(tmp_path):
    app = make_app(tmp_path)

    async def boom(ctx, args):
        raise RuntimeError("secret-looking detail /etc/passwd")

    _with_tool(app, _object_schema(), boom)
    env = run(run_tool(app, "probe", {}))
    assert env["status"] == "refused" and env["code"] == "INTERNAL"
    assert "passwd" not in json.dumps(env) and "RuntimeError" not in json.dumps(env)
    err_id = env["reason"].split("id ")[1].rstrip(")")
    lines = [json.loads(x) for x in (tmp_path / "log.jsonl").read_text().splitlines()]
    assert any(e["event"] == "error" and e["id"] == err_id and "passwd" in e["line"] for e in lines)


def test_wrapper_rejects_a_malformed_envelope(tmp_path):
    app = make_app(tmp_path)

    async def bad(ctx, args):
        return {"nope": 1}

    _with_tool(app, _object_schema(), bad)
    assert run(run_tool(app, "probe", {}))["code"] == "INTERNAL"


def test_wrapper_budget_before_a_write_is_UPSTREAM_UNAVAILABLE(tmp_path):
    app = make_app(tmp_path, tool_budget_s=0.05)

    async def slow(ctx, args):
        await asyncio.sleep(1)
        return {"status": "ok", "result": {}}

    _with_tool(app, _object_schema(), slow)
    assert run(run_tool(app, "probe", {}))["code"] == "UPSTREAM_UNAVAILABLE"


def test_wrapper_budget_after_a_write_is_unknown_not_failed(tmp_path):
    app = make_app(tmp_path, tool_budget_s=0.05)

    async def slow_after_write(ctx, args):
        ctx.budget.write_sent = True
        await asyncio.sleep(1)
        return {"status": "ok", "result": {}}

    _with_tool(app, _object_schema(), slow_after_write)
    env = run(run_tool(app, "probe", {}))
    assert env["status"] == "unknown" and env["safe_to_retry"] is True


def test_wrapper_serialises_calls_under_one_lock(tmp_path):
    app = make_app(tmp_path)
    active = {"now": 0, "max": 0}

    async def tracked(ctx, args):
        active["now"] += 1
        active["max"] = max(active["max"], active["now"])
        await asyncio.sleep(0.02)
        active["now"] -= 1
        return {"status": "ok", "result": {}}

    _with_tool(app, _object_schema(), tracked)

    async def go():
        await asyncio.gather(*(run_tool(app, "probe", {}) for _ in range(5)))

    run(go())
    assert active["max"] == 1


# --- config, credentials, masked log -------------------------------------------------------


def test_config_defaults_and_bad_numbers():
    cfg = Config.from_env({"GLPI_MCP_ROLE": "inventory", "GLPI_MCP_ENTITY": ENTITY})
    assert cfg.glpi_url == "http://localhost:8080" and cfg.tool_budget_s == 300 and not cfg.exit_on_stdin_eof
    with pytest.raises(ConfigError):
        Config.from_env({"GLPI_MCP_ROLE": "inventory", "GLPI_MCP_ENTITY": ENTITY, "GLPI_MCP_PORT": "abc"})


def test_credentials_read_only_the_roles_own_token_and_never_repr_it(tmp_path):
    env_file = tmp_path / "creds.env"
    env_file.write_text(
        "GLPI_APP_TOKEN=app-secret-1\nGLPI_API_TOKEN_ONBOARDING=onb-secret-2\nGLPI_API_TOKEN_INVENTORY=inv-secret-3\n"
    )
    creds = load_credentials("onboarding", env={}, env_file=env_file)
    assert (creds.app_token, creds.api_token) == ("app-secret-1", "onb-secret-2")
    assert "secret" not in repr(creds)
    env_file.write_text("GLPI_APP_TOKEN=app-secret-1\nGLPI_API_TOKEN_ONBOARDING=onb-secret-2\n")
    with pytest.raises(ConfigError) as err:
        load_credentials("inventory", env={}, env_file=env_file)
    assert "GLPI_API_TOKEN_INVENTORY" in str(err.value) and "secret" not in str(err.value)


def test_server_log_masks_credential_values(tmp_path):
    log = JsonlLog(tmp_path / "m.jsonl", secrets=["tok-123456-abc"])
    log.emit("error", id="x", line="failed with token tok-123456-abc in header")
    log.close()
    text = (tmp_path / "m.jsonl").read_text()
    assert "tok-123456-abc" not in text and "[REDACTED]" in text


def test_server_log_refuses_an_unknown_event(tmp_path):
    log = JsonlLog(tmp_path / "m.jsonl", secrets=[])
    with pytest.raises(ValueError):
        log.emit("whatever")
