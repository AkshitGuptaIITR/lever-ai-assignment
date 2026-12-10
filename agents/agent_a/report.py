"""Agent A's report: reports/agent-a/<run_id>.json and .md (contract section 7).

One entry per workbook row, in workbook order, plus the run's `writes`. Pure formatting: the
runner decides every status; this module only checks that the status is one of the four.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agents.common import jsonio

STATUSES = ("created", "matched_existing", "skipped_with_reason", "unknown")


@dataclass
class RowResult:
    sheet: str
    row: int
    key: str | None
    status: str
    code: str | None = None
    reason: str | None = None
    resolve_hint: str | None = None
    glpi_id: int | None = None
    notes: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"unknown row status {self.status!r}")


def new_run_id(now: datetime | None = None) -> str:
    """`a-<UTC yyyymmddThhmmssZ>` (contract section 7)."""
    return "a-" + (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")


def build_report(
    *,
    run_id: str,
    entity: str,
    workbook: str,
    workbook_sha256: str,
    rows: list[RowResult],
    writes: int | None,
    started_at: str,
    finished_at: str,
    exit_code: int | None = None,
    complete: bool = True,
) -> dict[str, Any]:
    """The report as a JSON-ready dict. `rows` must already be in workbook order."""
    counts = Counter(r.status for r in rows)
    by_sheet: dict[str, Counter] = {}
    for r in rows:
        by_sheet.setdefault(r.sheet, Counter())[r.status] += 1
    return {
        "run_id": run_id,
        "agent": "agent_a",
        "entity": entity,
        "workbook": workbook,
        "workbook_sha256": workbook_sha256,
        "started_at": started_at,
        "finished_at": finished_at,
        "exit_code": exit_code,
        # False when the run aborted: `rows` then holds only the rows decided before it stopped.
        "complete": complete,
        # None means the run could not read session_info.writes at one end; never a guessed 0.
        "writes": writes,
        "counts": {s: counts.get(s, 0) for s in STATUSES} | {"rows": len(rows)},
        "counts_by_sheet": {sh: {s: c.get(s, 0) for s in STATUSES} for sh, c in by_sheet.items()},
        "rows": [asdict(r) for r in rows],
    }


def _cell(text: object) -> str:
    return str(text if text is not None else "").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def render_markdown(report: dict[str, Any]) -> str:
    c = report["counts"]
    lines = [
        f"# Agent A report {report['run_id']}",
        "",
        f"- Entity: `{report['entity']}`",
        f"- Workbook: `{report['workbook']}` (sha256 `{report['workbook_sha256']}`)",
        f"- Started {report['started_at']}, finished {report['finished_at']}",
        f"- Writes forwarded to GLPI: {report['writes'] if report['writes'] is not None else 'not measured'}",
        f"- Exit code: {report['exit_code'] if report['exit_code'] is not None else 'not recorded'}",
        "",
        *(["**INCOMPLETE: the run aborted; only the rows decided before it stopped are listed.**", ""] if not report.get("complete", True) else []),
        f"**{c['rows']} rows:** {c['created']} created, {c['matched_existing']} matched existing, "
        f"{c['skipped_with_reason']} skipped with reason, {c['unknown']} unknown.",
        "",
    ]
    by_sheet: dict[str, list[dict[str, Any]]] = {}
    for r in report["rows"]:
        by_sheet.setdefault(r["sheet"], []).append(r)
    for sheet, rows in by_sheet.items():
        lines += [f"## {sheet}", "", "| Row | Key | Status | Code | Detail |", "|---|---|---|---|---|"]
        for r in rows:
            detail = [r["reason"] or ""]
            if r["resolve_hint"]:
                detail.append(f"To resolve: {r['resolve_hint']}")
            if r["glpi_id"] is not None:
                detail.append(f"GLPI id {r['glpi_id']}")
            detail += [f"Note: {n}" for n in r["notes"]]
            lines.append(
                f"| {r['row']} | {_cell(r['key'])} | {r['status']} | {_cell(r['code'])} | "
                f"{_cell(' '.join(d for d in detail if d))} |"
            )
        lines.append("")
    return "\n".join(lines)


def write_report(report: dict[str, Any], out_dir: str | Path = "reports/agent-a") -> tuple[Path, Path]:
    """Write <run_id>.json and <run_id>.md atomically; returns both paths."""
    d = Path(out_dir)
    json_path = d / f"{report['run_id']}.json"
    md_path = d / f"{report['run_id']}.md"
    jsonio.atomic_write_json(json_path, report)
    jsonio.atomic_write_text(md_path, render_markdown(report) + "\n")
    return json_path, md_path
