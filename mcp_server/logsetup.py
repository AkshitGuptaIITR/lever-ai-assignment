"""The server's JSONL log (design section 3.7). Masked; never holds headers, bodies or tokens."""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

# Decision: reuse the Lead's masking rather than keep a second copy, so a transcript and a server
# log can never disagree about how a secret is replaced.
from agents.common.transcript import mask

REDACTED = "[REDACTED]"
EVENTS = frozenset({"startup", "http", "write_forwarded", "reinit", "tool", "error", "shutdown"})


def default_log_path(role: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return Path("logs") / "mcp" / f"{role}-{stamp}-{os.getpid()}.jsonl"


class JsonlLog:
    def __init__(self, path: Path, secrets: Iterable[str]) -> None:
        self.path = path
        # Decision: the caller names the secrets to mask (Credentials.secrets(): its own app token and its own
        # role's token). This module never looks at the environment or the env file, so a server for one role
        # never loads the other role's token (contract section 2).
        self._secrets = list(secrets)
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        # Unbuffered, one write per line: a kill leaves whole lines and at most one torn tail.
        self._f = open(path, "ab", buffering=0)

    def emit(self, event: str, **fields: Any) -> None:
        if event not in EVENTS:
            raise ValueError(f"unknown server log event {event!r}")
        ts = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        record = mask({"ts": ts, "pid": os.getpid(), "event": event, **fields}, self._secrets)
        text = json.dumps(record, ensure_ascii=False, separators=(",", ":"), default=str)
        for s in self._secrets:  # second pass: a value that only appears after JSON escaping
            text = text.replace(s, REDACTED).replace(json.dumps(s)[1:-1], REDACTED)
        with self._lock:
            if not self._f.closed:
                self._f.write(text.encode("utf-8") + b"\n")

    def close(self) -> None:
        with self._lock:
            if not self._f.closed:
                self._f.close()
