"""Process configuration, from the environment only (contract section 2).

Nothing here comes from a prompt or from argv. Credentials are read inside the process, from the
environment or else from the file named by GLPI_ENV_FILE, and are never printed or logged.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from mcp_server.roles import ROLE_TOOLS

DEFAULT_GLPI_URL = "http://localhost:8080"  # the proxy, nothing else (CLAUDE.md: all traffic via the proxy)
DEFAULT_PORT = 8765
DEFAULT_BUDGET_S = 300.0

# Decision: each role reads exactly one bot token and never the other (contract section 2);
# only tests may read both.
ROLE_TOKEN_VAR = {
    "onboarding": "GLPI_API_TOKEN_ONBOARDING",
    "inventory": "GLPI_API_TOKEN_INVENTORY",
}
APP_TOKEN_VAR = "GLPI_APP_TOKEN"


class ConfigError(Exception):
    """Startup must stop. The message is one sanitised line and never holds a credential."""


@dataclass(frozen=True)
class Config:
    role: str
    entity_path: str
    glpi_url: str = DEFAULT_GLPI_URL
    port: int = DEFAULT_PORT
    tool_budget_s: float = DEFAULT_BUDGET_S
    log_file: Path | None = None
    env_file: Path = field(default_factory=lambda: Path(".env"))
    # Decision: the stdin-EOF watchdog is opt-in. The launcher sets it (its stdin is a pipe from
    # the parent); a server started by hand, or under a shell whose stdin is closed, must not
    # exit at once because it read EOF.
    exit_on_stdin_eof: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Config":
        env = os.environ if env is None else env
        role = (env.get("GLPI_MCP_ROLE") or "").strip()
        if role not in ROLE_TOOLS:
            # Decision: fail closed. An unknown or missing role never falls back to a default
            # role, because a default would grant a tool set nobody asked for.
            raise ConfigError(f"GLPI_MCP_ROLE must be one of {sorted(ROLE_TOOLS)}")
        entity = (env.get("GLPI_MCP_ENTITY") or "").strip()
        if not entity:
            raise ConfigError("GLPI_MCP_ENTITY is required (the session entity path)")
        try:
            port = int(env.get("GLPI_MCP_PORT") or DEFAULT_PORT)
            budget = float(env.get("GLPI_MCP_TOOL_BUDGET_S") or DEFAULT_BUDGET_S)
        except ValueError as exc:
            raise ConfigError("GLPI_MCP_PORT and GLPI_MCP_TOOL_BUDGET_S must be numbers") from exc
        if not (0 <= port <= 65535) or budget <= 0:
            raise ConfigError("GLPI_MCP_PORT or GLPI_MCP_TOOL_BUDGET_S is out of range")
        log_file = env.get("GLPI_MCP_LOG_FILE")
        return cls(
            role=role,
            entity_path=entity,
            glpi_url=(env.get("GLPI_URL") or DEFAULT_GLPI_URL).rstrip("/"),
            port=port,
            tool_budget_s=budget,
            log_file=Path(log_file) if log_file else None,
            env_file=Path(env.get("GLPI_ENV_FILE") or ".env"),
            exit_on_stdin_eof=(env.get("GLPI_MCP_EXIT_ON_STDIN_EOF") == "1"),
        )


@dataclass(frozen=True)
class Credentials:
    app_token: str
    api_token: str

    def __repr__(self) -> str:  # never let a stray print or log line show a token
        return "Credentials(app_token=[REDACTED], api_token=[REDACTED])"

    def secrets(self) -> list[str]:
        """The values this process may mask: its own app token and its own role's token, nothing else."""
        return [self.app_token, self.api_token]


def _read_env_file(path: Path) -> dict[str, str]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip().strip("'\"")
    return out


def load_credentials(
    role: str, env: Mapping[str, str] | None = None, env_file: Path | None = None
) -> Credentials:
    """The app token and the role's own API token: environment first, then the env file."""
    env = os.environ if env is None else env
    token_var = ROLE_TOKEN_VAR[role]
    file_values: dict[str, str] | None = None

    def get(name: str) -> str:
        nonlocal file_values
        value = env.get(name)
        if value:
            return value
        if file_values is None:
            file_values = _read_env_file(env_file or Path(env.get("GLPI_ENV_FILE") or ".env"))
        return file_values.get(name, "")

    app, api = get(APP_TOKEN_VAR), get(token_var)
    missing = [n for n, v in ((APP_TOKEN_VAR, app), (token_var, api)) if not v]
    if missing:
        # Names only, never values.
        raise ConfigError(f"missing credential(s): {', '.join(missing)}")
    return Credentials(app_token=app, api_token=api)
