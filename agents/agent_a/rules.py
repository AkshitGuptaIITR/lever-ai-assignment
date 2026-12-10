"""Contract section 7, steps 1-2: the checks that need no GLPI (pure, offline).

1. Required fields: a blank required cell is reported first, before anything else about the row.
2. Duplicate keys inside one sheet: a later row that repeats an earlier row is skipped as a
   duplicate; rows with the same key that disagree are all skipped as AMBIGUOUS.

Steps 3-7 need the MCP tools and live in runner.py. A row that no rule here skips is not in the
result, which means "go on to step 3".
"""

from __future__ import annotations

from dataclasses import dataclass, field

from agents.agent_a.workbook import Row, Sheet, Workbook

# Decision: the natural key of each sheet (contract section 6), by column name. Parent location and
# parent category are part of the key, because "Server Room under Floor 5 Lab" is not "Server Room".
# Matching is exact (case-sensitive, no trimming beyond the cell's outer whitespace), as everywhere.
KEY_COLUMNS: dict[str, tuple[str, ...]] = {
    "Entities": ("Parent path", "Name"),
    "Locations": ("Entity path", "Parent location", "Name"),
    "Groups": ("Entity path", "Name"),
    "Users": ("Login",),
    "Suppliers": ("Entity path", "Name"),
    "Categories": ("Entity path", "Parent category", "Name"),
}

MISSING_REQUIRED_FIELD = "MISSING_REQUIRED_FIELD"
AMBIGUOUS = "AMBIGUOUS"
# Decision: contract section 7 step 2 (v3 amendment, approved by the Lead): a repeated row gets
# this agent-side code, which no tool returns and which is not in the section 3 tool-code table.
# It stays apart from AMBIGUOUS, which means "I cannot tell which row is right".
DUPLICATE_ROW = "DUPLICATE_ROW"


@dataclass
class Skip:
    """Why a row stops at an offline rule. Same fields as a refused envelope, plus notes."""

    code: str
    reason: str
    resolve_hint: str
    details: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def key_of(row: Row) -> tuple[str | None, ...] | None:
    """The row's key, or None when a required key column is blank (so it has no usable key)."""
    cols = KEY_COLUMNS[row.sheet]
    if any(c in row.required and row.cells[c] is None for c in cols):
        return None
    return tuple(row.cells[c] for c in cols)


def display_key(row: Row) -> str | None:
    """A readable key for reports: the login for Users, otherwise `entity | [parent > ]name`."""
    c = row.cells
    if row.sheet == "Users":
        return c["Login"]
    if row.sheet == "Entities":
        if c["Name"] is None:
            return None
        return f"{c['Parent path']} > {c['Name']}" if c["Parent path"] else c["Name"]
    if c["Name"] is None:
        return None
    parent = c.get("Parent location") or c.get("Parent category")
    name = f"{parent} > {c['Name']}" if parent else c["Name"]
    return f"{c['Entity path']} | {name}" if c["Entity path"] else name


def check_required(row: Row) -> Skip | None:
    """Step 1."""
    missing = row.blank_required()
    if not missing:
        return None
    names = ", ".join(missing)
    return Skip(
        code=MISSING_REQUIRED_FIELD,
        reason=f"Required field(s) blank in {row.sheet} row {row.row_no}: {names}.",
        resolve_hint=(
            f"Fill in {names} in {row.sheet} row {row.row_no}. A blank is never filled from another "
            "row, a default or a guess."
        ),
        details={"fields": missing},
    )


def _differs(a: Row, b: Row) -> list[str]:
    return [col for col in a.cells if a.cells[col] != b.cells[col]]


def _is_repeat_of(later: Row, earlier: Row) -> bool:
    """Every non-blank cell of `later` equals the same cell of `earlier` (identical, or a subset)."""
    return all(v is None or v == earlier.cells[c] for c, v in later.cells.items())


def check_sheet(sheet: Sheet) -> dict[int, Skip]:
    """Steps 1 and 2 for every row of one sheet: {row_no: Skip} for the rows they stop."""
    out: dict[int, Skip] = {}
    by_key: dict[tuple[str | None, ...], list[Row]] = {}
    failed_step1: list[Row] = []

    for row in sheet.rows:
        skip = check_required(row)
        if skip is not None:
            out[row.row_no] = skip
            failed_step1.append(row)
            continue
        key = key_of(row)
        if key is not None:
            by_key.setdefault(key, []).append(row)

    for rows in by_key.values():
        if len(rows) < 2:
            continue
        first = rows[0]
        if all(_is_repeat_of(r, first) for r in rows[1:]):
            for r in rows[1:]:
                out[r.row_no] = Skip(
                    code=DUPLICATE_ROW,
                    reason=f"duplicate of row {first.row_no}",
                    resolve_hint=f"Delete {r.sheet} row {r.row_no}; row {first.row_no} is the one that is processed.",
                    details={"duplicate_of": first.row_no},
                )
            continue
        numbers = [r.row_no for r in rows]
        # Decision (contract section 7 step 2, confirmed by the Lead): one conflicting pair makes the whole group ambiguous, including a row that
        # would have been a plain repeat, because the agent cannot say which record is meant. A
        # later row that only adds information (the earlier row is a subset of it) is the same:
        # merging two rows would fill a blank from a nearby row.
        for r in rows:
            others = [o for o in rows if o is not r]
            cols = sorted({c for o in others for c in _differs(r, o)}, key=list(r.cells).index)
            out[r.row_no] = Skip(
                code=AMBIGUOUS,
                reason=(
                    f"{r.sheet} rows {', '.join(map(str, numbers))} have the same key "
                    f"{display_key(r)!r} but differ in: {', '.join(cols)}."
                ),
                resolve_hint=(
                    f"Keep one of {r.sheet} rows {', '.join(map(str, numbers))} and delete the others, "
                    "or correct the cells that differ so the rows agree."
                ),
                details={"rows": numbers, "differing_columns": cols},
            )

    # A row stopped by step 1 stays "missing field" (reported first), but a shared key is worth a note.
    for row in failed_step1:
        key = key_of(row)
        if key is None:
            continue
        twins = [o.row_no for o in sheet.rows if o is not row and key_of(o) == key]
        if twins:
            out[row.row_no].notes.append(
                f"Same key as {row.sheet} row(s) {', '.join(map(str, twins))}; fixing the blank would make it a duplicate or a conflict."
            )
    return out


def check_workbook(wb: Workbook) -> dict[tuple[str, int], Skip]:
    """Steps 1 and 2 for the whole workbook, keyed by (sheet, row_no)."""
    return {(name, no): s for name, sheet in wb.sheets.items() for no, s in check_sheet(sheet).items()}
