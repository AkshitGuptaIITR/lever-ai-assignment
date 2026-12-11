from __future__ import annotations

import json
import sys
import textwrap

from agents.common.transcript import read_transcript
from harness.procs import run_step

# A stand-in agent: appends `total` op_start events to its transcript, one line per 0.05 s, then exits 0.
FAKE_AGENT = textwrap.dedent(
    """\
    import json, sys, time
    path, total, prefix = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    with open(path, "ab", buffering=0) as f:
        for i in range(1, total + 1):
            f.write((json.dumps({"event": "op_start", "op_id": f"{prefix}-{i}", "seq": i}) + "\\n").encode())
            time.sleep(0.05)
    print("finished")
    """
)


def agent(tmp_path, total, prefix="upd"):
    script = tmp_path / "fake_agent.py"
    script.write_text(FAKE_AGENT, encoding="utf-8")
    tdir = tmp_path / "transcripts" / "agent-b"
    tdir.mkdir(parents=True, exist_ok=True)
    return [sys.executable, str(script), str(tdir / "b-x-1.jsonl"), str(total), prefix], tmp_path / "transcripts"


def run(tmp_path, argv, tdir, **kw):
    return run_step(argv, cwd=tmp_path, output=tmp_path / "out" / "step.txt", transcripts_dir=tdir, **kw)


def test_runs_to_the_end_and_captures_output(tmp_path):
    argv, tdir = agent(tmp_path, 3)
    r = run(tmp_path, argv, tdir)
    assert r.exit_code == 0 and not r.killed and not r.kill_missed
    assert "finished" in r.output.read_text(encoding="utf-8")


def test_kill_on_the_nth_event(tmp_path):
    argv, tdir = agent(tmp_path, 400)
    r = run(tmp_path, argv, tdir, kill_on={"event": "op_start", "n": 6})
    assert r.killed and r.exit_code is None and not r.kill_missed
    n = len(read_transcript(tdir / "agent-b" / "b-x-1.jsonl").events)
    assert 6 <= n < 400  # killed soon after the 6th, long before the end
    assert "finished" not in r.output.read_text(encoding="utf-8")


def test_kill_on_counts_only_events_written_during_this_step(tmp_path):
    argv, tdir = agent(tmp_path, 400)
    path = tdir / "agent-b" / "b-x-1.jsonl"
    path.write_text("".join(json.dumps({"event": "op_start", "op_id": f"upd-{i}"}) + "\n" for i in range(10)), encoding="utf-8")
    r = run(tmp_path, argv, tdir, kill_on={"event": "op_start", "n": 3})
    assert r.killed
    new = len(read_transcript(path).events) - 10
    assert 3 <= new < 400  # not killed at once because of the 10 old events


def test_kill_on_match_selects_by_substring(tmp_path):
    argv, tdir = agent(tmp_path, 40, prefix="ticket")
    argv2, _ = agent(tmp_path, 400, prefix="upd")
    r = run(tmp_path, argv, tdir, kill_on={"event": "op_start", "match": "ticket-", "n": 2})
    assert r.killed  # the ticket- events counted
    r2 = run(tmp_path, argv2[:-3] + [str(tdir / "agent-b" / "b-y-1.jsonl"), "5", "upd"], tdir,
             kill_on={"event": "op_start", "match": "ticket-", "n": 1})
    assert r2.kill_missed and r2.exit_code == 0 and not r2.killed  # no ticket- event: the agent finished first


def test_timeout_kills_and_says_so(tmp_path):
    argv, tdir = agent(tmp_path, 400)
    r = run(tmp_path, argv, tdir, timeout_s=0.3)
    assert r.timed_out and r.exit_code is None and not r.killed


def test_stdin_is_closed(tmp_path):
    script = tmp_path / "reads.py"
    script.write_text("import sys; print(repr(sys.stdin.read()))", encoding="utf-8")
    r = run(tmp_path, [sys.executable, str(script)], tmp_path / "transcripts")
    assert r.exit_code == 0 and r.output.read_text(encoding="utf-8").strip() == "''"
