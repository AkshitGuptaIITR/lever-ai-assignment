"""Lead's M1 audit (BUG 1-4 and the minors): each test fails on the pre-fix code."""

from __future__ import annotations

import asyncio

import pytest

from mcp_server.app import run_tool
from mcp_server.backend.base import BackendError
from mcp_server.testing.mock_glpi import INJECTED_502, MockGlpi
from mcp_server.tools.registry import ToolSpec, _object_schema
from tests.mcp.unit.test_backend import SCOPE, Rig, run
from tests.mcp.unit.test_skeleton import make_app


def _app_with(tmp_path, handler, kind="write"):
    app = make_app(tmp_path)
    app.tools["probe"] = ToolSpec("probe", kind, "probe", _object_schema(), handler)
    return app


# --- BUG 1: a failure after a forwarded write is unknown, never refused -----------------------


def test_backend_error_after_a_write_was_sent_is_unknown(tmp_path):
    async def handler(ctx, args):
        ctx.budget.write_sent = True
        raise BackendError("UPSTREAM_UNAVAILABLE", "readback failed")

    env = run(run_tool(_app_with(tmp_path, handler), "probe", {}))
    assert env["status"] == "unknown" and "readback failed" in env["reason"]


def test_generic_exception_after_a_write_was_sent_is_unknown(tmp_path):
    async def handler(ctx, args):
        ctx.budget.write_sent = True
        raise RuntimeError("boom after the write")

    env = run(run_tool(_app_with(tmp_path, handler), "probe", {}))
    assert env["status"] == "unknown"


def test_errors_before_any_write_stay_refusals(tmp_path):
    async def backend_err(ctx, args):
        raise BackendError("NOT_FOUND", "gone")

    async def generic(ctx, args):
        raise RuntimeError("boom")

    assert run(run_tool(_app_with(tmp_path, backend_err), "probe", {}))["code"] == "NOT_FOUND"
    assert run(run_tool(_app_with(tmp_path, generic), "probe", {}))["code"] == "INTERNAL"


# --- BUG 2: nothing raises outside the wrapper -------------------------------------------------


def test_a_backend_error_with_an_undefined_code_becomes_INTERNAL(tmp_path):
    async def handler(ctx, args):
        raise BackendError("NOT_A_CODE", "x")

    env = run(run_tool(_app_with(tmp_path, handler), "probe", {}))
    assert env["status"] == "refused" and env["code"] == "INTERNAL"


def test_a_broken_log_cannot_turn_an_answer_into_an_exception(tmp_path):
    async def handler(ctx, args):
        raise RuntimeError("boom")

    app = _app_with(tmp_path, handler)

    def broken(*a, **k):
        raise OSError("disk full")

    app.log.emit = broken  # type: ignore[method-assign]
    env = run(run_tool(app, "probe", {}))
    assert env["code"] == "INTERNAL"


def test_a_crashing_validator_becomes_INTERNAL(tmp_path, monkeypatch):
    import mcp_server.app as appmod

    def boom(spec, args):
        raise RuntimeError("validator exploded")

    monkeypatch.setattr(appmod, "validate_args", boom)

    async def ok_handler(ctx, args):
        return {"status": "ok", "result": {}}

    env = run(run_tool(_app_with(tmp_path, ok_handler), "probe", {}))
    assert env["code"] == "INTERNAL"


# --- BUG 3: the scope cache is cleared before changeActiveEntities is sent -----------------------


def test_cancelled_scope_change_cannot_leave_a_stale_scope_cached(tmp_path):
    rig = Rig(tmp_path, MockGlpi())

    async def go():
        await rig.backend.open()
        await rig.backend.list_items("Computer", SCOPE)  # scope (4, True) is cached
        assert rig.backend._scope == SCOPE
        original = rig.backend._http.send

        async def cancelled(method, path, **kw):
            if path == "/changeActiveEntities":
                raise asyncio.CancelledError
            return await original(method, path, **kw)

        rig.backend._http.send = cancelled  # type: ignore[method-assign]
        with pytest.raises(asyncio.CancelledError):
            await rig.backend.list_items("Computer", (5, False))
        return rig.backend._scope

    assert run(go()) is None  # before the fix this still said (4, True)


# --- BUG 4: a failed re-init does not kill the backend until restart ---------------------------------


def test_next_call_retries_initSession_after_a_failed_reinit(tmp_path):
    rig = Rig(tmp_path, MockGlpi())

    async def go():
        await rig.backend.open()
        await rig.backend.list_items("Computer", SCOPE)
        rig.mock.expire_all()
        # Every initSession attempt of the re-init fails (a brief outage) ...
        rig.mock.script("GET", "/initSession", *[INJECTED_502() for _ in range(4)])
        with pytest.raises(BackendError) as err:
            await rig.backend.list_items("Computer", SCOPE)
        assert err.value.code == "SESSION_FAILED"
        # ... and the next call tries initSession again BEFORE sending anything with a missing token.
        mark = len(rig.mock.calls)
        result = await rig.backend.list_items("Computer", SCOPE)
        return result, [c for c in rig.mock.calls[mark:]]

    result, calls = run(go())
    assert calls[0][1] == "/initSession" and all(code != 401 for _, _, code in calls)
    assert rig.backend._session is not None and result.items is not None
