"""Agent A's run: contract section 7 steps 3-7 on top of rules.py (steps 1-2), through ToolClient only.

Tool arguments and result keys follow contract section 5.5 (confirmed by the MCP teammate) and
the fixtures in mcp_server/testing/fixtures; the helpers marked "contract 5.5" are the only places
that know those shapes.

Deterministic, no LLM (decision U1). A row is decided by the first step that stops it.
"""

from __future__ import annotations

import difflib
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from agents.agent_a import report as rep
from agents.agent_a.rules import check_workbook, display_key
from agents.agent_a.workbook import Row, Workbook, WorkbookError, load_workbook
from agents.common.transcript import TranscriptWriter

AGENT = "agent-a"
ROLE = "onboarding"
DEFAULT_ENTITY = "Root > Acme"
# Contract section 9.1: 0 done, 1 internal, 3 refused at start, 4 an `unknown` or transient row remains (2 is Agent B's).
EXIT_DONE, EXIT_INTERNAL, EXIT_REFUSED_AT_START, EXIT_UNKNOWN_OPS = 0, 1, 3, 4

# Contract 5.5: sheet -> tool, and sheet -> key in session_info.result.can_create.
ENSURE_TOOL = {
    "Locations": "ensure_location",
    "Groups": "ensure_group",
    "Users": "ensure_user",
    "Suppliers": "ensure_supplier",
    "Categories": "ensure_category",
}
RIGHT_KEY = {"Locations": "location", "Groups": "group", "Users": "user", "Suppliers": "supplier", "Categories": "category"}

# The columns whose value a tool resolves by name (contract section 5.1).
REFERENCE_COLUMNS = {
    "Locations": ("Parent location",),
    "Users": ("Profile",),
    "Suppliers": ("Type",),
    "Categories": ("Parent category",),
}

# Decision: the sheet's own column of the parent (contract section 5.1: parents are given by name).
PARENT_COLUMN = {"Locations": "Parent location", "Categories": "Parent category"}


class ToolClient(Protocol):
    def list_tools(self) -> list[str]: ...
    def call(self, tool: str, args: dict) -> dict: ...
    def close(self) -> None: ...


class _Refused(Exception):
    """A row stopped by the runner itself (not by a tool); carries the refusal fields."""

    def __init__(self, code: str, reason: str, resolve_hint: str, notes: list[str] | None = None):
        self.code, self.reason, self.resolve_hint, self.notes = code, reason, resolve_hint, notes or []


class _Traced:
    """Wraps a ToolClient so every call and its envelope land in the transcript."""

    def __init__(self, client: ToolClient, transcript: TranscriptWriter):
        self._client, self._transcript = client, transcript

    def call(self, tool: str, args: dict) -> dict:
        self._transcript.emit("tool_call", tool=tool, args=args)
        env = self._client.call(tool, args)
        self._transcript.emit("tool_result", tool=tool, envelope=env)
        return env


def unique_run_id(
    transcripts_dir: str | Path,
    reports_dir: str | Path,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """A run_id (contract section 7 format) that no transcript or report already uses.

    Decision (contract section 9: two runs never share a file): the format has one-second
    resolution, so wait out the second instead of changing the format.
    """
    while True:
        run_id = rep.new_run_id(clock())
        taken = (
            Path(transcripts_dir) / f"{run_id}.jsonl",
            Path(reports_dir) / f"{run_id}.json",
            Path(reports_dir) / f"{run_id}.md",
        )
        if not any(p.exists() for p in taken):
            return run_id
        sleep(1.0)


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _ok(env: Any) -> bool:
    return isinstance(env, dict) and env.get("status") == "ok"


# Result shapes of contract 5.5 -----------------------------------------------------------


def _tree_index(env: dict) -> dict[str, Any]:
    """{entity path: id} from list_entity_tree."""
    return {e["path"]: e.get("id") for e in env["result"]["entities"]}


def _session(env: dict) -> tuple[str | None, dict, int | None]:
    r = env["result"]
    writes = r.get("writes")
    return r.get("entity_path"), r.get("can_create") or {}, writes if isinstance(writes, int) else None


# -------------------------------------------------------------------------------------------------


def _in_subtree(path: str, session_entity: str) -> bool:
    return path == session_entity or path.startswith(session_entity + " > ")


def _candidates(path: str, known: list[str]) -> list[str]:
    """Existing sibling paths that look like `path`. Only ever *named* in a hint, never used."""
    parent, _, last = path.rpartition(" > ")
    out = []
    for p in known:
        pp, _, name = p.rpartition(" > ")
        if pp == parent and (name.startswith(last) or last.startswith(name) or difflib.SequenceMatcher(None, last, name).ratio() >= 0.7):
            out.append(p)
    return sorted(out)


def _yes_no(row: Row) -> bool | None:
    """The Visible column as a bool, or None when the sheet has none. Anything but Yes/No is refused."""
    if "Visible to child entities" not in row.cells:
        return None
    v = row.cells["Visible to child entities"]
    # Decision: exactly "Yes" or "No" (case-sensitive); anything else is refused, never read as a boolean.
    if v == "Yes":
        return True
    if v == "No":
        return False
    raise _Refused(
        "INVALID_VALUE",
        f"{row.sheet} row {row.row_no}: 'Visible to child entities' is {v!r}, not Yes or No.",
        "Use exactly Yes or No in that cell.",
    )


def _args(row: Row, flag: bool | None) -> dict:
    """The full desired record. Blank cells are left out, never sent as null, "" or a default."""
    c = row.cells
    # Contract 5.5 argument names.
    names = {
        "Locations": {"Entity path": "entity_path", "Name": "name", "Parent location": "parent_location"},
        "Groups": {"Entity path": "entity_path", "Name": "name"},
        "Users": {
            "Login": "login", "First name": "first_name", "Last name": "last_name", "Email": "email",
            "Entity path": "entity_path", "Profile": "profile",
        },
        "Suppliers": {"Entity path": "entity_path", "Name": "name", "Type": "type", "Phone": "phone"},
        "Categories": {"Entity path": "entity_path", "Name": "name", "Parent category": "parent_category"},
    }[row.sheet]
    args = {arg: c[col] for col, arg in names.items() if c.get(col) is not None}
    if flag is not None:
        args["recursive"] = flag
    return args


class Run:
    def __init__(self, client: _Traced, wb: Workbook, entity: str):
        self.client, self.wb, self.entity = client, wb, entity
        self.skips = check_workbook(wb)
        self.results: dict[tuple[str, int], rep.RowResult] = {}
        self.tree: dict[str, Any] = {}
        self.tree_refreshed = False
        self.can_create: dict = {}
        self.current: Row | None = None  # the row being decided; if a call raises, its outcome is unknown

    # -- entity tree -------------------------------------------------------------------------

    def load_tree(self) -> bool:
        env = self.client.call("list_entity_tree", {})
        if not _ok(env):
            return False
        self.tree = _tree_index(env)
        return True

    def resolve_entity(self, path: str) -> None:
        """Step 3. Returns None when `path` exists in the session subtree, else raises _Refused."""
        if not _in_subtree(path, self.entity):
            raise _Refused(
                "OUT_OF_SCOPE",
                f"Entity path {path!r} is outside the session entity {self.entity!r}.",
                f"Use a path under {self.entity!r}; this agent's scope is set by its configuration, not by the workbook.",
            )
        if path not in self.tree and not self.tree_refreshed:
            # Contract section 2: refresh the tree once before refusing a path.
            self.tree_refreshed = True
            if not self.load_tree():
                # Decision: a tree we could not refresh says nothing about the path, so never "does not exist".
                raise _Refused(
                    "UPSTREAM_UNAVAILABLE",
                    f"Entity path {path!r} is not in the tree and the tree could not be refreshed.",
                    "Run again; this is not a decision about the path.",
                    ["Transient failure, not a decision about this row; run again."],
                )
        if path in self.tree:
            return
        creator = self._entities_row_for(path)
        if creator is not None:
            r = self.results.get(("Entities", creator.row_no))
            why = f"Entities row {creator.row_no} would create it, but that row is {r.status if r else 'not processed'}"
            if r is not None and r.code:
                why += f" ({r.code})"
            raise _Refused("NOT_FOUND", f"Entity {path!r} does not exist.", why + ". An account that can create entities must create it first.")
        close = _candidates(path, list(self.tree))
        hint = f"Did you mean {' or '.join(repr(c) for c in close)}? Correct the cell; the agent does not guess." if close else "Correct the entity path in the workbook."
        raise _Refused("NOT_FOUND", f"Entity path {path!r} does not exist.", hint)

    def _entities_row_for(self, path: str) -> Row | None:
        for r in self.wb.sheets["Entities"].rows:
            if r.cells["Parent path"] and r.cells["Name"]:
                full = f"{r.cells['Parent path']} > {r.cells['Name']}"
                if path == full or path.startswith(full + " > "):
                    return r
        return None

    # -- rows --------------------------------------------------------------------------------

    def process_all(self) -> None:
        for name, sheet in self.wb.sheets.items():
            for row in self._parents_first(sheet.rows):
                self.current = row
                self.results[(name, row.row_no)] = self._row(row)
        self.current = None

    def _parents_first(self, rows: list[Row]) -> list[Row]:
        """Section 7: parents first. Row order otherwise; a cycle is left in row order (and refused later)."""
        if not rows or rows[0].sheet not in PARENT_COLUMN:
            return rows
        pending, done, out = list(rows), set(), []
        while pending:
            ready = next((r for r in pending if self._parent_row(r, rows) is None or self._parent_row(r, rows).row_no in done), None)
            r = ready or pending[0]
            pending.remove(r)
            done.add(r.row_no)
            out.append(r)
        return out

    def _parent_row(self, row: Row, rows: list[Row]) -> Row | None:
        col = PARENT_COLUMN.get(row.sheet)
        parent = row.cells.get(col) if col else None
        if parent is None:
            return None
        found = [o for o in rows if o is not row and o.cells["Entity path"] == row.cells["Entity path"] and o.cells["Name"] == parent]
        # Decision: two workbook rows could be the parent, so do not guess between them: the tool
        # resolves the parent by name and refuses on ambiguity.
        return found[0] if len(found) == 1 else None

    def _row(self, row: Row) -> rep.RowResult:
        key = display_key(row)
        skip = self.skips.get((row.sheet, row.row_no))
        if skip is not None:
            return rep.RowResult(row.sheet, row.row_no, key, "skipped_with_reason", skip.code, skip.reason, skip.resolve_hint, None, list(skip.notes), dict(skip.details))
        try:
            return self._decide(row, key)
        except _Refused as r:
            return rep.RowResult(row.sheet, row.row_no, key, "skipped_with_reason", r.code, r.reason, r.resolve_hint, None, r.notes)

    def _decide(self, row: Row, key: str | None) -> rep.RowResult:
        if row.sheet == "Entities":
            return self._entities_row(row, key)
        self.resolve_entity(row.cells["Entity path"])  # step 3
        flag = _yes_no(row)  # step 4: values the tool cannot be asked about
        self._check_parent_row(row)  # step 4: a parent that is itself in the workbook
        missing = self._right_missing(RIGHT_KEY[row.sheet])  # step 6
        if missing is not None:
            # Decision (contract section 7): steps 4 and 7 both happen inside ensure_*, so the right
            # is checked first and a reference (parent, profile, type) is never looked at here.
            unchecked = [f"{col} {row.cells[col]!r}" for col in REFERENCE_COLUMNS.get(row.sheet, ()) if row.cells.get(col)]
            notes = [f"Not checked: {', '.join(unchecked)} (the right is checked before references are resolved)."] if unchecked else []
            raise _Refused("GLPI_RIGHT_MISSING", f"{missing}.", "Run the workbook with an account that has that right.", notes)
        return self._ensure(row, key, ENSURE_TOOL[row.sheet], _args(row, flag))  # step 7

    def _entities_row(self, row: Row, key: str | None) -> rep.RowResult:
        parent, name = row.cells["Parent path"], row.cells["Name"]
        full = f"{parent} > {name}"
        if not _in_subtree(full, self.entity):
            self.resolve_entity(full)  # raises OUT_OF_SCOPE
        if full in self.tree:  # step 5: an exact match is matched_existing
            return rep.RowResult(row.sheet, row.row_no, key, "matched_existing", glpi_id=self.tree[full])
        if parent not in self.tree:
            self.resolve_entity(parent)  # raises NOT_FOUND naming candidates
            if full in self.tree:  # the refresh inside resolve_entity may have found it
                return rep.RowResult(row.sheet, row.row_no, key, "matched_existing", glpi_id=self.tree[full])
        missing = self._right_missing("entity")
        if missing is not None:
            raise _Refused(
                "GLPI_RIGHT_MISSING",
                f"Entity {full!r} does not exist and {missing[0].lower()}{missing[1:]}.",
                "An account with the right to create entities must create it; then run again.",
            )
        # Decision: contract section 5 has no entity-creation tool, so even a profile that could
        # create entities has nothing to call. Say so instead of claiming a right problem.
        raise _Refused(
            "TOOL_NOT_AVAILABLE",
            f"Entity {full!r} does not exist and no tool creates entities.",
            "Create it in GLPI with an account that can, then run again.",
        )

    def _right_missing(self, key: str) -> str | None:
        """None when session_info says the profile can create `key`, else why it is treated as missing.

        Decision (contract section 7, fail closed): a key that is absent from can_create reads as
        false, and the reason names the key, so a server that omits it is visible in the report.
        """
        if key not in self.can_create:
            return f"session_info.can_create has no {key!r} key, which is read as no right"
        if self.can_create[key] is not True:
            return f"The session profile has no right to create {key} records"
        return None

    def _check_parent_row(self, row: Row) -> None:
        parent = self._parent_row(row, self.wb.sheets[row.sheet].rows)
        if parent is None:
            return
        r = self.results.get((row.sheet, parent.row_no))
        if r is None or r.status not in ("created", "matched_existing"):
            state = "not processed" if r is None else r.status + (f" ({r.code})" if r.code else "")
            raise _Refused(
                "NOT_FOUND",
                f"Parent {row.cells[PARENT_COLUMN[row.sheet]]!r} of {row.sheet} row {row.row_no} is {row.sheet} row {parent.row_no}, which is {state}.",
                f"Resolve {row.sheet} row {parent.row_no} first; this row depends on it.",
            )

    def _ensure(self, row: Row, key: str | None, tool: str, args: dict) -> rep.RowResult:
        env = self.client.call(tool, args)
        retried, first_id = False, None
        if isinstance(env, dict) and env.get("status") == "unknown":
            # Safe: the tool looks the record up before it creates (contract section 4.2).
            retried, first_id = True, env.get("glpi_id")
            env = self.client.call(tool, args)
        s, n = row.sheet, row.row_no
        if _ok(env):
            result = env.get("result") or {}
            outcome = result.get("outcome")
            notes = list(result.get("notes") or [])
            # Decision: an ok envelope with any other outcome is a tool bug; never report it as a success.
            if outcome not in ("created", "matched_existing"):
                return rep.RowResult(s, n, key, "unknown", reason=f"tool answered ok with outcome {outcome!r}", notes=notes)
            if retried and outcome == "matched_existing":
                # Decision (contract section 7): the first attempt's lookup found nothing, so this run created it.
                outcome = "created"
                notes.append(
                    "Found on the in-run retry after an unknown first attempt; the first attempt's lookup had "
                    "found nothing, so this run is taken to have created it (contract section 7)."
                )
            return rep.RowResult(s, n, key, outcome, glpi_id=result.get("id"), notes=notes)
        if isinstance(env, dict) and env.get("status") == "refused":
            # Decision (contract 3.1): a readback mismatch is CONFLICT with details.written true, i.e.
            # the record exists although the row is skipped; keep the details in the notes so it shows.
            details = env.get("details")
            notes = []
            if env.get("code") == "CONFLICT" and isinstance(details, dict) and details.get("written") is True:
                # Decision (contract 4.3): a readback that is listed but wrong is a final refusal for
                # the row. The record exists, so name its id; a later run matches it, never creates it again.
                notes.append(
                    f"The record exists in GLPI (id {details.get('id')}) but its readback did not match "
                    f"(listed={details.get('listed')}, fields_match={details.get('fields_match')}, "
                    f"child_checked={details.get('child_checked')}); it was not retried and must not be created again."
                )
            if env.get("code") in rep.TRANSIENT_CODES:
                # A transient failure is not a decision about the row: section 7 maps it to a skip, and
                # contract 9.1 makes the run exit 4 and count it as `transient`.
                notes.append("Transient failure, not a decision about this row; run again.")
            # Decision (contract 9.1): the refusal's details travel as a structured field, not as note text.
            return rep.RowResult(
                s, n, key, "skipped_with_reason", env.get("code"), env.get("reason"), env.get("resolve_hint"),
                None, notes, details if isinstance(details, dict) else {},
            )
        if isinstance(env, dict) and env.get("status") == "unknown":
            return rep.RowResult(s, n, key, "unknown", reason=env.get("reason"), glpi_id=env.get("glpi_id") or first_id)
        return rep.RowResult(s, n, key, "unknown", reason=f"malformed envelope from {tool}: {type(env).__name__}")

    def ordered_results(self) -> list[rep.RowResult]:
        """The decided rows in workbook order (all of them after a complete run)."""
        return [self.results[(n, r.row_no)] for n, sh in self.wb.sheets.items() for r in sh.rows if (n, r.row_no) in self.results]

    def abort(self, exc: Exception) -> None:
        """A call raised: the row in flight may have written, so it is `unknown`; later rows were not tried."""
        if self.current is not None and (self.current.sheet, self.current.row_no) not in self.results:
            r = self.current
            self.results[(r.sheet, r.row_no)] = rep.RowResult(
                r.sheet, r.row_no, display_key(r), "unknown",
                reason=f"the run stopped with {type(exc).__name__} while this row was in flight; a write may have happened",
            )


def run(
    client: ToolClient,
    workbook_path: str | Path,
    *,
    entity: str = DEFAULT_ENTITY,
    reports_dir: str | Path = "reports/agent-a",
    transcripts_dir: str | Path = "transcripts/agent-a",
    server_log: str | None = None,
    argv: list[str] | None = None,
) -> int:
    """One run; returns the exit code of contract section 9.1. Never raises for a tool-level problem."""
    run_id = unique_run_id(transcripts_dir, reports_dir)
    started = _utc()
    transcript = TranscriptWriter(Path(transcripts_dir) / f"{run_id}.jsonl", run_id)
    transcript.emit("run_start", agent=AGENT, role=ROLE, entity=entity, args=argv or [], server_log=server_log)
    code = EXIT_INTERNAL
    try:
        code = _run(_Traced(client, transcript), transcript, workbook_path, entity, run_id, started, Path(reports_dir))
    except Exception as exc:  # Decision: one sanitised line; the transcript already holds every envelope.
        print(f"agent-a: internal error: {type(exc).__name__}", file=sys.stderr)
        code = EXIT_INTERNAL
    finally:
        transcript.emit("run_end", exit_code=code)
        transcript.close()
    return code


def _run(client: _Traced, transcript: TranscriptWriter, path, entity, run_id, started, reports_dir: Path) -> int:
    try:
        wb = load_workbook(path)
    except WorkbookError as exc:
        print(f"agent-a: {exc}", file=sys.stderr)
        return EXIT_REFUSED_AT_START

    env = client.call("session_info", {})
    if not _ok(env):
        print(f"agent-a: session_info failed: {env.get('code') if isinstance(env, dict) else 'bad envelope'}", file=sys.stderr)
        return EXIT_INTERNAL
    session_entity, can_create, writes_start = _session(env)
    if session_entity != entity:
        print(f"agent-a: session entity {session_entity!r} is not the configured entity {entity!r}", file=sys.stderr)
        return EXIT_REFUSED_AT_START

    state = Run(client, wb, entity)
    state.can_create = can_create
    if not state.load_tree():
        print("agent-a: list_entity_tree failed", file=sys.stderr)
        return EXIT_INTERNAL
    try:
        state.process_all()
    except Exception as exc:
        # Decision: the report is the only audit of what this run wrote, so an aborted run still
        # writes one, with the rows decided so far, `complete: false` and exit code 1.
        state.abort(exc)
        _write(transcript, wb, state, run_id, entity, path, started, reports_dir, None, EXIT_INTERNAL, complete=False)
        raise

    # Decision: the closing session_info is tried up to 3 times; one transient refusal would
    # otherwise turn `writes` into null and fail the "second run: writes == 0" gate for no reason.
    writes_end = None
    for _ in range(3):
        end = client.call("session_info", {})
        if _ok(end):
            writes_end = _session(end)[2]
            break
    # None, never a guessed 0, when either end could not be read.
    writes = writes_end - writes_start if writes_start is not None and writes_end is not None else None

    # Contract 9.1: an `unknown` row or a row skipped on a transient code means the run must be repeated.
    code = EXIT_UNKNOWN_OPS if any(r.status == "unknown" or r.transient for r in state.ordered_results()) else EXIT_DONE
    _write(transcript, wb, state, run_id, entity, path, started, reports_dir, writes, code, complete=True)
    return code


def _write(transcript, wb, state, run_id, entity, path, started, reports_dir, writes, code, *, complete) -> None:
    report = rep.build_report(
        run_id=run_id, entity=entity, workbook=str(path), workbook_sha256=wb.sha256, rows=state.ordered_results(),
        writes=writes, started_at=started, finished_at=_utc(), exit_code=code, complete=complete,
    )
    json_path, md_path = rep.write_report(report, reports_dir)
    transcript.emit("report_written", json=str(json_path), md=str(md_path))
