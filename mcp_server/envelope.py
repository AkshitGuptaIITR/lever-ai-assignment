"""Result envelope builders (contract section 3). Every tool returns exactly one of these."""

from __future__ import annotations

import json
from typing import Any

REFUSAL_CODES = frozenset(
    {
        "OUT_OF_SCOPE",
        "MISSING_REQUIRED_FIELD",
        "INVALID_VALUE",
        "NOT_FOUND",
        "AMBIGUOUS",
        "CONFLICT",
        "GLPI_RIGHT_MISSING",
        "UPSTREAM_UNAVAILABLE",
        "SESSION_FAILED",
        "TOOL_NOT_AVAILABLE",
        "INTERNAL",
    }
)

Envelope = dict[str, Any]


def ok(result: Any = None, *, readback: dict[str, Any] | None = None) -> Envelope:
    env: Envelope = {"status": "ok", "result": {} if result is None else result}
    if readback is not None:
        env["readback"] = readback
    return env


def refused(
    code: str,
    reason: str,
    resolve_hint: str | None = None,
    details: dict[str, Any] | None = None,
) -> Envelope:
    if code not in REFUSAL_CODES:
        # A typo in a code would silently break every agent that branches on it.
        raise ValueError(f"unknown refusal code {code!r}")
    return {
        "status": "refused",
        "code": code,
        "reason": reason,
        "resolve_hint": resolve_hint or "",
        "details": details or {},
    }


def unknown(reason: str, glpi_id: int | None = None, *, safe_to_retry: bool = True) -> Envelope:
    return {"status": "unknown", "reason": reason, "glpi_id": glpi_id, "safe_to_retry": safe_to_retry}


def to_json(env: Envelope) -> str:
    return json.dumps(env, ensure_ascii=False, sort_keys=True, default=str)
