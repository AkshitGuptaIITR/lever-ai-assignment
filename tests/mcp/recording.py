"""Which tools did the suite really exercise? Filled by the real-server fixtures, read by test_coverage_meta.

A call counts only when a real tool handler answered `ok`: a FakeClient, a TOOL_NOT_AVAILABLE or a
validation refusal proves nothing about the tool.
"""

from __future__ import annotations

EXERCISED: dict[str, set[str]] = {"unit": set(), "live": set()}


def record(kind: str, tool: str, env: dict) -> dict:
    if isinstance(env, dict) and env.get("status") == "ok":
        EXERCISED[kind].add(tool)
    return env


class RecordingClient:
    """Wraps a live ToolClient and records its `ok` calls."""

    def __init__(self, inner, kind: str = "live") -> None:
        self._inner, self._kind = inner, kind

    def call(self, tool: str, args: dict | None = None) -> dict:
        return record(self._kind, tool, self._inner.call(tool, args or {}))

    def __getattr__(self, name):  # list_tools, close, server_url, ...
        return getattr(self._inner, name)
