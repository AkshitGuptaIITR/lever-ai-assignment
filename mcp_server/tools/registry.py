"""The registry of every tool the server can ever offer.

Which of these a process actually lists is decided by roles.ROLE_TOOLS (fail closed), not here.
A tool whose module is not written yet is a stub that refuses with INTERNAL.
"""

from __future__ import annotations

from typing import Any

from mcp_server.envelope import Envelope, refused
from mcp_server.roles import TOOL_KINDS
from mcp_server.tools.spec import ToolContext, ToolSpec, _object_schema

__all__ = ["REGISTRY", "ToolContext", "ToolSpec", "_object_schema"]


async def _not_built(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    return refused("INTERNAL", "this tool is not implemented yet")


def _stub(name: str) -> ToolSpec:
    return ToolSpec(
        name=name,
        kind=TOOL_KINDS[name],
        description=f"{name} (stub: not implemented yet)",
        input_schema=_object_schema(),
        handler=_not_built,
    )


def _build() -> dict[str, ToolSpec]:
    registry = {name: _stub(name) for name in TOOL_KINDS}
    from mcp_server.tools import inventory, onboarding, session, tickets

    for module in (session, onboarding, inventory, tickets):
        for spec in module.SPECS:
            if spec.kind != TOOL_KINDS[spec.name]:
                raise RuntimeError(f"{spec.name}: kind {spec.kind!r} disagrees with roles.TOOL_KINDS")
            registry[spec.name] = spec
    return registry


REGISTRY: dict[str, ToolSpec] = _build()
