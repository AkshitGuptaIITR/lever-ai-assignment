"""`uv run python -m mcp_server`: one server process per role, configured from the environment."""

from __future__ import annotations

import os
import sys
import threading

import uvicorn

from mcp_server.app import AppContext, build_app
from mcp_server.backend.legacy_rest import LegacyRestBackend
from mcp_server.config import Config, ConfigError, load_credentials
from mcp_server.logsetup import JsonlLog, default_log_path
from mcp_server.version import read_version


def _watch_stdin(server: uvicorn.Server) -> None:
    """Exit on stdin EOF: the launcher's pipe closes when the parent exits or dies.

    uvicorn finishes the call in flight before it stops. Decision: no os.kill(pid, 0) polling of
    the parent, because on Windows that call terminates the target process.
    """
    try:
        # Decision: os.read on the raw descriptor, not sys.stdin.buffer.read. A daemon thread
        # blocked inside the buffered reader's lock crashes the interpreter at shutdown on Windows
        # (exit code 0xC0000005) when startup fails before stdin ever reaches EOF.
        while os.read(sys.stdin.fileno(), 4096):
            pass
    except (OSError, ValueError):
        pass
    server.should_exit = True


def main() -> int:
    try:
        config = Config.from_env()
    except ConfigError as exc:
        print(f"mcp_server: {exc}", file=sys.stderr)
        return 2
    try:
        credentials = load_credentials(config.role, env_file=config.env_file)
    except ConfigError as exc:
        print(f"mcp_server: {exc}", file=sys.stderr)
        return 2
    # Decision: the log masks this process's own credential values (app token and this role's token), as defence in depth.
    log = JsonlLog(config.log_file or default_log_path(config.role), secrets=credentials.secrets())
    backend = LegacyRestBackend(config, credentials, log)
    app = AppContext(config=config, log=log, version=read_version(), backend=backend)
    # Decision: bind to 127.0.0.1 only. The server has no authentication and holds a bot token.
    server = uvicorn.Server(uvicorn.Config(build_app(app), host="127.0.0.1", port=config.port, log_level="warning"))
    if config.exit_on_stdin_eof:
        threading.Thread(target=_watch_stdin, args=(server,), daemon=True).start()
    try:
        server.run()
    finally:
        log.emit("shutdown")
        log.close()
    # uvicorn's own convention: 3 when startup failed (the session or the entity did not open).
    return 0 if server.started else 3


if __name__ == "__main__":
    raise SystemExit(main())
