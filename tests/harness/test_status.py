from __future__ import annotations

import json

from agents.agent_b.checkpoint import CheckpointStore
from agents.common.transcript import TranscriptWriter
from harness.__main__ import main
from harness.status import collect_runs, last_bad_envelope, run_status


def _dirs(tmp_path):
    return tmp_path / "state", tmp_path / "transcripts", tmp_path / "reports"


def test_status_lists_agent_b_runs_with_counts_and_paths(tmp_path, tiny_plan):
    state, tr, rep = _dirs(tmp_path)
    cp = CheckpointStore(state).create("Root > Acme > India > Engineering", 4, "c" * 64, tiny_plan)
    cp.record_op(cp.ops_plan[0]["op_id"], "applied")
    with TranscriptWriter(tr / "agent-b" / f"{cp.run_id}.jsonl", cp.run_id, secrets=[]) as w:
        w.emit("run_start", agent="agent-b")
    (rep / "agent-b").mkdir(parents=True)
    (rep / "agent-b" / f"{cp.run_id}.json").write_text("{}", encoding="utf-8")

    code, text = run_status(state, tr, rep, None)
    assert code == 0
    assert f"agent-b  {cp.run_id}  phase: planned" in text
    assert "applied=1" in text and "pending=" in text
    assert f"{cp.run_id}.json" in text and f"{cp.run_id}.jsonl" in text


def test_status_with_no_runs(tmp_path):
    state, tr, rep = _dirs(tmp_path)
    assert run_status(state, tr, rep, None) == (0, "no runs found")


def test_status_reports_an_unreadable_checkpoint_instead_of_crashing(tmp_path):
    state, tr, rep = _dirs(tmp_path)
    (state / "agent-b").mkdir(parents=True)
    (state / "agent-b" / "b-aaaaaaaaaaaa-1.json").write_text("{torn", encoding="utf-8")
    run = collect_runs(state, tr, rep)[0]
    assert run.phase == "unreadable checkpoint" and run.note


def test_agent_a_phase_comes_from_its_transcript(tmp_path):
    state, tr, rep = _dirs(tmp_path)
    with TranscriptWriter(tr / "agent-a" / "a-20261210T100000Z.jsonl", "a-20261210T100000Z", secrets=[]) as w:
        w.emit("run_start", agent="agent-a")
    a = collect_runs(state, tr, rep)[0]
    assert a.agent == "agent-a" and "no run_end" in a.phase
    with TranscriptWriter(tr / "agent-a" / "a-20261210T100000Z.jsonl", "a-20261210T100000Z", secrets=[]) as w:
        w.emit("run_end", exit_code=0)
    assert collect_runs(state, tr, rep)[0].phase == "ended (exit 0)"


def test_run_detail_shows_last_20_events_and_the_last_bad_envelope(tmp_path):
    state, tr, rep = _dirs(tmp_path)
    path = tr / "agent-b" / "b-aaaaaaaaaaaa-1.jsonl"
    with TranscriptWriter(path, "b-aaaaaaaaaaaa-1", secrets=[]) as w:
        w.emit("run_start", agent="agent-b")
        for i in range(30):
            w.emit("tool_result", tool="list_computers", envelope={"status": "ok", "n": i})
        w.emit("tool_result", tool="update_computer",
               envelope={"status": "unknown", "reason": "504 injected_timeout after PUT /Computer/23", "safe_to_retry": True})
        w.emit("tool_result", tool="list_computers", envelope={"status": "ok"})
    code, text = run_status(state, tr, rep, "b-aaaaaaaaaaaa-1")
    assert code == 0
    assert "last 20 of 33 events" in text
    assert text.count("tool_result") == 20
    assert "last non-ok envelope: seq 32, tool update_computer, status unknown" in text
    assert "504 injected_timeout after PUT /Computer/23" in text


def test_run_detail_says_so_when_the_last_line_is_torn(tmp_path):
    state, tr, rep = _dirs(tmp_path)
    path = tr / "agent-b" / "b-aaaaaaaaaaaa-1.jsonl"
    with TranscriptWriter(path, "b-aaaaaaaaaaaa-1", secrets=[]) as w:
        w.emit("run_start", agent="agent-b")
    with open(path, "ab") as f:
        f.write(b'{"ts":"x","seq":2,"event":"op_st')  # a killed writer
    code, text = run_status(state, tr, rep, "b-aaaaaaaaaaaa-1")
    assert code == 0 and "torn" in text


def test_unknown_run_id_exits_1(tmp_path):
    state, tr, rep = _dirs(tmp_path)
    code, text = run_status(state, tr, rep, "b-nope-1")
    assert code == 1 and "b-nope-1" in text


def test_last_bad_envelope_none_when_all_ok_and_accepts_result_key():
    assert last_bad_envelope([{"event": "tool_result", "envelope": {"status": "ok"}}]) is None
    bad = last_bad_envelope([{"event": "tool_result", "seq": 3, "tool": "t", "result": {"status": "refused", "code": "CONFLICT", "reason": "r"}}])
    assert bad["code"] == "CONFLICT" and bad["seq"] == 3


def test_cli_status_prints_and_returns_code(tmp_path, capsys):
    state, tr, rep = _dirs(tmp_path)
    rc = main(["status", "--state-dir", str(state), "--transcripts-dir", str(tr), "--reports-dir", str(rep)])
    assert rc == 0 and "no runs found" in capsys.readouterr().out
    json.dumps({})  # keep json imported for readers of this file
