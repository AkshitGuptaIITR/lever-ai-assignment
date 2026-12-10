"""ToolSpec and the per-call context (kept apart from the registry so tool modules can import them)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from mcp_server.budget import Budget
from mcp_server.config import Config
from mcp_server.envelope import Envelope
from mcp_server.logsetup import JsonlLog


@dataclass
class ToolContext:
    config: Config
    log: JsonlLog
    budget: Budget
    backend: Any = None  # a GlpiBackend
    entities: Any = None  # the EntityDirectory (cached tree, scope check)
    session_entity_id: int | None = None


Handler = Callable[[ToolContext, dict[str, Any]], Awaitable[Envelope]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    kind: str  # "read" | "write"
    description: str
    input_schema: dict[str, Any]
    handler: Handler


def _object_schema(properties: dict[str, Any] | None = None, required: list[str] | None = None) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties or {},
        # Decision: unknown arguments are refused, not ignored. A misspelt `entity_pth` that was
        # silently dropped would run the tool in the default scope instead of the one asked for.
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    return schema
