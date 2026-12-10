"""ToolSpec, the per-call context, and the registry of every tool the server can ever offer.

Which of these a process actually lists is decided by roles.ROLE_TOOLS (fail closed), not here.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from mcp_server.config import Config
from mcp_server.envelope import Envelope, refused
from mcp_server.logsetup import JsonlLog
from mcp_server.roles import TOOL_KINDS


@dataclass
class Budget:
    """The longest one tool call may take (contract section 4.1).

    `write_sent` is set by the backend the moment a write request leaves the process. It decides
    what a budget overrun means: UPSTREAM_UNAVAILABLE before it, `unknown` after it.
    """

    seconds: float
    started: float = field(default_factory=time.monotonic)
    write_sent: bool = False

    def remaining(self) -> float:
        return max(0.0, self.seconds - (time.monotonic() - self.started))


@dataclass
class ToolContext:
    config: Config
    log: JsonlLog
    budget: Budget
    backend: Any = None  # a GlpiBackend, wired in step 3.2b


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


async def _not_built(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    # Walking-skeleton stub (step 3.2a); each is replaced in step 3.3.
    return refused("INTERNAL", "this tool is not implemented yet")


def _stub(name: str) -> ToolSpec:
    return ToolSpec(
        name=name,
        kind=TOOL_KINDS[name],
        description=f"{name} (stub: not implemented yet)",
        input_schema=_object_schema(),
        handler=_not_built,
    )


REGISTRY: dict[str, ToolSpec] = {name: _stub(name) for name in TOOL_KINDS}
