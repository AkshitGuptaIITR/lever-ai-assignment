"""FakeClient: the one source of envelope shapes for the agents' tests (contract section 9).

It has the ToolClient interface, keeps a call log, and answers from `handlers`:
  handlers = {"session_info": {...envelope...},          # a fixed envelope
              "ensure_user": lambda args: ok({...}),      # a function of the arguments
              "list_users": [env1, env2]}                 # a sequence: answers in order, the last repeats
A tool with no handler answers TOOL_NOT_AVAILABLE, like a server whose role map lacks it.
A handler may raise (for example a simulated kill); the exception passes through untouched.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Callable, Iterable, Union

from mcp_server.envelope import REFUSAL_CODES, Envelope, ok, refused, unknown

__all__ = ["FakeClient", "ok", "refused", "unknown", "fixture", "FIXTURE_DIR", "check_envelope"]

FIXTURE_DIR = Path(__file__).parent / "fixtures"
Handler = Union[Envelope, Callable[[dict], Envelope], list]


def check_envelope(env: Any, who: str = "handler") -> Envelope:
    """A fixture that is not a contract section 3 envelope fails here, in the test, not in the agent."""
    if not isinstance(env, dict) or env.get("status") not in ("ok", "refused", "unknown"):
        raise ValueError(f"{who} did not return a result envelope: {str(env)[:120]}")
    if env["status"] == "refused" and not {"code", "reason", "resolve_hint", "details"} <= env.keys():
        raise ValueError(f"{who}: a refusal needs code, reason, resolve_hint and details")
    if env["status"] == "refused" and env["code"] not in REFUSAL_CODES:
        # Agents A and B branch on the code, so a typo in a fixture must fail here, in the test.
        raise ValueError(f"{who}: {env['code']!r} is not a refusal code of contract section 3")
    if env["status"] == "unknown" and not {"reason", "glpi_id", "safe_to_retry"} <= env.keys():
        raise ValueError(f"{who}: an unknown envelope needs reason, glpi_id and safe_to_retry")
    if env["status"] == "ok" and "result" not in env:
        raise ValueError(f"{who}: an ok envelope needs a result")
    return env


def fixture(tool: str, variant: str = "ok") -> Envelope:
    """A recorded-shape envelope for `tool` (mcp_server/testing/fixtures/<tool>.json)."""
    data = json.loads((FIXTURE_DIR / f"{tool}.json").read_text(encoding="utf-8"))
    return check_envelope(copy.deepcopy(data[variant]), f"fixture {tool}/{variant}")


class FakeClient:
    def __init__(self, handlers: dict[str, Handler] | None = None, *, tools: Iterable[str] | None = None) -> None:
        self.handlers: dict[str, Handler] = dict(handlers or {})
        self._tools = sorted(tools) if tools is not None else sorted(self.handlers)
        self.calls: list[tuple[str, dict]] = []
        self.closed = False
        self.server_url: str | None = None  # a fake has no server (contract section 9)

    def list_tools(self) -> list[str]:
        return list(self._tools)

    def call(self, tool: str, args: dict | None = None) -> dict:
        args = copy.deepcopy(args or {})
        self.calls.append((tool, args))
        handler = self.handlers.get(tool)
        if handler is None:
            return refused("TOOL_NOT_AVAILABLE", f"tool {tool!r} is not available to this role", "use a tool from the role's list")
        if isinstance(handler, list):
            handler = handler.pop(0) if len(handler) > 1 else handler[0]
        env = handler(args) if callable(handler) else copy.deepcopy(handler)
        return check_envelope(env, f"handler for {tool}")

    def calls_to(self, tool: str) -> list[dict]:
        return [a for t, a in self.calls if t == tool]

    def close(self) -> None:
        self.closed = True
