"""Reads inventory.csv (docs/contract.md section 8.1) and keeps the file's own line numbers.

Layout: line 1 `# Entity: <path>`, then optional `#` comment lines, then the header
(`Serial*,Asset name,Location,User,State*,Notes`), then data rows.
"""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass
from pathlib import Path

ENTITY_PREFIX = "# Entity:"

# Decision: header names are matched after dropping the `*` required marker, so the file may
# write `Serial*` or `Serial`. Only Serial and State are required columns (contract section 8.1).
_COLUMNS = {
    "serial": "serial",
    "asset name": "asset_name",
    "location": "location",
    "user": "user",
    "state": "state",
    "notes": "notes",
}
_REQUIRED_COLUMNS = ("serial", "state")


class CsvError(ValueError):
    """The CSV cannot be read. The CLI maps it to exit code 3 (refused at start)."""

    def __init__(self, message: str, line: int | None = None) -> None:
        super().__init__(message if line is None else f"line {line}: {message}")
        self.line = line


@dataclass(frozen=True)
class CsvRow:
    line: int  # 1-based physical line number in the file
    serial: str | None
    asset_name: str | None
    location: str | None
    user: str | None
    state: str | None
    notes: str | None


@dataclass(frozen=True)
class CsvFile:
    entity_path: str
    rows: tuple[CsvRow, ...]
    sha256: str  # of the raw bytes, so a changed file starts a new run (contract section 8.3)


def _blank(cell: str | None) -> str | None:
    # Decision: same rule as the workbook (contract section 7): strip the outer whitespace of the
    # whole cell, and a blank is None. Nothing else is normalised.
    if cell is None:
        return None
    cell = cell.strip()
    return cell or None


def parse_csv_text(raw: bytes) -> CsvFile:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CsvError(f"not valid UTF-8 ({exc.reason} at byte {exc.start})") from None
    # Decision: universal newlines by hand. The file mixes LF (lines 1-2) and CRLF (lines 3-37), and
    # str.splitlines() would also split on U+2028 and similar, which shifts the line numbers.
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines:
        raise CsvError("the file is empty")

    first = lines[0].strip()
    if not first.startswith(ENTITY_PREFIX):
        raise CsvError(f"the first line must be '{ENTITY_PREFIX} <entity path>'", 1)
    entity_path = first[len(ENTITY_PREFIX):].strip()
    if not entity_path:
        raise CsvError("the entity path on the first line is blank", 1)

    idx = 1
    while idx < len(lines) and (not lines[idx].strip() or lines[idx].lstrip().startswith("#")):
        idx += 1
    if idx >= len(lines):
        raise CsvError("no header line found")

    # csv.reader tracks the physical line number even when a quoted cell spans several lines.
    reader = csv.reader(iter(lines[idx:]))
    header_no = idx + 1
    try:
        header = next(reader)
    except StopIteration:  # pragma: no cover - guarded above
        raise CsvError("no header line found") from None
    columns: dict[str, int] = {}
    for pos, name in enumerate(header):
        key = name.strip().rstrip("*").strip().lower()
        if key in _COLUMNS and _COLUMNS[key] not in columns:
            columns[_COLUMNS[key]] = pos
    for req in _REQUIRED_COLUMNS:
        if req not in columns:
            raise CsvError(f"the header has no {req.capitalize()}* column", header_no)

    rows: list[CsvRow] = []
    last_line = header_no
    try:
        for cells in reader:
            end_line = idx + reader.line_num  # physical line the record ended on
            start_line = last_line + 1
            last_line = end_line
            if not any(c.strip() for c in cells):
                continue
            if len(cells) > len(header):
                raise CsvError(f"{len(cells)} cells but the header has {len(header)}", start_line)

            def cell(field: str) -> str | None:
                pos = columns.get(field)
                return _blank(cells[pos]) if pos is not None and pos < len(cells) else None

            rows.append(
                CsvRow(
                    line=start_line,
                    serial=cell("serial"),
                    asset_name=cell("asset_name"),
                    location=cell("location"),
                    user=cell("user"),
                    state=cell("state"),
                    notes=cell("notes"),
                )
            )
    except csv.Error as exc:
        raise CsvError(str(exc), idx + reader.line_num) from None
    # Decision: the hash (and so the run id, `b-<hash of entity id and this>`) is taken over the bytes with line
    # endings normalised to LF, the same way the lines are read above. With `core.autocrlf` on Windows the same
    # committed file is CRLF in one checkout and mixed in another; a raw-byte hash gave each checkout its own run id,
    # and a clean clone then reused the run id of the committed evidence (checklist 1.5, 2026-12-11).
    stable = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return CsvFile(entity_path=entity_path, rows=tuple(rows), sha256=hashlib.sha256(stable).hexdigest())


def read_csv(path: str | Path) -> CsvFile:
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        raise CsvError(f"cannot read {path}: {exc.strerror or exc}") from None
    return parse_csv_text(raw)
