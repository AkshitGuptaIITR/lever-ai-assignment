"""Golden assertions: a closed set of kinds (docs/contract.md section 9.1).

Each checker takes the run context and the YAML spec and returns a list of failure messages
(empty list = pass). Checkers only read files and call read tools; they never write to GLPI.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from agents.common.transcript import read_transcript

from .procs import StepResult

McpCall = Callable[[str, str, dict], "tuple[dict, int | None]"]  # (role, tool, args) -> (envelope, proxy calls it made)


@dataclass
class Ctx:
    state_dir: Path
    transcripts_dir: Path
    reports_dir: Path
    steps: list[StepResult] = field(default_factory=list)
    mcp: McpCall | None = None
    last_mcp_proxy_calls: int | None = None
    notes: list[str] = field(default_factory=list)  # evidence a passing assertion wants printed (golden output)
    # Run ids seen before this task's first step per agent, so `run: first` and `latest` mean "of this task" when needed.
    memory: dict[str, Any] = field(default_factory=dict)


# ---- locating runs --------------------------------------------------------------------------------------

def _runs(ctx: Ctx, agent: str) -> list[str]:
    d = ctx.transcripts_dir / agent
    files = sorted(d.glob("*.jsonl"), key=lambda p: (p.stat().st_mtime, p.name)) if d.is_dir() else []
    return [p.stem for p in files]


def _resolve_run(ctx: Ctx, agent: str, which: str) -> str | None:
    runs = _runs(ctx, agent)
    if which == "latest":
        return runs[-1] if runs else None
    if which == "first":
        return runs[0] if runs else None
    return which if which in runs else None


def _events(ctx: Ctx, agent: str, run_id: str) -> list[dict[str, Any]]:
    ev = read_transcript(ctx.transcripts_dir / agent / f"{run_id}.jsonl").events
    # Decision: only the latest lifetime of a run id counts. The transcript is appended to, and a run id
    # (entity id + CSV hash + counter) comes back when the same CSV is run again on a fresh seed, so a checkout that
    # already holds older evidence for that id (committed, or from an earlier suite) has several lifetimes in one file.
    # Their server logs are under the gitignored logs/ and are absent on a clean clone (checklist 1.5).
    # A lifetime starts at a run_start with resumed explicitly false; a resumed run_start continues it.
    starts = [i for i, e in enumerate(ev) if e.get("event") == "run_start" and e.get("resumed") is False]
    return ev[starts[-1]:] if starts else ev


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _agent(spec: dict[str, Any]) -> str:
    return spec.get("agent", "agent-b")


# ---- kinds ------------------------------------------------------------------------------------------------

def exit_code(ctx: Ctx, spec: Any) -> list[str]:
    step, code = (-1, spec) if isinstance(spec, int) else (spec.get("step", -1), spec["code"])
    if not ctx.steps:
        return ["exit_code: the task ran no step"]
    got = ctx.steps[step].exit_code
    return [] if got == code else [f"exit_code: step {step} exited {got}, expected {code}"]


def transcript(ctx: Ctx, spec: dict[str, Any]) -> list[str]:
    agent = _agent(spec)
    rid = _resolve_run(ctx, agent, spec.get("run", "latest"))
    if rid is None:
        return [f"transcript: no {agent} run '{spec.get('run', 'latest')}'"]
    fails: list[str] = []
    if "event" not in spec and "interrupted" not in spec:
        raise KeyError("event")  # a transcript assertion that asserts nothing must not pass; check() reports it
    if "interrupted" in spec:
        fails += _interrupted(ctx, agent, rid, spec["interrupted"])
    if "event" in spec:
        ev = [e for e in _events(ctx, agent, rid) if e.get("event") == spec["event"]]
        for k, v in (spec.get("where") or {}).items():
            ev = [e for e in ev if e.get(k) == v]
        if "count" in spec and len(ev) != spec["count"]:
            fails.append(f"transcript {rid}: {len(ev)} '{spec['event']}' event(s), expected {spec['count']}")
    return fails


def interrupted_ops(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ops that were started and never got their `op_result`, because the process died: what a hard kill leaves.

    An op is interrupted when its `op_start` is followed by another `op_start`, a new `run_start` (the restart) or the
    end of the file with no `op_result` for it in between. `where` says how far it got before the kill:
      - "before the tool call"          op_start only: the write was never sent;
      - "tool call sent, no answer"     the request left the agent; GLPI may or may not have committed it;
      - "answered, not recorded"        the tool answered, the agent died before its op_result (checkpoint maybe saved).
    """
    out: list[dict[str, Any]] = []
    open_op: dict[str, Any] | None = None

    def close() -> None:
        nonlocal open_op
        if open_op is not None:
            out.append(open_op)
            open_op = None

    for e in events:
        name = e.get("event")
        if name == "run_start":
            close()
        elif name == "op_start":
            close()
            open_op = {"op_id": e.get("op_id"), "kind": e.get("kind"), "where": "before the tool call"}
        elif open_op is not None and name == "tool_call" and e.get("tool") in ("update_computer", "ensure_discrepancy_ticket"):
            open_op["where"] = "tool call sent, no answer"
        elif open_op is not None and name == "tool_result" and e.get("tool") in ("update_computer", "ensure_discrepancy_ticket"):
            open_op["where"] = "answered, not recorded"
        elif name == "op_result" and open_op is not None and e.get("op_id") == open_op["op_id"]:
            open_op = None
    close()
    return out


def _interrupted(ctx: Ctx, agent: str, rid: str, wanted: list[dict[str, Any]]) -> list[str]:
    """Golden 06: each wanted {kind} must have been interrupted. A kill that missed fails the task by name.

    What this shows: the transcript has an `op_start` with no `op_result` for an op of that kind, and how far the op
    got (see interrupted_ops). What it cannot show: whether GLPI had committed the write when the process died (only
    the later `already_applied` / `matched_existing` result and the PUT count say that), or that every window was hit.
    """
    seen = interrupted_ops(_events(ctx, agent, rid))
    fails: list[str] = []
    for want in wanted:
        hit = [o for o in seen if o["kind"] == want["kind"]]
        if not hit:
            fails.append(f"transcript {rid}: the kill did not interrupt any {want['kind']} op "
                         f"(interrupted ops: {[(o['op_id'], o['kind']) for o in seen] or 'none'}); the window was missed")
        else:
            ctx.notes.append(f"interrupted {want['kind']}: " + ", ".join(f"{o['op_id']} ({o['where']})" for o in hit))
    return fails


def checkpoint(ctx: Ctx, spec: dict[str, Any]) -> list[str]:
    rid = _resolve_run(ctx, "agent-b", spec.get("run", "latest"))
    if rid is None:
        return ["checkpoint: no agent-b run"]
    path = ctx.state_dir / "agent-b" / f"{rid}.json"
    if not path.exists():
        return [f"checkpoint: {path.name} does not exist"]
    cp = _json(path)
    fails: list[str] = []
    ops = cp["plan"]
    upd = [o for o in ops if o["kind"] == "update_computer"]
    tick = [o for o in ops if o["kind"] == "ticket"]
    st = {k: v["status"] for k, v in cp["ops"].items()}

    def need(cond: bool, msg: str) -> None:
        if not cond:
            fails.append(f"checkpoint {rid}: {msg}")

    if "run_number" in spec:
        need(rid.endswith(f"-{spec['run_number']}"), f"run is {rid}, expected run number {spec['run_number']}")
    if "run_number_min" in spec:
        # Decision: in a full suite 04's declined run is -1 and 06's is -2, so 07 is -3. Asserting the
        # number would depend on which earlier tasks ran; "a new run, numbered at least N" does not.
        need(int(rid.rsplit("-", 1)[1]) >= spec["run_number_min"], f"run is {rid}, expected a run number of at least {spec['run_number_min']}")
    if "phase" in spec:
        need(cp["phase"] == spec["phase"], f"phase is {cp['phase']}, expected {spec['phase']}")
    if "update_ops" in spec:
        need(len(upd) == spec["update_ops"], f"{len(upd)} update ops, expected {spec['update_ops']}")
    if "ticket_ops" in spec:
        need(len(tick) == spec["ticket_ops"], f"{len(tick)} ticket ops, expected {spec['ticket_ops']}")
    if "update_status_all_in" in spec:
        bad = {o["op_id"]: st[o["op_id"]] for o in upd if st[o["op_id"]] not in spec["update_status_all_in"]}
        need(not bad, f"update ops not in {spec['update_status_all_in']}: {bad}")
    if "ticket_status_all_in" in spec:
        bad = {o["op_id"]: st[o["op_id"]] for o in tick if st[o["op_id"]] not in spec["ticket_status_all_in"]}
        need(not bad, f"ticket ops not in {spec['ticket_status_all_in']}: {bad}")
    for fld, n in (spec.get("field_targets") or {}).items():
        have = sum(1 for o in upd if fld in o["target"])
        need(have == n, f"{have} update ops set {fld}, expected {n}")
    if "ticket_kinds" in spec:
        need(sorted(o["ticket_kind"] for o in tick) == sorted(spec["ticket_kinds"]),
             f"ticket kinds {sorted(o['ticket_kind'] for o in tick)}, expected {sorted(spec['ticket_kinds'])}")
    ids = {o["computer_id"] for o in upd}
    for cid in spec.get("has_ops_for", []):
        need(cid in ids, f"no update op for computer {cid}")
    for cid in spec.get("no_ops_for", []):
        need(cid not in ids, f"unexpected update op for computer {cid}")
    by_kind = {t["ticket_kind"]: sorted(i["item_key"].split("|")[0] for i in t["items"]) for t in tick}
    for kind, serials in (spec.get("ticket_serials") or {}).items():
        need(by_kind.get(kind) == sorted(serials), f"ticket {kind} holds {by_kind.get(kind)}, expected {sorted(serials)}")
    for kind, serials in (spec.get("serial_only_in_tickets") or {}).items():
        for s in serials:
            elsewhere = [k for k, v in by_kind.items() if k != kind and s in v]
            in_updates = [o["op_id"] for o in upd if o.get("serial") == s]
            need(s in by_kind.get(kind, []) and not elsewhere and not in_updates,
                 f"serial {s} should appear only in ticket {kind}; also in {elsewhere + in_updates}")
    return fails


def _cmp(expr: str, row: dict[str, Any]) -> bool:
    m = re.fullmatch(r"\s*(\w+)\s*==\s*(.+?)\s*", expr)
    if not m:
        raise ValueError(f"unsupported expression {expr!r}; use '<field> == <value>'")
    want = {"true": True, "false": False, "null": None}.get(m.group(2).lower(), m.group(2).strip("'\""))
    if isinstance(want, str) and re.fullmatch(r"-?\d+", want):
        want = int(want)
    return row.get(m.group(1)) == want


def report(ctx: Ctx, spec: dict[str, Any]) -> list[str]:
    agent = _agent(spec)
    rid = _resolve_run(ctx, agent, spec.get("run", "latest"))
    if rid is None:
        return [f"report: no {agent} run"]
    path = ctx.reports_dir / agent / f"{rid}.json"
    if not path.exists():
        return [f"report: {path} does not exist"]
    rep = _json(path)
    fails: list[str] = []
    if "writes" in spec and rep.get("writes") != spec["writes"]:
        fails.append(f"report {rid}: writes is {rep.get('writes')}, expected {spec['writes']}")
    if "all" in spec:
        rows = rep.get("ops") if agent == "agent-b" else rep.get("rows")
        bad = [r.get("op_id", f"{r.get('sheet')}:{r.get('row')}") for r in rows if not _cmp(spec["all"], r)]
        if bad:
            fails.append(f"report {rid}: rows failing '{spec['all']}': {bad}")
    for k, v in (spec.get("fields") or {}).items():
        if rep.get(k) != v:
            fails.append(f"report {rid}: {k} is {rep.get(k)!r}, expected {v!r}")
    if "counts" in spec:
        got = {k: rep["counts"].get(k, 0) for k in spec["counts"]}
        if got != spec["counts"]:
            fails.append(f"report {rid}: counts {got}, expected {spec['counts']}")
    for want in spec.get("rows") or []:
        hit = [r for r in rep["rows"] if r["sheet"] == want["sheet"] and r["row"] == want["row"]]
        if not hit:
            fails.append(f"report {rid}: no row {want['sheet']} r{want['row']}")
            continue
        r = hit[0]
        for k in ("status", "code"):
            if k in want and r.get(k) != want[k]:
                fails.append(f"report {rid}: {want['sheet']} r{want['row']} {k} is {r.get(k)!r}, expected {want[k]!r}")
        if want.get("no_glpi_id") and r.get("glpi_id") not in (None, ""):
            fails.append(f"report {rid}: {want['sheet']} r{want['row']} carries glpi_id {r.get('glpi_id')!r}, expected none (no record written)")
        if "hint_contains" in want and want["hint_contains"] not in (r.get("resolve_hint") or ""):
            fails.append(f"report {rid}: {want['sheet']} r{want['row']} hint lacks '{want['hint_contains']}'")
    if "expected_file" in spec:  # {"Sheet:row": "status" or "status/CODE"} derived from docs/findings.md
        exp = _json(Path(spec["expected_file"]))
        got = {f"{r['sheet']}:{r['row']}": r["status"] + (f"/{r['code']}" if r.get("code") else "") for r in rep["rows"]}
        # An expected value without "/CODE" checks the status only (for rows whose code the contract leaves open).
        diff = {k: (got.get(k), v) for k, v in exp.items() if got.get(k) != v and not ("/" not in v and got.get(k, "").split("/")[0] == v)}
        extra = sorted(set(got) - set(exp))
        if diff or extra:
            fails.append(f"report {rid}: rows differ from {Path(spec['expected_file']).name}: {diff}; unexpected rows {extra}")
    if "rerun_of" in spec:
        first = _resolve_run(ctx, agent, spec["rerun_of"])
        if first is None or first == rid:
            fails.append(f"report {rid}: no earlier run to compare with")
        else:
            old = {f"{r['sheet']}:{r['row']}": r for r in _json(ctx.reports_dir / agent / f"{first}.json")["rows"]}
            for r in rep["rows"]:
                o = old.get(f"{r['sheet']}:{r['row']}")
                want = "matched_existing" if o and o["status"] == "created" else (o or {}).get("status")
                if o is None or r["status"] != want or (r.get("code") != o.get("code") and o["status"] != "created"):
                    fails.append(f"report {rid}: {r['sheet']} r{r['row']} is {r['status']}, expected {want} (first run: {o and o['status']})")
    return fails


def _forwarded_user_posts_equal_created(ctx: Ctx, spec: dict[str, Any]) -> list[str]:
    """Agent A wrote no user it refused (contract 9.1, golden 02): forwarded `POST /User` events in the run's server log
    must equal the report's created Users rows.

    What this shows: no more users were created than the report says, so the Technician rows (r3, r20, r22) were not
    written, whatever their report rows say. What it cannot show: which login a POST was for (the server log keeps the
    itemtype and id only, and a POST has no id yet), so a wrongly created user would be caught by the count, not named.
    """
    agent = spec.get("agent", "agent-a")
    rid = _resolve_run(ctx, agent, spec.get("run", "latest"))
    if rid is None:
        return [f"server_log: no {agent} run"]
    path = ctx.reports_dir / agent / f"{rid}.json"
    if not path.exists():
        return [f"server_log {rid}: {path} does not exist"]
    created = sum(1 for r in _json(path).get("rows", []) if r.get("sheet") == "Users" and r.get("status") == "created")
    logs = [Path(e["server_log"]) for e in _events(ctx, agent, rid) if e.get("event") == "run_start" and e.get("server_log")]
    if not logs:
        return [f"server_log {rid}: no run_start names a server log"]
    posts = 0
    for p in logs:
        if not p.exists():
            return [f"server_log {rid}: {p} does not exist"]
        posts += sum(1 for e in read_transcript(p).events
                     if e.get("event") == "write_forwarded" and e.get("method") == "POST" and e.get("itemtype") == "User")
    ctx.notes.append(f"forwarded POST /User: {posts}; Users rows created in the report: {created}")
    if posts != created:
        return [f"server_log {rid}: {posts} forwarded POST /User event(s) but the report has {created} created Users row(s)"]
    return []


def server_log(ctx: Ctx, spec: dict[str, Any]) -> list[str]:
    if spec.get("rule") == "forwarded_user_posts_equal_created":
        return _forwarded_user_posts_equal_created(ctx, spec)
    if spec.get("rule") != "forwarded_puts_per_op":
        return [f"server_log: unknown rule {spec.get('rule')!r}"]
    rid = _resolve_run(ctx, "agent-b", spec.get("run", "latest"))
    if rid is None:
        return ["server_log: no agent-b run"]
    ev = _events(ctx, "agent-b", rid)
    logs = [Path(e["server_log"]) for e in ev if e.get("event") == "run_start" and e.get("server_log")]
    if not logs:
        return [f"server_log {rid}: no run_start names a server log"]
    puts: dict[int, int] = {}
    for p in logs:
        if not p.exists():
            return [f"server_log {rid}: {p} does not exist"]
        for e in read_transcript(p).events:
            if e.get("event") == "write_forwarded" and e.get("method") == "PUT" and e.get("itemtype") == "Computer":
                puts[int(e["id"])] = puts.get(int(e["id"]), 0) + 1
    # An extra PUT is explained by an `unknown` result for that op, or by an op_start with no op_result (contract 11).
    extra: dict[str, int] = {}
    open_op: dict[str, bool] = {}
    for e in ev:
        op = e.get("op_id")
        if e.get("event") == "op_start":
            if open_op.get(op):
                extra[op] = extra.get(op, 0) + 1
            open_op[op] = True
        elif e.get("event") == "op_result":
            open_op[op] = False
            if e.get("status") == "unknown":
                extra[op] = extra.get(op, 0) + 1
    for op, is_open in open_op.items():
        if is_open:
            extra[op] = extra.get(op, 0) + 1
    planned = {int(o.split("-", 1)[1]) for o in open_op if o and o.startswith("upd-")}
    fails = []
    for cid, n in sorted(puts.items()):
        allowed = 1 + extra.get(f"upd-{cid}", 0)
        if cid not in planned:
            fails.append(f"server_log {rid}: {n} forwarded PUT(s) for computer {cid}, which has no update op")
        elif n > allowed:
            fails.append(f"server_log {rid}: computer {cid} got {n} forwarded PUTs, at most {allowed} are explained")
    return fails


SKIP = "SKIP: "  # a failure message with this prefix makes the whole task `skipped` (named, never passed)


def _lists_empty(result: dict[str, Any]) -> bool:
    lists = [v for v in result.values() if isinstance(v, list)]
    return bool(lists) and all(not v for v in lists)


def _reinit_count(log_path: Path) -> int:
    return sum(1 for e in read_transcript(log_path).events if e.get("event") == "reinit")


def expiry_probe(ctx: Ctx, spec: dict[str, Any]) -> list[str]:
    """Golden 09: repeat an empty scoped listing until the server log shows a re-init in the middle of a call.

    The empty listing is discovered at run time from `candidates` (the seed is not assumed). If none is
    empty the task is skipped with a reason. The call during which the server re-initialised must end
    `empty_verified: true`; no call may return an empty list without that flag.
    """
    mcp_obj = ctx.mcp
    if mcp_obj is None or not hasattr(mcp_obj, "log_path"):
        return ["mcp expiry_probe: needs a live tool client"]
    chosen = None
    for cand in spec["candidates"]:
        env, _ = mcp_obj(cand["role"], cand["tool"], cand.get("args") or {})
        if env.get("status") == "ok" and _lists_empty(env.get("result") or {}):
            if not env["result"].get("empty_verified"):
                return [f"mcp {cand['tool']}: an empty list came back without empty_verified"]
            chosen = cand
            break
    if chosen is None:
        return [SKIP + "none of the candidate listings is empty in this GLPI, so an empty read cannot be probed"]
    log = mcp_obj.log_path(chosen["role"])
    for n in range(1, int(spec.get("max", 300)) + 1):
        before = _reinit_count(log)
        env, _ = mcp_obj(chosen["role"], chosen["tool"], chosen.get("args") or {})
        res = env.get("result") or {}
        if env.get("status") == "ok" and _lists_empty(res) and not res.get("empty_verified"):
            return [f"mcp {chosen['tool']}: call {n} returned an empty list that was not verified"]
        if _reinit_count(log) > before:  # the session expired in the middle of this call
            if env.get("status") == "ok" and _lists_empty(res) and res.get("empty_verified") is True:
                return []
            return [f"mcp {chosen['tool']}: call {n} re-initialised the session and ended {env.get('status')} "
                    f"{env.get('code') or ''}, expected an ok empty list with empty_verified true"]
    return [f"mcp {chosen['tool']}: no session expiry was logged in {spec.get('max', 300)} calls"]


def _git_head() -> str:
    import subprocess

    # Decision: the commit of the checkout the server child is launched from, not this process's cwd.
    # connect() starts the child with cwd=mcp_server.version.REPO_ROOT, and the server reads its commit there.
    from mcp_server.version import REPO_ROOT

    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()


def _server_version(url: str) -> dict[str, Any]:
    import urllib.request

    with urllib.request.urlopen(url.rstrip("/") + "/version", timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def mcp(ctx: Ctx, spec: dict[str, Any]) -> list[str]:
    if ctx.mcp is None:
        return ["mcp: no tool client available in this run"]
    if "expiry_probe" in spec:
        return expiry_probe(ctx, spec["expiry_probe"])
    fails: list[str] = []
    if "list_tools" in spec:
        got = sorted(ctx.mcp.list_tools(spec["role"]))
        if got != sorted(spec["list_tools"]):
            fails.append(f"mcp {spec['role']}: lists {got}, expected {sorted(spec['list_tools'])}")
    if spec.get("version_equals_git_head"):
        url = ctx.mcp.server_url(spec["role"])
        if not url:
            fails.append(f"mcp {spec['role']}: the client has no server URL, so /version cannot be read")
        else:
            commit = _server_version(url).get("commit")
            if commit != _git_head():
                fails.append(f"mcp {spec['role']}: /version says {commit}, git rev-parse HEAD in the server's launch checkout "
                         f"(mcp_server.version.REPO_ROOT) says {_git_head()}; this assumes the server was launched by connect() "
                         f"from that checkout and HEAD has not moved since it started")
    if "tool" not in spec:
        return fails
    env, calls = ctx.mcp(spec["role"], spec["tool"], spec.get("args") or {})
    ctx.last_mcp_proxy_calls = calls
    for k, v in (spec.get("expect") or {}).items():
        if env.get(k) != v:
            fails.append(f"mcp {spec['tool']}: {k} is {env.get(k)!r}, expected {v!r}")
    if "each_marker_count" in spec:
        from agents.agent_b.adapters import ToolProblem, tickets_from

        try:
            tickets = tickets_from(env)
        except ToolProblem as exc:
            return fails + [f"mcp {spec['tool']}: {exc}"]
        counts: dict[str, int] = {}
        for t in tickets:
            for k in t["keys"] + t["item_markers"]:  # RECONKEY and RECONITEMS (contract section 11)
                counts[k] = counts.get(k, 0) + 1
            # Decision: a marker present twice inside ONE ticket is a double create (two identical followups); counting
            # across tickets alone would call it "one ticket carries it".
            for m, n in (t.get("item_marker_counts") or {}).items():
                if n > 1:
                    fails.append(f"mcp {spec['tool']}: items marker {m} is present {n} times in ticket {t['id']}")
        bad = {k: n for k, n in counts.items() if n != spec["each_marker_count"]}
        if bad:
            fails.append(f"mcp {spec['tool']}: markers not seen exactly {spec['each_marker_count']} time(s): {bad}")
        if not counts:
            fails.append(f"mcp {spec['tool']}: no RECONKEY marker found at all")
    return fails


def proxy_calls_delta(ctx: Ctx, spec: dict[str, Any]) -> list[str]:
    # Decision: the delta is the proxy calls made by the task's last `mcp` assertion, measured around the
    # tool call only. A server start makes API calls of its own (initSession), which would hide whether
    # the refusal itself cost any.
    got = ctx.last_mcp_proxy_calls
    if got is None:
        return ["proxy_calls_delta: no mcp assertion ran before it, or the proxy count was unavailable"]
    return [] if got == spec.get("equals", 0) else [f"proxy_calls_delta: {got} API call(s), expected {spec.get('equals', 0)}"]


# `file` is accepted for contract section 9.1 compatibility (`file: audit`); the agent picks the report file.
# The keys each kind understands, so a typo in a golden YAML fails the load instead of asserting nothing.
SPEC_KEYS: dict[str, frozenset[str]] = {
    "transcript": frozenset({"agent", "run", "event", "count", "where", "interrupted"}),
    "checkpoint": frozenset({"run", "run_number", "run_number_min", "phase", "update_ops", "ticket_ops", "field_targets", "ticket_kinds", "update_status_all_in",
                             "ticket_status_all_in", "has_ops_for", "no_ops_for", "ticket_serials", "serial_only_in_tickets"}),
    "report": frozenset({"file", "agent", "run", "writes", "all", "fields", "counts", "rows", "expected_file", "rerun_of"}),
    "server_log": frozenset({"rule", "run", "agent"}),
    "mcp": frozenset({"role", "tool", "args", "expect", "each_marker_count", "list_tools", "version_equals_git_head", "expiry_probe"}),
    "proxy_calls_delta": frozenset({"equals"}),
}


CHECKERS: dict[str, Callable[[Ctx, Any], list[str]]] = {
    "exit_code": exit_code,
    "transcript": transcript,
    "checkpoint": checkpoint,
    "report": report,
    "server_log": server_log,
    "mcp": mcp,
    "proxy_calls_delta": proxy_calls_delta,
}


def check(ctx: Ctx, kind: str, spec: Any) -> list[str]:
    try:
        return CHECKERS[kind](ctx, spec)
    except Exception as exc:  # noqa: BLE001 - a bad spec or file is a failed assertion, never a crashed golden run
        return [f"{kind}: could not evaluate ({type(exc).__name__}: {exc})"]
