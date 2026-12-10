"""Load workbook.xlsx into plain rows (docs/phase-3-design.md section 3.4, contract section 7).

Pure and offline. A cell is a string or None: after stripping the outer whitespace of the whole
cell, a blank is None. Nothing else is normalised, and a value never comes from another row.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl

# Contract section 7: parents first inside Locations and Categories (the runner orders those).
SHEET_ORDER = ("Entities", "Locations", "Groups", "Users", "Suppliers", "Categories")

# Decision: the columns each sheet must have, from docs/findings.md "Agent A". Which of them are
# required comes from the `*` in the header, never from this table, so the workbook stays the
# single source of truth for "required".
EXPECTED_COLUMNS: dict[str, tuple[str, ...]] = {
    "Entities": ("Name", "Parent path", "Comment"),
    "Locations": ("Entity path", "Name", "Parent location", "Visible to child entities"),
    "Groups": ("Entity path", "Name", "Visible to child entities"),
    "Users": ("Login", "First name", "Last name", "Email", "Entity path", "Profile", "Visible to child entities"),
    "Suppliers": ("Entity path", "Name", "Type", "Phone"),
    "Categories": ("Entity path", "Name", "Parent category"),
}


class WorkbookError(Exception):
    """The workbook cannot be read as specified. The CLI maps this to exit code 3."""


@dataclass
class Row:
    sheet: str
    row_no: int  # the row number as Excel shows it (header is row 1)
    cells: dict[str, str | None]  # keyed by column name without the `*`
    required: frozenset[str]  # names of the columns marked `*`

    def blank_required(self) -> list[str]:
        """Required columns that are blank, in sheet column order."""
        return [c for c in self.cells if c in self.required and self.cells[c] is None]


@dataclass
class Sheet:
    name: str
    columns: list[str]
    required: frozenset[str]
    rows: list[Row] = field(default_factory=list)


@dataclass
class Workbook:
    path: Path
    sha256: str
    sheets: dict[str, Sheet]  # in SHEET_ORDER


def clean_cell(value: Any) -> str | None:
    """A cell as the string it holds, or None when it is blank. Never invents a value."""
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
    elif isinstance(value, bool):
        text = str(value)
    elif isinstance(value, float) and value.is_integer():
        # Decision: Excel stores whole numbers as floats; 12.0 and 12 are the same cell.
        text = str(int(value))
    elif isinstance(value, (datetime, date)):
        text = value.isoformat()
    else:
        text = str(value).strip()
    # Decision: a blank is None and nothing else is: a cell holding 0 or "none" stays a value.
    return text or None


def _header(raw: tuple[Any, ...], sheet: str) -> tuple[list[str], frozenset[str]]:
    names: list[str] = []
    required: set[str] = set()
    for cell in raw:
        text = clean_cell(cell)
        if text is None:
            raise WorkbookError(f"sheet {sheet!r}: the header row has an empty cell")
        name = text
        if name.endswith("*"):
            name = name[:-1].strip()
            required.add(name)
        if name in names:
            raise WorkbookError(f"sheet {sheet!r}: duplicate column {name!r}")
        names.append(name)
    missing = [c for c in EXPECTED_COLUMNS[sheet] if c not in names]
    if missing:
        raise WorkbookError(f"sheet {sheet!r}: missing column(s) {missing}")
    return names, frozenset(required)


def load_workbook(path: str | Path) -> Workbook:
    p = Path(path)
    try:
        data = p.read_bytes()
        wb = openpyxl.load_workbook(p, data_only=True)
    except Exception as exc:  # OSError, InvalidFileException, zipfile.BadZipFile, ...: all mean "unreadable input"
        raise WorkbookError(f"cannot read workbook {str(p)!r}: {type(exc).__name__}: {exc}") from exc

    sheets: dict[str, Sheet] = {}
    for name in SHEET_ORDER:
        if name not in wb.sheetnames:
            raise WorkbookError(f"sheet {name!r} not found; the workbook has {wb.sheetnames}")
        ws = wb[name]
        rows_iter = ws.iter_rows()
        try:
            header_cells = next(rows_iter)
        except StopIteration:
            raise WorkbookError(f"sheet {name!r} is empty") from None
        columns, required = _header(tuple(c.value for c in header_cells), name)
        sheet = Sheet(name=name, columns=columns, required=required)
        for cells in rows_iter:
            values = [clean_cell(c.value) for c in cells[: len(columns)]]
            values += [None] * (len(columns) - len(values))
            if all(v is None for v in values):
                continue  # a fully blank row is not a record
            sheet.rows.append(Row(name, cells[0].row, dict(zip(columns, values)), required))
        sheets[name] = sheet
    return Workbook(path=p, sha256=hashlib.sha256(data).hexdigest(), sheets=sheets)
