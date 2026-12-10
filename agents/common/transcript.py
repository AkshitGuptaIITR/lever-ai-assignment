"""Append-only JSONL transcripts for agent runs (docs/phase-3-design.md section 3.7).

One line per event: {"ts", "run_id", "pid", "seq", "event", ...}. Every line is one write to an
unbuffered file, so a hard kill leaves whole lines and at most one torn last line. A resumed run
appends to the same file: the writer cuts the torn tail off first, carries `seq` on, and records
that it did so. The reader tolerates a torn last line and says so.

Secrets: every line passes through a mask that replaces any credential value with [REDACTED].
The values come from the process environment and, in-process only, from the file named by
GLPI_ENV_FILE (default ./.env). They are never printed or logged.
"""

from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

REDACTED = "[REDACTED]"

# Decision: a closed set, so the status view, the harness and the gates all read one format.
# `transcript_repair` is written by the writer itself when it cuts off a torn tail on resume.
EVENTS = frozenset(
    {
        "run_start",
        "tool_call",
        "tool_result",
        "question",
        "answer",
        "phase",
        "op_start",
        "op_result",
        "report_written",
        "run_end",
        "transcript_repair",
    }
)

_RESERVED = frozenset({"ts", "run_id", "pid", "seq", "event"})
_SECRET_KEY_RE = re.compile(r"TOKEN|PASSWORD|SECRET", re.IGNORECASE)

# Decision: ignore very short values. Masking a 2-character "secret" would mangle every line,
# and real credentials here are long random strings.
_MIN_SECRET_LEN = 6


def secret_values(env: dict[str, str] | None = None, env_file: str | os.PathLike[str] | None = None) -> list[str]:
    """Credential values visible to this process: env vars named *TOKEN*/*PASSWORD*/*SECRET*,
    plus the same keys from the env file. Returns values only; callers must never print them."""
    env = dict(os.environ) if env is None else env
    found: set[str] = {v for k, v in env.items() if _SECRET_KEY_RE.search(k) and v}
    path = Path(env_file) if env_file is not None else Path(env.get("GLPI_ENV_FILE") or ".env")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if _SECRET_KEY_RE.search(key.strip()):
            value = value.strip().strip("'\"")
            if value:
                found.add(value)
    return sorted(v for v in found if len(v) >= _MIN_SECRET_LEN)


def mask(obj: Any, secrets: Iterable[str]) -> Any:
    """Return `obj` with every secret value replaced, in strings, dict keys and nested containers."""
    secs = [s for s in secrets if s]
    if not secs:
        return obj

    def walk(x: Any) -> Any:
        if isinstance(x, str):
            for s in secs:
                x = x.replace(s, REDACTED)
            return x
        if isinstance(x, dict):
            return {walk(k): walk(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [walk(v) for v in x]
        return x

    return walk(obj)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass
class TranscriptRead:
    events: list[dict[str, Any]] = field(default_factory=list)
    dropped_tail: bool = False  # the last line was torn or malformed and was left out
    bad_lines: list[int] = field(default_factory=list)  # 1-based numbers of other malformed lines


def read_transcript(path: str | os.PathLike[str]) -> TranscriptRead:
    """Read a transcript, tolerating a torn last line (a killed writer) and reporting it."""
    try:
        data = Path(path).read_bytes()
    except FileNotFoundError:
        return TranscriptRead()
    lines = data.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    out = TranscriptRead()
    bad: list[int] = []
    last_nonblank = 0
    for no, raw in enumerate(lines, start=1):
        if not raw.strip():
            continue
        last_nonblank = no
        try:
            obj = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            bad.append(no)
            continue
        if not isinstance(obj, dict):
            bad.append(no)
            continue
        out.events.append(obj)
    if bad and bad[-1] == last_nonblank:
        out.dropped_tail = True
        bad.pop()
    out.bad_lines = bad
    return out


class TranscriptWriter:
    """Appends one masked JSON line per event. Safe to reopen after a kill."""

    def __init__(
        self,
        path: str | os.PathLike[str],
        run_id: str,
        *,
        secrets: Iterable[str] | None = None,
        pid: int | None = None,
    ) -> None:
        self.path = Path(path)
        self.run_id = run_id
        self._pid = os.getpid() if pid is None else pid
        raw = list(secret_values() if secrets is None else secrets)
        self._secrets = [s for s in raw if len(s) >= _MIN_SECRET_LEN]
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        dropped = self._cut_torn_tail()
        existing = read_transcript(self.path)
        self._seq = max((int(e.get("seq", 0)) for e in existing.events), default=0)
        self._f = open(self.path, "ab", buffering=0)
        if dropped:
            self.emit("transcript_repair", dropped_bytes=dropped)

    def _cut_torn_tail(self) -> int:
        """If the file does not end with a newline, cut back to the last full line.

        Decision: truncating beats appending after a fragment, which would glue the fragment to
        the next line and corrupt a line in the middle of the file.
        """
        try:
            data = self.path.read_bytes()
        except FileNotFoundError:
            return 0
        if not data or data.endswith(b"\n"):
            return 0
        keep = data.rfind(b"\n") + 1
        with open(self.path, "r+b") as f:
            f.truncate(keep)
        return len(data) - keep

    def emit(self, event: str, **fields: Any) -> dict[str, Any]:
        if event not in EVENTS:
            raise ValueError(f"unknown transcript event {event!r}")
        clash = _RESERVED & fields.keys()
        if clash:
            raise ValueError(f"reserved transcript field(s): {sorted(clash)}")
        with self._lock:
            self._seq += 1
            record: dict[str, Any] = {
                "ts": _utc_now(),
                "run_id": self.run_id,
                "pid": self._pid,
                "seq": self._seq,
                "event": event,
                **fields,
            }
            record = mask(record, self._secrets)
            text = json.dumps(record, ensure_ascii=False, separators=(",", ":"), default=str)
            # Second pass on the serialised text catches a secret that only appears after
            # JSON escaping or after default=str turned an object into a string.
            for s in self._secrets:
                text = text.replace(s, REDACTED).replace(json.dumps(s)[1:-1], REDACTED)
            # One write per line on an unbuffered file: a kill leaves whole lines plus at most one torn tail.
            self._f.write(text.encode("utf-8") + b"\n")
            return record

    def close(self) -> None:
        with self._lock:
            if not self._f.closed:
                self._f.close()

    def __enter__(self) -> "TranscriptWriter":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
