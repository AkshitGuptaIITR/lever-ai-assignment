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


# --- minors 5, 6: send() exception paths -----------------------------------------------------------------

import json  # noqa: E402
import sys  # noqa: E402

import httpx  # noqa: E402

from mcp_server.backend.http import GlpiHttp, Kind  # noqa: E402
from mcp_server.budget import CURRENT_BUDGET, Budget  # noqa: E402
from mcp_server.logsetup import JsonlLog  # noqa: E402


def _http(tmp_path, fn):
    log = JsonlLog(tmp_path / "h.jsonl", secrets=[])
    return GlpiHttp("http://proxy", "app-token", log, transport=httpx.MockTransport(fn)), tmp_path / "h.jsonl"


@pytest.mark.parametrize(
    "exc",
    [httpx.ReadTimeout("slow"), httpx.DecodingError("bad gzip"), httpx.TooManyRedirects("loop"), httpx.ReadError("reset")],
)
def test_send_a_lost_or_garbled_answer_to_a_write_is_LOST_and_counted(tmp_path, exc):
    def fn(request):
        raise exc

    http, _ = _http(tmp_path, fn)
    budget = Budget(30)

    async def go():
        CURRENT_BUDGET.set(budget)
        return await http.send("POST", "/Group", session_token="s", json={"input": {"name": "x"}})

    r = run(go())
    assert r.kind is Kind.LOST and http.writes == 1 and budget.write_sent is True


def test_send_connect_error_on_a_write_is_not_forwarded_not_counted_and_clears_the_flag(tmp_path):
    def fn(request):
        raise httpx.ConnectError("refused")

    http, _ = _http(tmp_path, fn)
    budget = Budget(30)

    async def go():
        CURRENT_BUDGET.set(budget)
        return await http.send("POST", "/Group", session_token="s", json={})

    r = run(go())
    assert r.kind is Kind.NOT_FORWARDED and http.writes == 0 and budget.write_sent is False


def test_send_5xx_on_a_write_is_LOST_and_counted(tmp_path):
    http, _ = _http(tmp_path, lambda request: httpx.Response(500, text="<html>boom</html>"))
    budget = Budget(30)

    async def go():
        CURRENT_BUDGET.set(budget)
        return await http.send("PUT", "/Computer/3", session_token="s", json={})

    assert run(go()).kind is Kind.LOST and http.writes == 1 and budget.write_sent is True


def test_a_write_cancelled_in_flight_is_counted_and_logged_as_sent(tmp_path):
    async def slow(request):
        await asyncio.sleep(30)
        return httpx.Response(200, json={})

    http, log_path = _http(tmp_path, slow)
    budget = Budget(30)

    async def go():
        CURRENT_BUDGET.set(budget)
        task = asyncio.ensure_future(http.send("POST", "/Group", session_token="s", json={}))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(go())
    events = [json.loads(x)["event"] for x in log_path.read_text().splitlines()]
    assert http.writes == 1 and "write_forwarded" in events and budget.write_sent is True


@pytest.mark.parametrize("method, path", [("GET", "/Computer"), ("POST", "/Group")])
def test_glpi_array_401_is_expiry_on_a_read_and_on_a_write(tmp_path, method, path):
    body = ["ERROR_SESSION_TOKEN_INVALID", "session_token seems invalid"]
    http, _ = _http(tmp_path, lambda request: httpx.Response(401, json=body))
    r = run(http.send(method, path, session_token="s", json={}))
    assert r.kind is Kind.EXPIRED and r.fault == "expired_glpi_401"
    # GLPI processed (and refused) the request, so for a write it counts as forwarded; the proxy's own 401 does not.
    assert http.writes == (1 if method == "POST" else 0)


def test_glpi_array_401_on_a_write_reinits_and_retries_through_the_backend(tmp_path):
    rig = Rig(tmp_path, MockGlpi())

    async def go():
        await rig.backend.open()
        await rig.backend.create("Group", {"name": "a"}, SCOPE)
        rig.mock.expire_all()
        return await rig.backend.create("Group", {"name": "b"}, SCOPE)

    assert type(run(go())).__name__ == "Applied" and rig.events("reinit")


# --- minor 7: get_item returns None only for a 404 -------------------------------------------------------


def test_get_item_with_a_non_object_body_is_an_error_not_none(tmp_path):
    rig = Rig(tmp_path, MockGlpi())

    async def go():
        await rig.backend.open()
        rig.mock.script("GET", "/Computer/7", httpx.Response(200, json=["not", "an", "object"]))
        return await rig.backend.get_item("Computer", 7, SCOPE)

    with pytest.raises(BackendError) as err:
        run(go())
    assert err.value.code == "UPSTREAM_UNAVAILABLE"


# --- minor 9: a GLPI_URL that is not the proxy ---------------------------------------------------------------


def test_startup_refuses_a_url_without_proxy_health(tmp_path):
    mock = MockGlpi()
    mock.proxy_health = False
    rig = Rig(tmp_path, mock)
    with pytest.raises(BackendError) as err:
        run(rig.backend.open())
    assert err.value.code == "UPSTREAM_UNAVAILABLE" and "proxy" in err.value.reason
    assert mock.count("GET", "/initSession") == 0  # no credentials were sent to something that is not the proxy


# --- minor 4 of the test list: the log test must be able to fail for the app and api tokens ---------------------


def test_server_log_holds_no_app_or_api_token_even_with_no_masking(tmp_path):
    from tests.mcp.unit.test_backend import API_TOKEN, APP_TOKEN

    rig = Rig(tmp_path, MockGlpi())
    rig.log = JsonlLog(tmp_path / "unmasked.jsonl", secrets=[])  # nothing is masked, so a leak cannot hide
    rig.backend._log = rig.log
    rig.backend._http._log = rig.log

    async def go():
        await rig.backend.open()
        await rig.backend.list_items("Computer", SCOPE)
        await rig.backend.create("Group", {"name": "g"}, SCOPE)

    run(go())
    text = (tmp_path / "unmasked.jsonl").read_text()
    assert APP_TOKEN not in text and API_TOKEN not in text and "tok-" not in text


# --- minors 11, 13, 14, 15 and the launcher's argv/env ----------------------------------------------------


def test_connect_error_tail_is_masked(tmp_path, monkeypatch):
    import mcp_server.client as client_mod

    secret = "s3cr3t-token-value-123"
    err_file = tmp_path / "child.stderr"
    err_file.write_text(f"Traceback ... Authorization: user_token {secret} ... boom", encoding="utf-8")

    class Dead:
        returncode = 3

        def poll(self):
            return 3

    with pytest.raises(client_mod.ConnectError) as err:
        client_mod._wait_for_version("http://127.0.0.1:1", Dead(), err_file, [secret])  # type: ignore[arg-type]
    assert secret not in str(err.value) and "[REDACTED]" in str(err.value)


def test_fake_client_has_server_url_none_and_protocol_names_it():
    from mcp_server.client import ToolClient
    from mcp_server.testing.fake_client import FakeClient

    assert FakeClient({}).server_url is None
    assert "server_url" in ToolClient.__annotations__


def test_fake_client_rejects_an_undefined_refusal_code():
    from mcp_server.testing.fake_client import FakeClient

    bad = {"status": "refused", "code": "OUT_OF_SPACE", "reason": "r", "resolve_hint": "h", "details": {}}
    with pytest.raises(ValueError, match="OUT_OF_SPACE"):
        FakeClient({"list_computers": bad}).call("list_computers")


def test_client_timeout_follows_the_tool_budget_for_the_inprocess_client(tmp_path, monkeypatch):
    import mcp_server.testing.inprocess as inproc

    seen = {}

    class Spy:
        def __init__(self, factory, *, timeout_s=None, **kw):
            seen["timeout"] = timeout_s

    monkeypatch.setattr(inproc, "McpToolClient", Spy)
    inproc.connect_inprocess("onboarding", "Root > Acme", log_file=tmp_path / "l.jsonl", tool_budget_s=20)
    assert seen["timeout"] == 80.0


@pytest.mark.parametrize("role, own, other", [
    ("onboarding", "GLPI_API_TOKEN_ONBOARDING", "GLPI_API_TOKEN_INVENTORY"),
    ("inventory", "GLPI_API_TOKEN_INVENTORY", "GLPI_API_TOKEN_ONBOARDING"),
])
def test_launcher_passes_the_child_only_its_own_role_token(tmp_path, monkeypatch, role, own, other):
    import mcp_server.client as client_mod

    captured = {}

    class FakeProc:
        returncode = None

        def poll(self):
            return None

    def fake_popen(argv, **kw):
        captured["argv"], captured["env"], captured["stdin"] = argv, kw["env"], kw.get("stdin")
        return FakeProc()

    monkeypatch.setattr(client_mod.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(client_mod, "_wait_for_version", lambda *a, **k: None)
    monkeypatch.setattr(client_mod, "McpToolClient", lambda *a, **k: "client")
    monkeypatch.setenv("GLPI_APP_TOKEN", "app-secret-xyz")
    monkeypatch.setenv(own, "own-secret-xyz")
    monkeypatch.setenv(other, "other-secret-xyz")
    monkeypatch.setenv("SOME_OTHER_TOKEN", "unrelated-secret-xyz")
    monkeypatch.setenv("DB_PASSWORD", "db-secret-xyz")
    assert client_mod.connect(role, "Root > Acme", log_file=tmp_path / "x.jsonl") == "client"
    assert captured["argv"] == [sys.executable, "-m", "mcp_server"]
    assert not any("secret" in a for a in captured["argv"])
    env = captured["env"]
    assert env[own] == "own-secret-xyz" and env["GLPI_APP_TOKEN"] == "app-secret-xyz"
    assert other not in env and "SOME_OTHER_TOKEN" not in env and "DB_PASSWORD" not in env
    assert "other-secret-xyz" not in env.values() and "unrelated-secret-xyz" not in env.values()
    assert env["GLPI_MCP_ROLE"] == role and env["GLPI_MCP_ENTITY"] == "Root > Acme"
    assert env["GLPI_MCP_EXIT_ON_STDIN_EOF"] == "1" and env["GLPI_MCP_PORT"].isdigit()
    assert captured["stdin"] is not None


def test_a_server_log_masks_only_the_secrets_it_was_given(tmp_path):
    # The log never reads the environment: another role's token in the env is simply not its business.
    import os

    os.environ["GLPI_API_TOKEN_INVENTORY"] = "inventory-only-secret-123"
    try:
        log = JsonlLog(tmp_path / "m.jsonl", secrets=["onboarding-own-secret-123"])
        assert log._secrets == ["onboarding-own-secret-123"]
    finally:
        del os.environ["GLPI_API_TOKEN_INVENTORY"]
