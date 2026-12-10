"""The server inside the caller's process, over the SDK's in-memory transport (contract section 11).

"One process" for the live tests: the test process runs the server, the proxy is on, and the server
log is written by that same process. The server opens its session and resolves its entity exactly
as `python -m mcp_server` does (AppContext.startup).
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

import httpx
from mcp.client.client import Client

from mcp_server.app import AppContext, build_server
from mcp_server.backend.legacy_rest import LegacyRestBackend
from mcp_server.client import CLIENT_MARGIN_S, McpToolClient
from mcp_server.config import Config, load_credentials
from mcp_server.logsetup import JsonlLog
from mcp_server.version import read_version


def connect_inprocess(
    role: str,
    entity_path: str,
    *,
    log_file: Path,
    transport: httpx.AsyncBaseTransport | None = None,
    tool_budget_s: float | None = None,
    credentials: Any = None,
) -> McpToolClient:
    """Returns a ToolClient; `client.app` is the running AppContext (None until it is open)."""
    holder: dict[str, AppContext] = {}

    @asynccontextmanager
    async def factory() -> AsyncIterator[Client]:
        env = {"GLPI_MCP_ROLE": role, "GLPI_MCP_ENTITY": entity_path}
        if tool_budget_s is not None:
            env["GLPI_MCP_TOOL_BUDGET_S"] = str(tool_budget_s)
        config = Config.from_env(env)
        creds = credentials or load_credentials(role)
        log = JsonlLog(Path(log_file), secrets=creds.secrets())
        backend = LegacyRestBackend(config, creds, log, transport=transport)
        app = AppContext(config=config, log=log, version=read_version(), backend=backend)
        await app.startup()
        holder["app"] = app
        try:
            async with Client(build_server(app)) as client:
                yield client
        finally:
            await app.shutdown()
            log.close()

    # Decision (audit 14): the client waits budget + 60 s, as the launched client does, not the 360 s default.
    timeout = None if tool_budget_s is None else tool_budget_s + CLIENT_MARGIN_S
    client = McpToolClient(factory, timeout_s=timeout)
    client.app = holder.get("app")  # type: ignore[attr-defined]
    return client
