"""Canonical JSON, SHA-256 and atomic file writes (shared by Agent A and Agent B).

The canonical form is fixed by docs/contract.md section 8.2: sorted keys, separators "," and
":", UTF-8. Agent B hashes its plan with it, so any change here changes every plan hash.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any


def canonical_json(obj: Any) -> str:
    # Decision: ensure_ascii=False, because the contract says "UTF-8", not "ASCII-escaped".
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_bytes(obj: Any) -> bytes:
    return canonical_json(obj).encode("utf-8")


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def sha256_of_json(obj: Any) -> str:
    return sha256_hex(canonical_bytes(obj))


def sha256_file(path: str | os.PathLike[str]) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write_bytes(path: str | os.PathLike[str], data: bytes) -> None:
    """Write `data` so a reader (or a kill) sees the old file or the new one, never half of it.

    Temp file in the same folder, flush, fsync, then os.replace.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        _replace_with_retry(tmp_name, target)
    except BaseException:
        # BaseException on purpose: a SimulatedKill in a test must not leave temp files behind.
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass
        raise


def atomic_write_text(path: str | os.PathLike[str], text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def atomic_write_json(path: str | os.PathLike[str], obj: Any, *, indent: int | None = 2) -> None:
    # Serialise first: if the object is not JSON-serialisable, the target is never touched.
    # Not canonical_json: a checkpoint is read by people, so it is indented and still key-sorted.
    text = json.dumps(obj, sort_keys=True, indent=indent, ensure_ascii=False) + "\n"
    atomic_write_text(path, text)


def _replace_with_retry(src: str, dst: Path) -> None:
    # Decision: on Windows os.replace raises PermissionError while another process (a status
    # view, an antivirus scan) has the target open. Retrying briefly is enough; a permanent
    # failure still surfaces after the last attempt.
    for attempt in range(5):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05 * (attempt + 1))
