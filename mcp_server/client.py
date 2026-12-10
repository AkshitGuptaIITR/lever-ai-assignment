"""ToolClient: the one synchronous interface the agents and the harness use (contract section 9).

Sync on top of the async SDK client through a blocking portal, so agent code stays plain
sequential Python. `call` always returns a contract section 3 envelope and never raises for a
tool-level problem; a transport failure or a client timeout becomes an envelope too:
  write tool -> {"status": "unknown", "safe_to_retry": true, ...}
  read tool  -> refused UPSTREAM_UNAVAILABLE
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Any, Callable, Protocol

import anyio
from anyio.from_thread import start_blocking_portal
from mcp.client.client import Client

from agents.common.transcript import mask
from mcp_server.config import APP_TOKEN_VAR, DEFAULT_BUDGET_S, ROLE_TOKEN_VAR, ConfigError, load_credentials
from mcp_server.envelope import Envelope, refused, unknown
from mcp_server.roles import ROLE_TOOLS, WRITE_TOOLS
from mcp_server.version import REPO_ROOT

# Decision: the client waits this long beyond the server's own tool budget before it gives up,
# so the server's answer (a budget refusal or `unknown`) normally arrives first (contract 4.1).
CLIENT_MARGIN_S = 60.0
READY_TIMEOUT_S = 60.0  # the floor; the real wait is ready_timeout_s() (audit 12)
SHUTDOWN_WAIT_S = 20.0


class ToolClient(Protocol):
    server_url: str | None  # the launched server's base URL; None on FakeClient (contract section 9)

    def list_tools(self) -> list[str]: ...
    def call(self, tool: str, args: dict) -> dict: ...  # always a section 3 envelope
    def close(self) -> None: ...


class ConnectError(RuntimeError):
    """The server could not be started or reached. The message names the cause, never a secret."""


def client_timeout_s() -> float:
    try:
        budget = float(os.environ.get("GLPI_MCP_TOOL_BUDGET_S") or DEFAULT_BUDGET_S)
    except ValueError:
        budget = DEFAULT_BUDGET_S
    return budget + CLIENT_MARGIN_S


def ready_timeout_s() -> float:
    # Decision (audit 12): startup runs health, initSession, the whole entity tree and a scope call, each of
    # which the proxy may delay or fault, so the wait follows the tool budget instead of a fixed 60 s.
    return max(READY_TIMEOUT_S, client_timeout_s())


def _client_side_envelope(tool: str, why: str) -> Envelope:
    if tool in WRITE_TOOLS:
        # The request may have been sent and committed; only a lookup can tell (contract 4.2).
        return unknown(f"client-side failure during {tool}: {why}", None, safe_to_retry=True)
    return refused(
        "UPSTREAM_UNAVAILABLE",
        f"client-side failure during {tool}: {why}",
        "retry the call; the server or its transport did not answer",
    )


def _envelope_of(result: Any) -> Envelope | None:
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict) and structured.get("status") in ("ok", "refused", "unknown"):
        return structured
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        if text:
            try:
                parsed = json.loads(text)
            except ValueError:
                continue
            if isinstance(parsed, dict) and parsed.get("status") in ("ok", "refused", "unknown"):
                return parsed
    return None


AsyncClientFactory = Callable[[], AbstractAsyncContextManager[Client]]


class McpToolClient:
    """A ToolClient over an MCP session. `factory` opens the async SDK client (HTTP or in-memory)."""

    def __init__(
        self,
        factory: AsyncClientFactory,
        *,
        timeout_s: float | None = None,
        process: subprocess.Popen | None = None,
        on_close: Callable[[], None] | None = None,
        url: str | None = None,
    ) -> None:
        self.url = url  # the child server's base URL when this client launched one
        self.server_url = url  # the contract section 9 name for the same value
        self._factory = factory
        self._timeout = client_timeout_s() if timeout_s is None else timeout_s
        self._process = process
        self._on_close = on_close
        self._portal_cm = start_blocking_portal()
        self._portal = self._portal_cm.__enter__()
        self._client: Client | None = None
        self._closed = False
        self._ready = None
        self._stop = None
        # Decision: one long-lived task enters and leaves the SDK client. anyio cancel scopes must
        # be exited by the task that entered them, so open/close cannot be separate portal calls.
        self._runner = self._portal.start_task_soon(self._run)
        try:
            self._portal.call(self._wait_ready)
        except BaseException:
            self.close()
            raise

    async def _run(self) -> None:
        self._ready = anyio.Event()
        self._stop = anyio.Event()
        self._start_error: BaseException | None = None
        try:
            async with self._factory() as client:
                self._client = client
                self._ready.set()
                await self._stop.wait()
        except BaseException as exc:  # noqa: BLE001  # reported to the opener through _wait_ready
            self._start_error = exc
            self._ready.set()

    async def _wait_ready(self) -> None:
        while self._ready is None:
            await anyio.sleep(0.005)
        with anyio.fail_after(ready_timeout_s()):
            await self._ready.wait()
        if self._start_error is not None or self._client is None:
            raise ConnectError(f"could not open the MCP session: {type(self._start_error).__name__}")

    def list_tools(self) -> list[str]:
        async def go() -> list[str]:
            assert self._client is not None
            with anyio.fail_after(self._timeout):
                return [t.name for t in (await self._client.list_tools()).tools]

        return self._portal.call(go)

    def call(self, tool: str, args: dict) -> dict:
        if self._closed or self._client is None:
            return _client_side_envelope(tool, "the client is closed")

        async def go() -> Any:
            assert self._client is not None
            with anyio.fail_after(self._timeout):
                return await self._client.call_tool(tool, args or {})

        try:
            result = self._portal.call(go)
        except TimeoutError:
            return _client_side_envelope(tool, f"no answer within {self._timeout:g}s")
        except Exception as exc:  # noqa: BLE001  # Decision: a transport problem is an envelope, never a raise.
            return _client_side_envelope(tool, type(exc).__name__)
        envelope = _envelope_of(result)
        if envelope is None:
            return _client_side_envelope(tool, "the server's answer was not a result envelope")
        return envelope

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self._stop is not None:
                self._portal.call(self._stop.set)
            try:
                self._runner.result(timeout=SHUTDOWN_WAIT_S)
            except Exception:  # noqa: BLE001  # shutdown is best effort
                pass
        finally:
            self._portal_cm.__exit__(None, None, None)
            if self._on_close is not None:
                self._on_close()
            _stop_process(self._process)

    def __enter__(self) -> "McpToolClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _stop_process(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    try:
        if process.stdin:
            process.stdin.close()  # EOF: the server finishes the call in flight, kills its session, exits
        process.wait(timeout=SHUTDOWN_WAIT_S)
    except (subprocess.TimeoutExpired, OSError):
        # Popen.kill() is TerminateProcess on Windows and SIGKILL elsewhere.
        process.kill()
        process.wait(timeout=10)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_version(url: str, process: subprocess.Popen, stderr_path: Path, secrets: list[str] | None = None) -> None:
    wait = ready_timeout_s()
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if process.poll() is not None:
            tail = ""
            try:
                # Decision (audit 11): the child's stderr can echo a secret (a traceback with a header), so it
                # goes through the same masking as the server log before it reaches an exception message.
                tail = " ".join(str(mask(stderr_path.read_text(errors="replace"), secrets or [])).split())[-300:]
            except OSError:
                pass
            raise ConnectError(f"the server exited with code {process.returncode} before it was ready: {tail}")
        try:
            with urllib.request.urlopen(f"{url}/version", timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.2)
    raise ConnectError(f"the server did not answer /version within {wait:g}s")


_SECRET_NAME = re.compile(r"TOKEN|PASSWORD|SECRET", re.IGNORECASE)


def child_env(role: str) -> dict[str, str]:
    """The environment for the server child: the parent's, minus every secret except this role's own two.

    Decision (contract section 2): a server for one role never receives the other role's token. Any other
    variable that looks like a secret is dropped too; the child needs only the app token and its own API token.
    """
    keep = {APP_TOKEN_VAR, ROLE_TOKEN_VAR[role]}
    return {k: v for k, v in os.environ.items() if k in keep or not _SECRET_NAME.search(k)}


def _own_secrets(role: str) -> list[str]:
    try:
        return load_credentials(role).secrets()  # this role's token and the app token only
    except ConfigError:
        return []  # the credentials are in a file only the child reads; nothing to mask here


def connect(role: str, entity_path: str, *, log_file: Path) -> ToolClient:
    """Launch this role's MCP server as a child process and connect to it (contract section 2).

    Credentials reach the child only through the inherited environment (or the file named by
    GLPI_ENV_FILE, which the child reads itself); never through argv.
    """
    if role not in ROLE_TOOLS:
        raise ConnectError(f"unknown role {role!r}")
    port = _free_port()
    log_file = Path(log_file).resolve()
    log_file.parent.mkdir(parents=True, exist_ok=True)
    env = child_env(role)
    env.update(
        GLPI_MCP_ROLE=role,
        GLPI_MCP_ENTITY=entity_path,
        GLPI_MCP_PORT=str(port),
        GLPI_MCP_LOG_FILE=str(log_file),
        GLPI_MCP_EXIT_ON_STDIN_EOF="1",
    )
    if env.get("GLPI_ENV_FILE"):
        env["GLPI_ENV_FILE"] = str(Path(env["GLPI_ENV_FILE"]).resolve())
    stderr_path = log_file.with_suffix(".stderr")
    with open(stderr_path, "wb") as stderr:
        # Decision: the parent's own interpreter, never a bare `python` from PATH, so the child
        # always runs in the same venv whether or not `uv run` started the parent.
        process = subprocess.Popen(
            [sys.executable, "-m", "mcp_server"],
            cwd=REPO_ROOT,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=stderr,
        )
    url = f"http://127.0.0.1:{port}"
    try:
        _wait_for_version(url, process, stderr_path, _own_secrets(role))
        return McpToolClient(lambda: Client(f"{url}/mcp"), process=process, url=url)
    except BaseException:
        _stop_process(process)
        raise
