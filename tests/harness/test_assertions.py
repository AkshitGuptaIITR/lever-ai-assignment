"""Each assertion kind, against files made by the real runner on the stateful fake where possible."""

from __future__ import annotations

import json

import pytest

from agents.common.transcript import TranscriptWriter
from harness.assertions import Ctx, check
from harness.procs import StepResult


def step(code):
    return StepResult(["x"], code, False, False, False, None, 0.0)


@pytest.fixture
def ctx(tmp_path):
    return Ctx(state_dir=tmp_path / "state", transcripts_dir=tmp_path / "transcripts", reports_dir=tmp_path / "reports")


def put_transcript(ctx, run_id, events, agent="agent-b"):
    with TranscriptWriter(ctx.transcripts_dir / agent / f"{run_id}.jsonl", run_id, secrets=[]) as w:
        for name, fields in events:
            w.emit(name, **fields)


def put_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf-8")


def test_exit_code(ctx):
    ctx.steps = [step(None), step(0)]
    assert check(ctx, "exit_code", 0) == []
    assert check(ctx, "exit_code", {"step": 0, "code": 0}) != []  # step 0 was killed: exit_code None
    assert "expected 4" in check(ctx, "exit_code", 4)[0]
    assert check(Ctx(ctx.state_dir, ctx.transcripts_dir, ctx.reports_dir), "exit_code", 0) != []


def test_transcript_counts_events_of_the_latest_run(ctx):
    put_transcript(ctx, "b-aaaaaaaaaaaa-1", [("question", {})])
    put_transcript(ctx, "b-aaaaaaaaaaaa-2", [("question", {}), ("answer", {"answer": "yes"})])
    assert check(ctx, "transcript", {"run": "latest", "event": "question", "count": 1}) == []
    assert check(ctx, "transcript", {"run": "b-aaaaaaaaaaaa-1", "event": "answer", "count": 0}) == []
    assert check(ctx, "transcript", {"event": "answer", "count": 1, "where": {"answer": "no"}}) != []
    assert check(ctx, "transcript", {"event": "question", "count": 2}) != []
    assert "no agent-b run" in check(ctx, "transcript", {"run": "b-nope-1", "event": "x", "count": 0})[0]


OPS = [
    {"op_id": "upd-10", "kind": "update_computer", "computer_id": 10, "serial": "SN10"},
    {"op_id": "ticket-duplicate_serial", "kind": "ticket", "ticket_kind": "duplicate_serial",
     "items": [{"item_key": "D1|duplicate_serial"}, {"item_key": "D2|duplicate_serial"}]},
    {"op_id": "ticket-unknown_serial", "kind": "ticket", "ticket_kind": "unknown_serial",
     "items": [{"item_key": "U1|unknown_serial"}]},
]


def put_checkpoint(ctx, run_id, phase="done", statuses=("applied", "matched_existing", "matched_existing"), ops=OPS):
    put_transcript(ctx, run_id, [("run_start", {})])
    put_json(ctx.state_dir / "agent-b" / f"{run_id}.json",
             {"run_id": run_id, "phase": phase, "plan": ops, "ops": {o["op_id"]: {"status": s} for o, s in zip(ops, statuses)}})


def test_checkpoint_fields(ctx):
    put_checkpoint(ctx, "b-aaaaaaaaaaaa-1")
    ok = {"phase": "done", "update_ops": 1, "ticket_ops": 2, "has_ops_for": [10], "no_ops_for": [11, 12],
          "update_status_all_in": ["applied", "already_applied"], "ticket_status_all_in": ["matched_existing"],
          "ticket_serials": {"duplicate_serial": ["D1", "D2"], "unknown_serial": ["U1"]},
          "serial_only_in_tickets": {"duplicate_serial": ["D1", "D2"], "unknown_serial": ["U1"]}}
    assert check(ctx, "checkpoint", ok) == []
    assert check(ctx, "checkpoint", {"phase": "finalising"}) != []
    assert check(ctx, "checkpoint", {"no_ops_for": [10]}) != []
    assert check(ctx, "checkpoint", {"ticket_serials": {"duplicate_serial": ["D1"]}}) != []
    assert check(ctx, "checkpoint", {"serial_only_in_tickets": {"unknown_serial": ["SN10"]}}) != []  # SN10 is an update op


def test_checkpoint_field_targets_and_ticket_kinds(ctx):
    ops = [{**OPS[0], "target": {"states_id": 1}}, {**OPS[0], "op_id": "upd-11", "computer_id": 11, "target": {"states_id": 2, "users_id": 5}}, OPS[1], OPS[2]]
    put_checkpoint(ctx, "b-aaaaaaaaaaaa-1", ops=ops, statuses=("applied",) * 4)
    assert check(ctx, "checkpoint", {"field_targets": {"states_id": 2, "users_id": 1, "locations_id": 0},
                                     "ticket_kinds": ["unknown_serial", "duplicate_serial"]}) == []
    assert "set locations_id, expected 1" in check(ctx, "checkpoint", {"field_targets": {"locations_id": 1}})[0]
    assert "ticket kinds" in check(ctx, "checkpoint", {"ticket_kinds": ["duplicate_serial"]})[0]


def test_checkpoint_run_number_min(ctx):
    put_checkpoint(ctx, "b-aaaaaaaaaaaa-3")
    assert check(ctx, "checkpoint", {"run_number_min": 2}) == []
    assert check(ctx, "checkpoint", {"run_number_min": 4}) != []


def test_checkpoint_serial_in_two_kinds_fails(ctx):
    ops = [OPS[1], {"op_id": "ticket-unknown_serial", "kind": "ticket", "ticket_kind": "unknown_serial",
                    "items": [{"item_key": "D1|unknown_serial"}]}]
    put_checkpoint(ctx, "b-aaaaaaaaaaaa-1", ops=ops, statuses=("applied", "applied"))
    assert check(ctx, "checkpoint", {"serial_only_in_tickets": {"duplicate_serial": ["D1"]}}) != []


def test_report_agent_b_all_and_writes(ctx):
    put_transcript(ctx, "b-aaaaaaaaaaaa-1", [("run_start", {})])
    put_json(ctx.reports_dir / "agent-b" / "b-aaaaaaaaaaaa-1.json", {"writes": 0, "ops": [{"op_id": "a", "match": True}, {"op_id": "b", "match": True}]})
    assert check(ctx, "report", {"file": "audit", "all": "match == true", "writes": 0}) == []
    put_json(ctx.reports_dir / "agent-b" / "b-aaaaaaaaaaaa-1.json", {"writes": 3, "ops": [{"op_id": "a", "match": True}, {"op_id": "b", "match": False}]})
    msgs = check(ctx, "report", {"all": "match == true", "writes": 0})
    assert len(msgs) == 2 and "['b']" in msgs[1]


def a_report(rows, writes=0):
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"writes": writes, "counts": counts | {"rows": len(rows)}, "rows": rows}


def test_report_agent_a_rows_counts_and_expected_file(ctx, tmp_path):
    rows = [{"sheet": "Users", "row": 10, "status": "skipped_with_reason", "code": "MISSING_REQUIRED_FIELD", "resolve_hint": "fill in India > Engineering"},
            {"sheet": "Users", "row": 2, "status": "created"}]
    put_transcript(ctx, "a-20261210T100000Z", [("run_start", {})], agent="agent-a")
    put_json(ctx.reports_dir / "agent-a" / "a-20261210T100000Z.json", a_report(rows))
    exp = tmp_path / "exp.json"
    exp.write_text(json.dumps({"Users:10": "skipped_with_reason/MISSING_REQUIRED_FIELD", "Users:2": "created"}), encoding="utf-8")
    spec = {"agent": "agent-a", "counts": {"created": 1, "skipped_with_reason": 1},
            "rows": [{"sheet": "Users", "row": 10, "code": "MISSING_REQUIRED_FIELD", "hint_contains": "India > Engineering"}],
            "expected_file": str(exp)}
    assert check(ctx, "report", spec) == []
    assert check(ctx, "report", {"agent": "agent-a", "counts": {"created": 2}}) != []
    assert check(ctx, "report", {"agent": "agent-a", "rows": [{"sheet": "Users", "row": 10, "code": "CONFLICT"}]}) != []
    exp.write_text(json.dumps({"Users:10": "created"}), encoding="utf-8")
    assert "differ" in check(ctx, "report", {"agent": "agent-a", "expected_file": str(exp)})[0]


def test_report_rerun_of_requires_created_to_become_matched_and_skips_unchanged(ctx):
    first = [{"sheet": "Users", "row": 2, "status": "created"},
             {"sheet": "Users", "row": 9, "status": "skipped_with_reason", "code": "CONFLICT"}]
    second_ok = [{"sheet": "Users", "row": 2, "status": "matched_existing"},
                 {"sheet": "Users", "row": 9, "status": "skipped_with_reason", "code": "CONFLICT"}]
    put_transcript(ctx, "a-20261210T100000Z", [("run_start", {})], agent="agent-a")
    put_json(ctx.reports_dir / "agent-a" / "a-20261210T100000Z.json", a_report(first, writes=2))
    import time

    time.sleep(0.02)
    put_transcript(ctx, "a-20261210T110000Z", [("run_start", {})], agent="agent-a")
    put_json(ctx.reports_dir / "agent-a" / "a-20261210T110000Z.json", a_report(second_ok))
    spec = {"agent": "agent-a", "rerun_of": "first", "writes": 0}
    assert check(ctx, "report", spec) == []
    bad = second_ok[:1] + [{"sheet": "Users", "row": 9, "status": "created"}]
    put_json(ctx.reports_dir / "agent-a" / "a-20261210T110000Z.json", a_report(bad))
    assert check(ctx, "report", spec) != []


def test_server_log_forwarded_puts_per_op(ctx, tmp_path):
    log = tmp_path / "srv.jsonl"

    def write_log(puts):
        log.write_text("".join(json.dumps({"event": "write_forwarded", "method": m, "itemtype": t, "id": i}) + "\n" for m, t, i in puts), encoding="utf-8")

    base = [("run_start", {"server_log": str(log)}), ("op_start", {"op_id": "upd-7"}), ("op_result", {"op_id": "upd-7", "status": "applied"})]
    put_transcript(ctx, "b-aaaaaaaaaaaa-1", base)
    write_log([("PUT", "Computer", 7), ("POST", "Ticket", 1)])
    assert check(ctx, "server_log", {"rule": "forwarded_puts_per_op"}) == []
    write_log([("PUT", "Computer", 7), ("PUT", "Computer", 7)])
    assert "got 2 forwarded PUTs" in check(ctx, "server_log", {"rule": "forwarded_puts_per_op"})[0]
    write_log([("PUT", "Computer", 7), ("PUT", "Computer", 8)])
    assert "has no update op" in check(ctx, "server_log", {"rule": "forwarded_puts_per_op"})[0]


def test_server_log_extra_put_explained_by_unknown_or_unfinished_op(ctx, tmp_path):
    log1, log2 = tmp_path / "s1.jsonl", tmp_path / "s2.jsonl"
    put = json.dumps({"event": "write_forwarded", "method": "PUT", "itemtype": "Computer", "id": 7}) + "\n"
    log1.write_text(put, encoding="utf-8")
    log2.write_text(put, encoding="utf-8")
    # killed run (op_start, no op_result), then the resumed run (a second process, its own server log)
    events = [("run_start", {"server_log": str(log1)}), ("op_start", {"op_id": "upd-7"}),
              ("run_start", {"server_log": str(log2)}), ("op_start", {"op_id": "upd-7"}), ("op_result", {"op_id": "upd-7", "status": "already_applied"})]
    put_transcript(ctx, "b-aaaaaaaaaaaa-1", events)
    assert check(ctx, "server_log", {"rule": "forwarded_puts_per_op"}) == []
    # the same two PUTs with a clean op_start/op_result pair are NOT explained
    put_transcript(ctx, "b-bbbbbbbbbbbb-1", [("run_start", {"server_log": str(log1)}), ("run_start", {"server_log": str(log2)}),
                                             ("op_start", {"op_id": "upd-7"}), ("op_result", {"op_id": "upd-7", "status": "applied"})])
    assert check(ctx, "server_log", {"rule": "forwarded_puts_per_op", "run": "b-bbbbbbbbbbbb-1"}) != []
    # an `unknown` result explains one more
    put_transcript(ctx, "b-cccccccccccc-1", [("run_start", {"server_log": str(log1)}), ("run_start", {"server_log": str(log2)}),
                                             ("op_start", {"op_id": "upd-7"}), ("op_result", {"op_id": "upd-7", "status": "unknown"}),
                                             ("op_start", {"op_id": "upd-7"}), ("op_result", {"op_id": "upd-7", "status": "already_applied"})])
    assert check(ctx, "server_log", {"rule": "forwarded_puts_per_op", "run": "b-cccccccccccc-1"}) == []


def test_only_the_latest_lifetime_of_a_run_id_is_checked(ctx, tmp_path):
    # Same run id seen twice: an old lifetime (its server log is gone, as in a clean clone) and a new one that was
    # killed once and resumed. Only the new lifetime's logs and ops may be looked at.
    gone, log1, log2 = tmp_path / "gone.jsonl", tmp_path / "n1.jsonl", tmp_path / "n2.jsonl"
    put = json.dumps({"event": "write_forwarded", "method": "PUT", "itemtype": "Computer", "id": 7}) + "\n"
    log1.write_text(put, encoding="utf-8")
    log2.write_text(put, encoding="utf-8")
    old = [("run_start", {"resumed": False, "server_log": str(gone)}), ("op_start", {"op_id": "upd-3"}),
           ("op_result", {"op_id": "upd-3", "status": "applied"})]
    new = [("run_start", {"resumed": False, "server_log": str(log1)}), ("op_start", {"op_id": "upd-7"}),
           ("run_start", {"resumed": True, "server_log": str(log2)}), ("op_start", {"op_id": "upd-7"}),
           ("op_result", {"op_id": "upd-7", "status": "applied"})]
    put_transcript(ctx, "b-aaaaaaaaaaaa-1", old + new)
    assert check(ctx, "server_log", {"rule": "forwarded_puts_per_op"}) == []  # the old log is never opened
    # the resumed start belongs to the new lifetime, so its own log is still required
    log2.unlink()
    assert "does not exist" in check(ctx, "server_log", {"rule": "forwarded_puts_per_op"})[0]
    # an older lifetime's ops do not leak into the new one: upd-3 is not a planned op of the new lifetime
    log2.write_text(put, encoding="utf-8")
    log1.write_text(put + json.dumps({"event": "write_forwarded", "method": "PUT", "itemtype": "Computer", "id": 3}) + "\n", encoding="utf-8")
    assert "which has no update op" in check(ctx, "server_log", {"rule": "forwarded_puts_per_op"})[0]


def test_mcp_expectation_and_proxy_delta(ctx):
    calls = []

    def fake(role, tool, args):
        calls.append((role, tool, args))
        return {"status": "refused", "code": "OUT_OF_SCOPE"}, 0

    ctx.mcp = fake
    spec = {"role": "inventory", "tool": "list_users", "args": {"entity_path": "Root > Acme > Europe"},
            "expect": {"status": "refused", "code": "OUT_OF_SCOPE"}}
    assert check(ctx, "mcp", spec) == [] and check(ctx, "proxy_calls_delta", {"equals": 0}) == []
    ctx.mcp = lambda r, t, a: ({"status": "refused", "code": "OUT_OF_SCOPE"}, 3)
    check(ctx, "mcp", spec)
    assert "3 API call" in check(ctx, "proxy_calls_delta", {"equals": 0})[0]
    assert check(Ctx(ctx.state_dir, ctx.transcripts_dir, ctx.reports_dir), "proxy_calls_delta", {"equals": 0}) != []
    ctx.mcp = lambda r, t, a: ({"status": "ok"}, 0)
    assert "expected 'refused'" in check(ctx, "mcp", spec)[0]


def _ticket(i, marker, items, followups=()):
    return {"id": i, "title": "t", "marker": marker, "kind": "k", "items_markers": list(items), "followups": list(followups)}


def test_mcp_counts_reconitems_markers_too(ctx):
    key, a, b = "RECONKEY-" + "a" * 16, "RECONITEMS-" + "1" * 16, "RECONITEMS-" + "2" * 16
    one = {"status": "ok", "result": {"tickets": [_ticket(1, key, [a, b])]}}
    two = {"status": "ok", "result": {"tickets": [one["result"]["tickets"][0], _ticket(2, "RECONKEY-" + "c" * 16, [a])]}}
    spec = {"role": "inventory", "tool": "list_discrepancy_tickets", "each_marker_count": 1}
    ctx.mcp = lambda r, t, x: (one, 0)
    assert check(ctx, "mcp", spec) == []
    ctx.mcp = lambda r, t, x: (two, 0)  # the same items marker on two tickets
    assert a in check(ctx, "mcp", spec)[0]


def test_mcp_each_marker_count(ctx):
    def tickets(markers):
        return {"status": "ok", "result": {"tickets": [_ticket(i, m, []) for i, m in enumerate(markers)], "empty_verified": not markers}}

    a, b = "RECONKEY-" + "a" * 16, "RECONKEY-" + "b" * 16
    ctx.mcp = lambda r, t, x: (tickets([a, b]), 0)
    spec = {"role": "inventory", "tool": "list_discrepancy_tickets", "each_marker_count": 1}
    assert check(ctx, "mcp", spec) == []
    ctx.mcp = lambda r, t, x: (tickets([a, a, b]), 0)
    assert "not seen exactly 1" in check(ctx, "mcp", spec)[0]
    ctx.mcp = lambda r, t, x: (tickets([]), 0)
    assert "no RECONKEY" in check(ctx, "mcp", spec)[0]


def test_a_malformed_spec_is_a_failure_not_a_crash(ctx):
    put_transcript(ctx, "b-aaaaaaaaaaaa-1", [("run_start", {})])
    put_json(ctx.reports_dir / "agent-b" / "b-aaaaaaaaaaaa-1.json", {"writes": 0, "ops": [{"op_id": "a", "match": True}]})
    msgs = check(ctx, "transcript", {"event": "run_start", "where": 5})
    assert len(msgs) == 1 and msgs[0].startswith("transcript: could not evaluate")
    msgs = check(ctx, "report", {"all": "nonsense"})
    assert len(msgs) == 1 and "unsupported expression" in msgs[0]
    assert check(ctx, "transcript", {"count": 1}) [0].startswith("transcript: could not evaluate")  # no 'event' key


# ---- golden 09 / 10 assertions: expiry probe, role tool lists, /version -------------------------------

class FakeLive:
    """A stand-in for harness.golden.LiveMcp: scripted answers, and a server log the test appends `reinit` events to."""

    def __init__(self, tmp_path, answers, reinit_on=(), tools=None, url=None):
        self.answers, self.calls, self.reinit_on = list(answers), 0, set(reinit_on)
        self.log = tmp_path / "server.jsonl"
        self.log.write_text("", encoding="utf-8")
        self._tools, self._url = tools or {}, url

    def __call__(self, role, tool, args):
        self.calls += 1
        if self.calls in self.reinit_on:
            with open(self.log, "a", encoding="utf-8") as f:
                f.write(json.dumps({"event": "reinit", "reason": "expired"}) + "\n")
        i = min(self.calls - 1, len(self.answers) - 1)
        return self.answers[i], 0

    def list_tools(self, role):
        return self._tools[role]

    def server_url(self, role):
        return self._url

    def log_path(self, role):
        return self.log


EMPTY_OK = {"status": "ok", "result": {"groups": [], "total": 0, "empty_verified": True}}
EMPTY_UNVERIFIED = {"status": "ok", "result": {"groups": [], "total": 0, "empty_verified": False}}
NOT_EMPTY = {"status": "ok", "result": {"groups": [{"id": 1}], "total": 1, "empty_verified": False}}
PROBE = {"expiry_probe": {"max": 5, "candidates": [{"role": "onboarding", "tool": "list_groups", "args": {}}]}}


def test_expiry_probe_passes_when_the_reinit_call_still_answers_a_verified_empty(ctx, tmp_path):
    ctx.mcp = FakeLive(tmp_path, [EMPTY_OK], reinit_on={3})  # call 1 discovers, calls 2.. probe; the reinit is in call 3
    assert check(ctx, "mcp", PROBE) == []


def test_expiry_probe_fails_when_the_reinit_call_lost_the_verification(ctx, tmp_path):
    live = FakeLive(tmp_path, [EMPTY_OK, EMPTY_OK, {"status": "ok", "result": {"groups": [], "empty_verified": False}}], reinit_on={3})
    ctx.mcp = live
    (msg,) = check(ctx, "mcp", PROBE)
    assert "not verified" in msg


def test_expiry_probe_fails_when_the_reinit_call_ended_in_a_refusal(ctx, tmp_path):
    refusal = {"status": "refused", "code": "UPSTREAM_UNAVAILABLE", "reason": "x", "resolve_hint": "", "details": {}}
    ctx.mcp = FakeLive(tmp_path, [EMPTY_OK, EMPTY_OK, refusal], reinit_on={3})
    (msg,) = check(ctx, "mcp", PROBE)
    assert "re-initialised" in msg and "UPSTREAM_UNAVAILABLE" in msg


def test_expiry_probe_fails_when_no_expiry_is_ever_logged(ctx, tmp_path):
    ctx.mcp = FakeLive(tmp_path, [EMPTY_OK])
    assert "no session expiry was logged in 5 calls" in check(ctx, "mcp", PROBE)[0]


def test_expiry_probe_skips_when_no_candidate_is_empty(ctx, tmp_path):
    ctx.mcp = FakeLive(tmp_path, [NOT_EMPTY])
    (msg,) = check(ctx, "mcp", PROBE)
    assert msg.startswith("SKIP: ") and "none of the candidate listings is empty" in msg


def test_expiry_probe_rejects_an_unverified_empty_at_discovery(ctx, tmp_path):
    ctx.mcp = FakeLive(tmp_path, [EMPTY_UNVERIFIED])
    assert "without empty_verified" in check(ctx, "mcp", PROBE)[0]


def test_list_tools_must_match_exactly_and_in_any_order(ctx, tmp_path):
    ctx.mcp = FakeLive(tmp_path, [], tools={"inventory": ["b", "a"]})
    assert check(ctx, "mcp", {"role": "inventory", "list_tools": ["a", "b"]}) == []
    assert "lists ['a', 'b'], expected ['a', 'b', 'c']" in check(ctx, "mcp", {"role": "inventory", "list_tools": ["a", "b", "c"]})[0]


def test_version_must_equal_git_head(ctx, tmp_path, monkeypatch):
    import harness.assertions as A

    monkeypatch.setattr(A, "_git_head", lambda: "abc123")
    monkeypatch.setattr(A, "_server_version", lambda url: {"commit": "abc123"})
    ctx.mcp = FakeLive(tmp_path, [], url="http://127.0.0.1:1")
    spec = {"role": "inventory", "version_equals_git_head": True}
    assert check(ctx, "mcp", spec) == []
    monkeypatch.setattr(A, "_server_version", lambda url: {"commit": "def456"})
    msg = check(ctx, "mcp", spec)[0]
    assert "/version says def456" in msg and "launch checkout" in msg and "assumes the server was launched by connect()" in msg
    ctx.mcp = FakeLive(tmp_path, [], url=None)  # a client without a URL cannot prove it, and must not pass
    assert "no server URL" in check(ctx, "mcp", spec)[0]


def test_git_head_is_read_in_the_servers_launch_checkout(monkeypatch):
    import subprocess

    import harness.assertions as A
    from mcp_server.version import REPO_ROOT

    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(cmd, 0, stdout="abc\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert A._git_head() == "abc" and seen["cwd"] == REPO_ROOT


# ---- audit review: per-ticket duplicates, interrupted ops, Agent A user POSTs --------------------------------------

def test_a_marker_twice_in_one_ticket_fails_even_when_only_one_ticket_carries_it(ctx):
    key, m = "RECONKEY-" + "a" * 16, "RECONITEMS-" + "1" * 16
    twice = _ticket(1, key, [], followups=[{"id": 1, "items_marker": m}, {"id": 2, "items_marker": m}])
    ctx.mcp = lambda r, t, x: ({"status": "ok", "result": {"tickets": [twice]}}, 0)
    msgs = check(ctx, "mcp", {"role": "inventory", "tool": "list_discrepancy_tickets", "each_marker_count": 1})
    assert any(f"items marker {m} is present 2 times in ticket 1" in x for x in msgs)
    once = _ticket(1, key, [], followups=[{"id": 1, "items_marker": m}])
    ctx.mcp = lambda r, t, x: ({"status": "ok", "result": {"tickets": [once]}}, 0)
    assert check(ctx, "mcp", {"role": "inventory", "tool": "list_discrepancy_tickets", "each_marker_count": 1}) == []


def ev(name, **f):
    return {"event": name, **f}


def test_interrupted_ops_name_how_far_each_killed_op_got():
    from harness.assertions import interrupted_ops

    events = [
        ev("run_start"),
        ev("op_start", op_id="upd-1", kind="update_computer"), ev("tool_call", tool="update_computer"),
        ev("tool_result", tool="update_computer"), ev("op_result", op_id="upd-1", status="applied"),
        ev("op_start", op_id="upd-2", kind="update_computer"), ev("tool_call", tool="update_computer"),  # killed: sent, no answer
        ev("run_start"),  # the restart
        ev("op_start", op_id="upd-2", kind="update_computer"), ev("tool_call", tool="update_computer"),
        ev("tool_result", tool="update_computer"), ev("op_result", op_id="upd-2", status="already_applied"),
        ev("op_start", op_id="ticket-a", kind="ticket"),  # killed: before the call
        ev("run_start"),
        ev("op_start", op_id="ticket-a", kind="ticket"), ev("tool_call", tool="ensure_discrepancy_ticket"),
        ev("tool_result", tool="ensure_discrepancy_ticket"),  # killed: answered, not recorded
        ev("run_start"),
        ev("op_start", op_id="ticket-a", kind="ticket"), ev("tool_call", tool="ensure_discrepancy_ticket"),
        ev("tool_result", tool="ensure_discrepancy_ticket"), ev("op_result", op_id="ticket-a", status="matched_existing"),
    ]
    assert interrupted_ops(events) == [
        {"op_id": "upd-2", "kind": "update_computer", "where": "tool call sent, no answer"},
        {"op_id": "ticket-a", "kind": "ticket", "where": "before the tool call"},
        {"op_id": "ticket-a", "kind": "ticket", "where": "answered, not recorded"},
    ]
    assert interrupted_ops(events[:5]) == [] and interrupted_ops([]) == []


def test_interrupted_assertion_passes_with_evidence_and_fails_by_name_when_a_kill_missed(ctx):
    put_transcript(ctx, "b-aaaaaaaaaaaa-1", [
        ("run_start", {}), ("op_start", {"op_id": "upd-1", "kind": "update_computer"}),
        ("tool_call", {"tool": "update_computer", "args": {}}),
        ("run_start", {}), ("op_start", {"op_id": "upd-1", "kind": "update_computer"}),
        ("op_result", {"op_id": "upd-1", "status": "already_applied"}),
    ])
    assert check(ctx, "transcript", {"run": "latest", "interrupted": [{"kind": "update_computer"}]}) == []
    assert ctx.notes == ["interrupted update_computer: upd-1 (tool call sent, no answer)"]
    (msg,) = check(ctx, "transcript", {"run": "latest", "interrupted": [{"kind": "ticket"}]})
    assert "did not interrupt any ticket op" in msg and "the window was missed" in msg and "upd-1" in msg


def put_server_log(path, events):
    path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")


def agent_a_world(ctx, created_users, user_posts):
    log = ctx.reports_dir.parent / "server-a.jsonl"
    put_server_log(log, [{"event": "write_forwarded", "method": "POST", "itemtype": "User", "id": None}] * user_posts
                   + [{"event": "write_forwarded", "method": "POST", "itemtype": "Location", "id": None}] * 5
                   + [{"event": "write_forwarded", "method": "PUT", "itemtype": "User", "id": 3}])
    put_transcript(ctx, "a-20261211T000000Z", [("run_start", {"server_log": str(log)})], agent="agent-a")
    put_json(ctx.reports_dir / "agent-a" / "a-20261211T000000Z.json",
             {"rows": [{"sheet": "Users", "row": i, "status": "created"} for i in range(created_users)]
                      + [{"sheet": "Users", "row": 90, "status": "skipped_with_reason", "code": "GLPI_RIGHT_MISSING"},
                         {"sheet": "Locations", "row": 2, "status": "created"}]})


def test_user_posts_must_equal_created_users_rows(ctx):
    spec = {"rule": "forwarded_user_posts_equal_created", "agent": "agent-a"}
    agent_a_world(ctx, created_users=4, user_posts=4)
    assert check(ctx, "server_log", spec) == []
    assert ctx.notes == ["forwarded POST /User: 4; Users rows created in the report: 4"]


def test_an_extra_user_post_is_caught_even_though_the_report_row_says_skipped(ctx):
    agent_a_world(ctx, created_users=4, user_posts=7)  # three Technician accounts written although the report says skipped
    (msg,) = check(ctx, "server_log", {"rule": "forwarded_user_posts_equal_created", "agent": "agent-a"})
    assert "7 forwarded POST /User event(s) but the report has 4 created Users row(s)" in msg


def test_user_posts_rule_names_a_missing_server_log(ctx):
    put_transcript(ctx, "a-20261211T000000Z", [("run_start", {})], agent="agent-a")
    put_json(ctx.reports_dir / "agent-a" / "a-20261211T000000Z.json", {"rows": []})
    (msg,) = check(ctx, "server_log", {"rule": "forwarded_user_posts_equal_created", "agent": "agent-a"})
    assert "no run_start names a server log" in msg


def test_report_row_no_glpi_id(ctx):
    put_json(ctx.reports_dir / "agent-a" / "a-1.json", {"writes": 0, "rows": [
        {"sheet": "Users", "row": 3, "status": "skipped_with_reason", "code": "GLPI_RIGHT_MISSING"},
        {"sheet": "Users", "row": 20, "status": "skipped_with_reason", "code": "GLPI_RIGHT_MISSING", "glpi_id": 55}]})
    put_transcript(ctx, "a-1", [("run_start", {})], agent="agent-a")
    ok_row = {"sheet": "Users", "row": 3, "status": "skipped_with_reason", "code": "GLPI_RIGHT_MISSING", "no_glpi_id": True}
    assert check(ctx, "report", {"agent": "agent-a", "rows": [ok_row]}) == []
    (msg,) = check(ctx, "report", {"agent": "agent-a", "rows": [{**ok_row, "row": 20}]})
    assert "carries glpi_id 55" in msg
