"""The single human question (docs/contract.md section 8.2): render the whole plan, ask once.

Anything but "yes" means declined. The answer comes from stdin, or from --answer in harness runs.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable, TextIO

QUESTION = "Apply this plan? [yes/no]"

_KIND_HELP = {
    "asset_name_mismatch": "asset name differs (never renamed)",
    "duplicate_serial": "serial is not unique, so no record can be proven",
    "missing_required_field": "required field is blank, row skipped",
    "out_of_scope_value": "value is outside this entity",
    "unknown_serial": "no computer has this serial (nothing is created)",
    "unmapped_state": "CSV state has no GLPI state",
    "unresolved_value": "value could not be resolved or proven in scope",
}


def _fields_text(changes: dict[str, dict[str, str]], skip: tuple[str, ...] = ()) -> str:
    label = {"states_id": "state", "locations_id": "location", "users_id": "user"}
    return "; ".join(f"{label[f]}: {c['from']} -> {c['to']}" for f, c in changes.items() if f not in skip)


def render_plan(
    *,
    run_id: str,
    entity_path: str,
    plan_sha256: str,
    ops: list[dict[str, Any]],
    report: dict[str, Any],
) -> str:
    updates = [o for o in ops if o["kind"] == "update_computer"]
    tickets = [o for o in ops if o["kind"] == "ticket"]
    downgrades = [o for o in updates if o.get("downgrade")]
    # Downgrades (D2) are listed separately, and only their state change is shown there.
    other = [(o, _fields_text(o["changes"], skip=("states_id",) if o.get("downgrade") else ())) for o in updates]
    listed = [(o, text) for o, text in other if text]
    skipped = report.get("skipped", [])
    out: list[str] = [
        f"Plan for {entity_path}",
        f"run {run_id}, plan {plan_sha256[:12]}",
        "",
        f"COMPUTER UPDATES: {len(updates)} computers, {sum(len(o['target']) for o in updates)} fields",
        # Decision: the header counts every computer that will be written, so the rows below must be explained: those
        # listed here, and the state downgrades, which are counted above but listed in their own section.
        f"  {len(listed)} listed here; {len(downgrades)} state downgrades are counted above but listed in the next "
        f"section (a computer with a downgrade and another change appears in both)",
        f"SKIPPED ROWS: {len(skipped)} CSV rows get no update (blank required field, duplicate or unknown serial); "
        f"each is in a discrepancy ticket below",
    ]
    for o, text in listed:
        out.append(f"  {o['computer']} ({o['serial']}, CSV line {o['csv_lines'][0]}): {text}")
    out += ["", f"STATE DOWNGRADES (Certified -> other): {len(downgrades)}"]
    for o in downgrades:
        s = o["changes"]["states_id"]
        out.append(f"  {o['computer']} ({o['serial']}, CSV line {o['csv_lines'][0]}): {s['from']} -> {s['to']}")

    out += ["", f"DISCREPANCY TICKETS: {len(tickets)} (one per kind; an existing ticket gets one followup only if its items changed)"]
    for t in tickets:
        out.append(f"  {t['ticket_kind']}: {len(t['items'])} item(s), {_KIND_HELP.get(t['ticket_kind'], '')}")
        for item in t["items"]:
            out.append(f"    - {item['line']}")

    notes = report.get("notes", [])
    if notes:
        out += ["", f"NOT CHANGED, FOR YOUR INFORMATION: {len(notes)}"]
        for n in notes:
            out.append(f"  CSV line {n['line']}, {n['serial']}: {n['field']} blank in CSV, GLPI keeps '{n['glpi']}'")
    out += ["", QUESTION]
    return "\n".join(out)


def normalise_answer(raw: str | None) -> str:
    # Decision: only an exact "yes" (any case, outer whitespace ignored) approves. EOF, "y", "ok",
    # or anything else declines, so a mistyped answer can never write to GLPI.
    return "yes" if (raw or "").strip().lower() == "yes" else "no"


def ask(
    text: str,
    *,
    answer_flag: str | None = None,
    stdin: TextIO | Iterable[str] | None = None,
    stdout: TextIO | None = None,
    print_fn: Callable[[str], None] | None = None,
) -> tuple[str, str, str | None]:
    """Print the question and return (answer, source, raw). `answer` is 'yes' or 'no'.

    The question is printed even when the flag answers it, so the run log shows what was approved.
    """
    emit = print_fn or (lambda s: print(s, file=stdout, flush=True))
    emit(text)
    if answer_flag is not None:
        return normalise_answer(answer_flag), "flag", answer_flag
    raw: str | None
    if stdin is None:
        import sys

        stdin = sys.stdin
    readline = getattr(stdin, "readline", None)
    raw = readline() if readline else next(iter(stdin), "")
    if raw == "":
        raw = None  # EOF: nobody answered
    return normalise_answer(raw), "stdin", raw.strip() if raw else raw


def question_already_recorded(events: Iterable[dict[str, Any]], plan_sha256: str) -> bool:
    """True if the transcript already holds the question for this plan (a kill before the answer was stored).

    The plan is then presented again, but the transcript keeps exactly one `question` event per run.
    """
    return any(e.get("event") == "question" and e.get("plan_sha256") == plan_sha256 for e in events)
