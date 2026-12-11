"""The whole run on the stateful fake: decline, finalise, rerun, kill and resume, refusals, exit codes."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from agents.agent_b.runner import Config, run
from agents.common.transcript import read_transcript

ROOT = Path(__file__).resolve().parents[2]
ENTITY = "Root > Acme > India > Engineering"


class Harness:
    def __init__(self, tmp_path, glpi_cls, computers, maps):
        self.tmp = tmp_path
        self.glpi = glpi_cls(computers, maps=maps)
        self.client = self.glpi.client()  # the shared FakeClient over the stateful fake
        self.connects = 0
        self.stderr = io.StringIO()

    def cfg(self, **kw) -> Config:
        base = dict(csv_path=ROOT / "inventory.csv", state_dir=self.tmp / "state", transcripts_dir=self.tmp / "transcripts",
                    reports_dir=self.tmp / "reports", logs_dir=self.tmp / "logs", entity=ENTITY)
        base.update(kw)
        return Config(**base)

    def connect(self, role, entity, *, log_file):
        self.connects += 1
        assert role == "inventory" and entity == ENTITY
        return self.client

    def run(self, **kw) -> int:
        stdin = kw.pop("stdin", None)
        self.stderr = io.StringIO()
        self.stdout = io.StringIO()
        return run(self.cfg(**kw), self.connect, stdin=stdin, stdout=self.stdout, stderr=self.stderr)

    def transcript(self, run_id=None):
        files = sorted((self.tmp / "transcripts" / "agent-b").glob("*.jsonl"))
        path = next(f for f in files if run_id is None or f.stem == run_id)
        return read_transcript(path).events

    def runs(self):
        return sorted(p.stem for p in (self.tmp / "state" / "agent-b").glob("*.json"))

    def checkpoint(self, run_id):
        return json.loads((self.tmp / "state" / "agent-b" / f"{run_id}.json").read_text(encoding="utf-8"))

    def report(self, run_id):
        return json.loads((self.tmp / "reports" / "agent-b" / f"{run_id}.json").read_text(encoding="utf-8"))


@pytest.fixture
def h(tmp_path, glpi_cls, computers, maps_fail_closed):
    # Contract v3.1: T1 failed, so the real server proves no location and the plan is the 16-op column.
    return Harness(tmp_path, glpi_cls, computers, maps_fail_closed)


def count(events, name):
    return sum(1 for e in events if e["event"] == name)


def test_decline_writes_nothing_and_asks_once(h):
    assert h.run(answer="no") == 2
    (rid,) = h.runs()
    ev = h.transcript()
    assert count(ev, "question") == 1 and count(ev, "answer") == 1
    assert ev[0]["event"] == "run_start" and ev[-1] == ev[-1] | {"event": "run_end", "exit_code": 2}
    assert h.checkpoint(rid)["phase"] == "declined" and h.checkpoint(rid)["approval"]["answer"] == "no"
    rep = h.report(rid)
    assert rep["writes"] == 0 and rep["planned_update_ops"] == 16 and rep["phase"] == "declined"
    assert h.glpi.writes == 0 and h.client.closed
    assert not any(t == "update_computer" or t == "ensure_discrepancy_ticket" for t, _ in h.glpi.calls)


def test_yes_run_finalises_audits_and_ends_done(h, computers):
    assert h.run(answer="yes") == 0
    (rid,) = h.runs()
    cp = h.checkpoint(rid)
    assert cp["phase"] == "done" and cp["approval"]["source"] == "flag"
    ev = h.transcript()
    assert count(ev, "question") == 1 and count(ev, "op_start") == count(ev, "op_result") == 22
    assert [e["event"] for e in ev if e["event"] in ("run_start", "report_written", "run_end")] == ["run_start", "report_written", "run_end"]
    assert ev[-1]["exit_code"] == 0
    rep = h.report(rid)
    assert rep["all_match"] is True and rep["writes"] == 22 and len(rep["ops"]) == 22
    assert (h.tmp / "reports" / "agent-b" / f"{rid}.md").exists()
    assert all(n == 1 for n in h.glpi.puts.values()) and len(h.glpi.puts) == 16


def test_run_start_records_the_server_log_and_args_without_secrets(h):
    h.run(answer="no")
    start = h.transcript()[0]
    assert start["event"] == "run_start" and start["role"] == "inventory" and start["entity"] == ENTITY
    assert start["server_log"].endswith(".jsonl") and start["args"]["answer"] == "no" and start["resumed"] is False
    # events made before the run_id was known (session_info) come right after run_start
    assert [e["event"] for e in h.transcript()[1:3]] == ["tool_call", "tool_result"]


def test_rerun_after_done_is_a_new_run_with_no_updates_and_matched_tickets(h):
    assert h.run(answer="yes") == 0
    puts_before, posts_before = dict(h.glpi.puts), h.glpi.posts
    assert h.run(answer="yes") == 0
    first, second = h.runs()
    assert second.endswith("-2") and first.endswith("-1")
    cp = h.checkpoint(second)
    assert not [o for o in cp["plan"] if o["kind"] == "update_computer"]  # golden 07: 0 update ops
    assert {s["status"] for s in cp["ops"].values()} == {"matched_existing"}
    assert h.glpi.puts == puts_before and h.glpi.posts == posts_before
    assert h.report(second)["writes"] == 0
    assert count(h.transcript(second), "question") == 1  # its own single question


def test_kill_mid_updates_then_restart_resumes_the_same_run_and_never_reasks(h):
    state = {"n": 0}

    def after_write(tool, args):
        state["n"] += 1
        if state["n"] == 6:
            raise h.glpi.Kill()

    h.glpi.after_write = after_write
    with pytest.raises(h.glpi.Kill):
        h.run(answer="yes")
    (rid,) = h.runs()
    assert h.checkpoint(rid)["phase"] == "finalising"
    killed = h.transcript()
    assert count(killed, "run_end") == 0  # a killed run leaves no run_end
    assert count(killed, "op_start") == 6 and count(killed, "op_result") == 5  # op_start without op_result

    h.glpi.after_write = None
    assert h.run() == 0  # no --answer: it must not need one
    assert h.runs() == [rid]
    ev = h.transcript()
    assert count(ev, "question") == 1 and count(ev, "answer") == 1
    assert count(ev, "run_start") == 2 and ev[-1]["event"] == "run_end"
    assert [e["resumed"] for e in ev if e["event"] == "run_start"] == [False, True]
    assert h.checkpoint(rid)["phase"] == "done"
    assert all(n == 1 for n in h.glpi.puts.values())  # the 6th write was found already applied, not repeated
    assert all(len(h.glpi.tickets_of(k)) == 1 for k in {t["kind"] for t in h.glpi.tickets})
    assert h.report(rid)["all_match"] is True


def test_kill_while_waiting_for_the_answer_shows_the_same_plan_and_keeps_one_question(h):
    class Dies:
        def readline(self):
            raise h.glpi.Kill()

    with pytest.raises(h.glpi.Kill):
        h.run(stdin=Dies())
    (rid,) = h.runs()
    assert h.checkpoint(rid)["phase"] == "asked" and h.checkpoint(rid)["approval"] is None
    assert h.run(stdin=io.StringIO("yes\n")) == 0
    ev = h.transcript()
    assert count(ev, "question") == 1  # shown twice, recorded once
    answers = [e for e in ev if e["event"] == "answer"]
    assert [(a["answer"], a["source"]) for a in answers] == [("yes", "stdin")]
    assert h.checkpoint(rid)["phase"] == "done" and h.runs() == [rid]


def test_stdin_answer_other_than_yes_declines(h):
    assert h.run(stdin=io.StringIO("y\n")) == 2
    assert h.glpi.writes == 0
    assert [e["answer"] for e in h.transcript() if e["event"] == "answer"] == ["no"]


def test_declined_plan_can_be_put_again_only_as_a_new_run(h):
    assert h.run(answer="no") == 2
    assert h.run(answer="yes") == 0
    first, second = h.runs()
    assert (h.checkpoint(first)["phase"], h.checkpoint(second)["phase"]) == ("declined", "done")


def test_unknown_ops_left_over_end_with_exit_4_and_a_resumable_run(h):
    real = h.glpi.call

    def lossy(tool, args):
        if tool == "ensure_discrepancy_ticket" and args["kind"] == "unmapped_state":
            h.glpi.calls.append((tool, args))
            return {"status": "unknown", "reason": "504 injected_timeout", "glpi_id": None, "safe_to_retry": True}
        return real(tool, args)

    h.glpi.call = lossy
    assert h.run(answer="yes") == 4
    (rid,) = h.runs()
    assert h.checkpoint(rid)["phase"] == "finalising" and h.transcript()[-1]["exit_code"] == 4
    assert h.report(rid)["all_match"] is False  # the audit shows the missing ticket
    h.glpi.call = real
    assert h.run() == 0 and h.checkpoint(rid)["phase"] == "done" and h.runs() == [rid]


def test_csv_for_another_entity_is_refused_before_any_connection(h, tmp_path):
    bad = tmp_path / "other.csv"
    bad.write_text("# Entity: Root > Acme > Europe\nSerial*,State*\nS1,Certified\n", encoding="utf-8")
    assert h.run(csv_path=bad, answer="yes") == 3
    assert "OUT_OF_SCOPE" in h.stderr.getvalue() and h.connects == 0


def test_unreadable_csv_is_refused(h, tmp_path):
    assert h.run(csv_path=tmp_path / "missing.csv") == 3 and h.connects == 0
    assert "cannot read the CSV" in h.stderr.getvalue()


def test_server_entity_mismatch_is_refused_with_no_writes(h):
    h.glpi.entity_path = "Root > Acme > India"
    assert h.run(answer="yes") == 3
    assert h.glpi.writes == 0 and "OUT_OF_SCOPE" in h.stderr.getvalue() and h.client.closed


def test_read_tool_failure_exits_1_and_still_writes_run_end(h):
    real = h.glpi.call

    def broken(tool, args):
        if tool == "list_computers":
            return {"status": "refused", "code": "UPSTREAM_UNAVAILABLE", "reason": "502 injected_502 x4", "resolve_hint": "retry", "details": {}}
        return real(tool, args)

    h.glpi.call = broken
    assert h.run(answer="yes") == 1
    assert "UPSTREAM_UNAVAILABLE" in h.stderr.getvalue()
    assert h.transcript()[-1] == h.transcript()[-1] | {"event": "run_end", "exit_code": 1}
    assert h.glpi.writes == 0 and h.runs() == []  # nothing planned, nothing to resume


def test_an_unverified_empty_computer_list_is_not_treated_as_none(h):
    real = h.glpi.call

    def empty(tool, args):
        if tool == "list_computers":
            return {"status": "ok", "result": {"computers": [], "total": 0}}  # no empty_verified
        return real(tool, args)

    h.glpi.call = empty
    assert h.run(answer="yes") == 1 and "did not verify" in h.stderr.getvalue()
    assert h.glpi.writes == 0


def test_changed_csv_starts_an_independent_run(h, tmp_path):
    h.run(answer="no")
    other = tmp_path / "second.csv"
    other.write_text((ROOT / "inventory.csv").read_text(encoding="utf-8") + "5CG2307X13,ENG-LT-001,,,Certified,\n", encoding="utf-8")
    h.run(csv_path=other, answer="no")
    a, b = h.runs()
    assert a.split("-")[1] != b.split("-")[1]


def test_a_server_that_cannot_start_is_one_sanitised_line_and_exit_1(h):
    def boom(role, entity, *, log_file):
        raise RuntimeError("server did not answer /version in 30s\nTraceback with GLPI_API_TOKEN_INVENTORY=abc")

    code = run(h.cfg(answer="yes"), boom, stdin=None, stdout=io.StringIO(), stderr=h.stderr)
    assert code == 1
    msg = h.stderr.getvalue()
    assert "could not be started (RuntimeError): server did not answer /version in 30s" in msg
    assert "Traceback" not in msg and "abc" not in msg  # only the first line, never the rest
    assert not (h.tmp / "state").exists()


def test_a_readback_conflict_shows_in_the_audit_and_the_run_still_ends_done(h):
    # Contract 4.3: the PUT was committed but GLPI lists another value. The op is a final `conflict` with written true,
    # the audit says the record does not match, and nothing is re-sent on a second start.
    victim = next(i for i, c in h.glpi.computers.items() if c["states_id"] == 2)
    h.glpi.readback_wrong.add(victim)
    assert h.run(answer="yes") == 0
    (rid,) = h.runs()
    op = next(o for o in h.report(rid)["ops"] if o.get("computer_id") == victim)
    assert (op["status"], op["written"], op["match"]) == ("conflict", True, False)
    assert h.report(rid)["all_match"] is False
    assert "conflict (written: true)" in (h.tmp / "reports" / "agent-b" / f"{rid}.md").read_text(encoding="utf-8")
    ev = h.transcript(rid)
    res = next(e for e in ev if e["event"] == "op_result" and e["op_id"] == f"upd-{victim}")
    assert res["status"] == "conflict" and res["written"] is True and res["glpi_id"] == victim
    assert h.glpi.puts[victim] == 1
    # Exit stays 0, so the run says it plainly: on the console, in the .md and as a count the goldens can assert.
    assert rep_ok(h, rid)["written_not_matching"] == 1 and rep_ok(h, rid)["written_not_matching_computers"] == [victim]
    assert f"1 op written but not matching the plan (computer {victim}): see the audit" in h.stdout.getvalue()
    assert f"**WARNING: 1 op written but not matching the plan (computer {victim})" in (h.tmp / "reports" / "agent-b" / f"{rid}.md").read_text(encoding="utf-8")
    assert any(e["event"] == "report_written" and e.get("written_not_matching") == 1 for e in ev)


def rep_ok(h, rid):
    return h.report(rid)


def test_a_clean_run_prints_its_summary_and_no_warning(h):
    assert h.run(answer="yes") == 0
    (rid,) = h.runs()
    assert h.report(rid)["written_not_matching"] == 0 and h.report(rid)["written_not_matching_computers"] == []
    out = h.stdout.getvalue()
    assert f"run {rid}: done; ops " in out and "writes 22" in out and "written but not matching" not in out
    assert "WARNING" not in (h.tmp / "reports" / "agent-b" / f"{rid}.md").read_text(encoding="utf-8")


def test_the_report_assertion_can_check_the_written_not_matching_count(h, tmp_path):
    from harness.assertions import Ctx, check

    h.glpi.readback_wrong.add(next(i for i, c in h.glpi.computers.items() if c["states_id"] == 2))
    assert h.run(answer="yes") == 0
    ctx = Ctx(state_dir=h.tmp / "state", transcripts_dir=h.tmp / "transcripts", reports_dir=h.tmp / "reports")
    assert check(ctx, "report", {"agent": "agent-b", "fields": {"written_not_matching": 1}}) == []
    (msg,) = check(ctx, "report", {"agent": "agent-b", "fields": {"written_not_matching": 0}})
    assert "written_not_matching is 1, expected 0" in msg


def test_audit_readback_failure_after_done_says_finalise_is_complete(h):
    real = h.glpi.call
    seen = {"list_computers": 0}

    def broken(tool, args):
        if tool == "list_computers":
            seen["list_computers"] += 1
            if seen["list_computers"] >= 2:  # the first is the plan's read; every later one (the audit readback and its retries) fails
                return {"status": "refused", "code": "UPSTREAM_UNAVAILABLE", "reason": "502 injected_502 x4", "resolve_hint": "retry", "details": {}}
        return real(tool, args)

    h.glpi.call = broken
    assert h.run(answer="yes") == 1  # exit stays 1 (contract 9.1 unchanged)
    (rid,) = h.runs()
    assert h.checkpoint(rid)["phase"] == "done"
    out = h.stdout.getvalue()
    assert "finalise is complete, the checkpoint is done" in out and "only the audit report is missing" in out
    assert "audit readback failed after 3 tries" in h.stderr.getvalue() and "UPSTREAM_UNAVAILABLE" in h.stderr.getvalue()
    assert seen["list_computers"] == 1 + 3  # the plan's read, then the audit's three tries
    assert not (h.tmp / "reports" / "agent-b" / f"{rid}.json").exists()
    ev = h.transcript(rid)
    assert any(e["event"] == "report_written" and e.get("kind") == "audit_failed" and e.get("path") is None for e in ev) and ev[-1] == ev[-1] | {"event": "run_end", "exit_code": 1}
    # The rerun is a new run that changes nothing and writes the audit.
    h.glpi.call = real
    assert h.run(answer="yes") == 0
    assert len(h.runs()) == 2 and h.glpi.writes == 22


def test_audit_readback_is_retried_so_one_injected_fault_does_not_end_a_finished_run_in_exit_1(h):
    # Audit finding 4: reads are safe to repeat. One failing read of each of the three audit reads still ends exit 0.
    real = h.glpi.call
    failed: set[str] = set()
    audit_phase = {"on": False}

    def flaky(tool, args):
        if tool == "update_computer" or tool == "ensure_discrepancy_ticket":
            audit_phase["on"] = True  # after the first write we are past planning
        if audit_phase["on"] and tool in ("list_computers", "list_discrepancy_tickets", "session_info") and tool not in failed:
            failed.add(tool)
            return {"status": "refused", "code": "UPSTREAM_UNAVAILABLE", "reason": "502 injected_502", "resolve_hint": "retry", "details": {}}
        return real(tool, args)

    h.glpi.call = flaky
    assert h.run(answer="yes") == 0
    (rid,) = h.runs()
    assert failed == {"list_computers", "list_discrepancy_tickets", "session_info"}
    assert h.report(rid)["all_match"] is True and h.report(rid)["writes"] == 22


SECRET = "tok-very-secret-0123456789"


def test_stderr_never_carries_a_secret_or_a_traceback(h, monkeypatch):
    # Audit finding 3: the harness commits stderr into test-output/golden/*.txt.
    monkeypatch.setenv("GLPI_API_TOKEN_INVENTORY", SECRET)
    real = h.glpi.call

    def explode(tool, args):
        if tool == "list_computers":
            raise ValueError(f"unexpected body for token {SECRET}\nsecond line {SECRET}")
        return real(tool, args)

    h.glpi.call = explode
    assert h.run(answer="yes") == 1
    msg = h.stderr.getvalue()
    assert SECRET not in msg and "Traceback" not in msg and "File \"" not in msg
    assert msg.count("\n") == 1  # one line
    assert msg.startswith("internal error (ValueError) at test_runner.py:") and "[REDACTED]" in msg


def test_a_tool_problem_line_and_the_connect_failure_line_are_masked_too(h, monkeypatch):
    monkeypatch.setenv("GLPI_API_TOKEN_INVENTORY", SECRET)
    real = h.glpi.call

    def refuse(tool, args):
        if tool == "list_computers":
            return {"status": "refused", "code": "UPSTREAM_UNAVAILABLE", "reason": f"echoed {SECRET}", "resolve_hint": "", "details": {}}
        return real(tool, args)

    h.glpi.call = refuse
    assert h.run(answer="yes") == 1
    assert SECRET not in h.stderr.getvalue() and "[REDACTED]" in h.stderr.getvalue()

    def boom(role, entity, *, log_file):
        raise RuntimeError(f"cannot start with {SECRET}")

    err = io.StringIO()
    assert run(h.cfg(answer="yes"), boom, stdin=None, stdout=io.StringIO(), stderr=err) == 1
    assert SECRET not in err.getvalue() and "[REDACTED]" in err.getvalue()
