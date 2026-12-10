"""The audit report (docs/contract.md section 8.3): built from a fresh scoped readback, never from the checkpoint.

Each update op: its target value against GLPI's actual value. Each ticket op: its RECONKEY marker found
exactly once, and its item-set marker present in the ticket or one of its followups.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agents.common.jsonio import atomic_write_json, atomic_write_text

from .planner import Computer

FIELDS = ("states_id", "locations_id", "users_id")


def build_audit(
    *,
    run_id: str,
    entity_path: str,
    phase: str,
    ops: list[dict[str, Any]],
    op_status: dict[str, str],
    computers: list[Computer],
    tickets: list[dict[str, Any]],
    writes: int,
    op_written: dict[str, bool | None] | None = None,
) -> dict[str, Any]:
    by_id = {c.id: c for c in computers}
    rows: list[dict[str, Any]] = []
    for op in ops:
        row: dict[str, Any] = {"op_id": op["op_id"], "kind": op["kind"], "status": op_status.get(op["op_id"], "pending")}
        w = (op_written or {}).get(op["op_id"])
        if w is not None:
            row["written"] = w  # a CONFLICT: True = GLPI holds the record but the readback disagreed
        if op["kind"] == "update_computer":
            c = by_id.get(op["computer_id"])
            actual = {f: getattr(c, f) for f in op["target"]} if c else None
            row.update({"computer_id": op["computer_id"], "target": op["target"], "actual": actual,
                        "match": actual == op["target"]})
        else:
            hits = [t for t in tickets if op["marker"] in t["keys"]]
            carrying = [t for t in hits if op["items_marker"] in t["item_markers"]]
            # Decision: the items marker must be in the ticket EXACTLY once (body or one followup). Twice means a
            # followup was created twice for the same item set, which a presence flag would call a match.
            times = sum(t.get("item_marker_counts", {}).get(op["items_marker"], 1 if op["items_marker"] in t["item_markers"] else 0)
                        for t in hits)
            row.update({"marker": op["marker"], "items_marker": op["items_marker"],
                        "tickets_with_marker": len(hits), "ticket_ids": [t["id"] for t in hits],
                        "items_marker_present": bool(carrying), "items_marker_count": times,
                        "match": len(hits) == 1 and times == 1})
        rows.append(row)
    # Decision: an op GLPI committed (details.written true) whose readback disagreed is counted on its own, so a
    # run that ends `done` with exit 0 still says it plainly (Lead decision, contract 4.3 / 9.1).
    wrong = [r for r in rows if r.get("written") is True]
    return {
        "run_id": run_id,
        "entity_path": entity_path,
        "phase": phase,
        "writes": writes,
        "ops": rows,
        "all_match": all(r["match"] for r in rows),
        "written_not_matching": len(wrong),
        "written_not_matching_computers": [r["computer_id"] for r in wrong if "computer_id" in r],
    }


def written_not_matching_line(audit: dict[str, Any]) -> str | None:
    """The one plain sentence for the console and the .md, or None when every written op matches."""
    n = audit.get("written_not_matching", 0)
    if not n:
        return None
    comps = audit.get("written_not_matching_computers") or []
    where = f" (computer {', '.join(str(c) for c in comps)})" if comps else ""
    return f"{n} op{'s' if n != 1 else ''} written but not matching the plan{where}: see the audit"


def render_markdown(audit: dict[str, Any]) -> str:
    bad = [r for r in audit["ops"] if not r["match"]]
    lines = [
        f"# Agent B audit {audit['run_id']}",
        "",
        f"- entity: {audit['entity_path']}",
        f"- phase: {audit['phase']}",
        f"- writes this run (forwarded to GLPI): {audit['writes']}",
        f"- ops: {len(audit['ops'])}, matching GLPI: {len(audit['ops']) - len(bad)}, not matching: {len(bad)}",
    ]
    warn = written_not_matching_line(audit)
    if warn:
        lines += ["", f"**WARNING: {warn}.** GLPI holds these records but their values differ from the plan; nothing was retried."]
    lines += [
        "",
        "| op | status | match | detail |",
        "|---|---|---|---|",
    ]
    for r in audit["ops"]:
        if r["kind"] == "update_computer":
            detail = f"target {json.dumps(r['target'], sort_keys=True)} actual {json.dumps(r['actual'], sort_keys=True)}"
        else:
            detail = (f"{r['tickets_with_marker']} ticket(s) with the marker, items marker present {r['items_marker_count']} time(s) "
                      f"(must be exactly 1)")
        status = r["status"] if "written" not in r else f"{r['status']} (written: {str(r['written']).lower()})"
        lines.append(f"| {r['op_id']} | {status} | {r['match']} | {detail} |")
    return "\n".join(lines) + "\n"


def write_reports(reports_dir: Path, audit: dict[str, Any]) -> tuple[Path, Path]:
    d = Path(reports_dir) / "agent-b"
    jp, mp = d / f"{audit['run_id']}.json", d / f"{audit['run_id']}.md"
    atomic_write_json(jp, audit)
    atomic_write_text(mp, render_markdown(audit))
    return jp, mp


def declined_report(*, run_id: str, entity_path: str, ops: list[dict[str, Any]], writes: int) -> dict[str, Any]:
    """A declined run wrote nothing; its report says so and carries the plan's size, with no readback."""
    return {
        "run_id": run_id,
        "entity_path": entity_path,
        "phase": "declined",
        "writes": writes,
        "ops": [],
        "planned_update_ops": sum(1 for o in ops if o["kind"] == "update_computer"),
        "planned_ticket_ops": sum(1 for o in ops if o["kind"] == "ticket"),
        "all_match": True,
    }
