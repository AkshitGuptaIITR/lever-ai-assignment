"""Step 3.2b: startup (health, initSession, entity, scope), BackendError -> refusal, 0-call refusals."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from mcp_server.app import AppContext, build_app, run_tool
from mcp_server.backend.base import BackendError
from mcp_server.backend.legacy_rest import LegacyRestBackend
from mcp_server.config import Config, Credentials
from mcp_server.logsetup import JsonlLog
from mcp_server.testing.mock_glpi import MockGlpi
from mcp_server.tools.registry import ToolSpec, _object_schema

SESSION = "Root > Acme > India > Engineering"
ENTITIES = [
    {"id": 0, "name": "Root entity", "completename": "Root entity", "entities_id": -1},
    {"id": 1, "name": "Acme", "completename": "Root entity > Acme", "entities_id": 0},
    {"id": 2, "name": "India", "completename": "Root entity > Acme > India", "entities_id": 1},
    {"id": 4, "name": "Engineering", "completename": "Root entity > Acme > India > Engineering", "entities_id": 2},
    {"id": 5, "name": "Europe", "completename": "Root entity > Acme > Europe", "entities_id": 1},
]


def make(tmp_path: Path, entity: str = SESSION):
    mock = MockGlpi()
    mock.data["Entity"] = [dict(e) for e in ENTITIES]
    cfg = Config(role="inventory", entity_path=entity)
    log = JsonlLog(tmp_path / "s.jsonl", secrets=["api-secret-123"])

    async def no_sleep(s):
        pass

    backend = LegacyRestBackend(cfg, Credentials("app-secret-123", "api-secret-123"), log, transport=mock.transport(), sleep=no_sleep)
    app = AppContext(config=cfg, log=log, version={"commit": "abc", "dirty": False}, backend=backend)
    return app, mock, tmp_path / "s.jsonl"


def run(coro):
    return asyncio.run(coro)


def test_startup_resolves_the_entity_sets_the_scope_and_logs_the_seed_fingerprint(tmp_path):
    app, mock, log_path = make(tmp_path)
    run(app.startup())
    assert app.session_entity_id == 4
    assert list(mock.scope_of.values()) == [(4, True)]
    started = [json.loads(x) for x in log_path.read_text().splitlines() if '"startup"' in x]
    assert started[0]["seed_fingerprint"] == "deadbeef" and started[0]["entity_id"] == 4
    # health was asked first, so the log proves the traffic went through the proxy
    assert mock.calls[0][1] == "/initSession"


def test_startup_with_an_entity_that_does_not_exist_fails_closed(tmp_path):
    app, _, _ = make(tmp_path, "Root > Acme > India > Nowhere")
    with pytest.raises(BackendError) as err:
        run(app.startup())
    assert err.value.code == "NOT_FOUND"


def test_the_server_does_not_start_when_startup_fails(tmp_path):
    app, _, _ = make(tmp_path, "Root > Acme > India > Nowhere")

    async def go():
        starlette_app = build_app(app)
        async with starlette_app.router.lifespan_context(starlette_app):
            pass

    # The SDK's lifespan runs inside an anyio task group, so the error may arrive in a group.
    with pytest.raises(BaseException) as err:
        run(go())
    leaves = getattr(err.value, "exceptions", [err.value])
    assert any(isinstance(e, RuntimeError) and "NOT_FOUND" in str(e) for e in leaves)


def test_the_lifespan_opens_the_session_and_kills_it_on_shutdown(tmp_path):
    app, mock, _ = make(tmp_path)

    async def go():
        starlette_app = build_app(app)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=starlette_app), base_url="http://127.0.0.1:8765") as h:
            async with starlette_app.router.lifespan_context(starlette_app):
                assert (await h.get("/version")).json() == {"commit": "abc", "dirty": False}

    run(go())
    assert mock.count("GET", "/killSession") == 1


def _with(app: AppContext, handler) -> None:
    app.tools["probe"] = ToolSpec("probe", "read", "probe", _object_schema({"path": {"type": "string"}}), handler)


def test_a_backend_error_inside_a_tool_becomes_a_structured_refusal(tmp_path):
    app, _, _ = make(tmp_path)

    async def handler(ctx, args):
        raise BackendError("AMBIGUOUS", "two matches", "pick one of: a, b", {"candidates": ["a", "b"]})

    _with(app, handler)
    env = run(run_tool(app, "probe", {}))
    assert env == {
        "status": "refused", "code": "AMBIGUOUS", "reason": "two matches",
        "resolve_hint": "pick one of: a, b", "details": {"candidates": ["a", "b"]},
    }


def test_an_out_of_scope_entity_is_refused_with_zero_glpi_calls(tmp_path):
    app, mock, _ = make(tmp_path)
    run(app.startup())
    before = len(mock.calls)

    async def handler(ctx, args):
        await ctx.entities.resolve(args["path"])
        return {"status": "ok", "result": {}}

    _with(app, handler)
    env = run(run_tool(app, "probe", {"path": "Root > Acme > Europe"}))
    assert env["code"] == "OUT_OF_SCOPE" and "Root > Acme > India > Engineering" in env["resolve_hint"]
    assert len(mock.calls) == before  # not one request left the process


def test_a_nonexistent_entity_names_the_likely_fix_in_the_hint_and_does_not_use_it(tmp_path):
    app, _, _ = make(tmp_path, "Root > Acme")  # as Agent A: the session sees all of Acme
    run(app.startup())

    async def handler(ctx, args):
        await ctx.entities.resolve(args["path"])
        return {"status": "ok", "result": {}}

    _with(app, handler)
    env = run(run_tool(app, "probe", {"path": "Root > Acme > India > Eng"}))
    assert env["code"] == "NOT_FOUND" and "Root > Acme > India > Engineering" in env["resolve_hint"]


def test_a_budget_overrun_after_a_dropped_write_is_unknown(tmp_path):
    app, mock, _ = make(tmp_path)
    app.config = Config(role="inventory", entity_path=SESSION, tool_budget_s=0.05)
    run(app.startup())

    async def handler(ctx, args):
        mock.script_dropped_write("POST", "/Group")
        await ctx.backend.create("Group", {"name": "g"}, (4, True))
        await asyncio.sleep(1)  # the tool is still busy when the budget runs out
        return {"status": "ok", "result": {}}

    _with(app, handler)
    env = run(run_tool(app, "probe", {}))
    assert env["status"] == "unknown" and env["safe_to_retry"] is True
