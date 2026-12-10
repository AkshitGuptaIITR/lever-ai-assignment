import json

import pytest

from agents.common.transcript import (
    REDACTED,
    TranscriptWriter,
    mask,
    read_transcript,
    secret_values,
)

# Synthetic values only. The real credentials are never used in tests.
SECRET = "synthTokenValue123"
OTHER = "synthPassw0rdXYZ"


def lines(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def test_line_shape_and_sequence(tmp_path):
    p = tmp_path / "t" / "a-1.jsonl"
    with TranscriptWriter(p, "a-1", secrets=[], pid=4242) as w:
        w.emit("run_start", agent="agent_a", role="onboarding")
        w.emit("tool_call", tool="session_info", args={})
    rows = lines(p)
    assert [r["seq"] for r in rows] == [1, 2]
    assert [r["event"] for r in rows] == ["run_start", "tool_call"]
    for r in rows:
        assert r["run_id"] == "a-1" and r["pid"] == 4242
        assert r["ts"].endswith("Z") and "T" in r["ts"]
    assert rows[0]["agent"] == "agent_a" and rows[1]["tool"] == "session_info"


def test_each_line_is_on_disk_before_the_writer_is_closed(tmp_path):
    p = tmp_path / "a.jsonl"
    w = TranscriptWriter(p, "a-1", secrets=[])
    w.emit("run_start")
    assert len(lines(p)) == 1  # visible to another reader right away: a kill loses nothing written
    w.close()


def test_unknown_event_and_reserved_fields_are_rejected(tmp_path):
    with TranscriptWriter(tmp_path / "a.jsonl", "a-1", secrets=[]) as w:
        with pytest.raises(ValueError):
            w.emit("made_up_event")
        with pytest.raises(ValueError):
            w.emit("tool_call", seq=99)
    assert read_transcript(tmp_path / "a.jsonl").events == []


def test_secrets_are_masked_in_values_keys_and_nested_containers(tmp_path):
    p = tmp_path / "a.jsonl"
    with TranscriptWriter(p, "a-1", secrets=[SECRET, OTHER]) as w:
        w.emit(
            "tool_result",
            envelope={"reason": f"bad token {SECRET}", "list": [OTHER, {"k": SECRET}], SECRET: 1},
        )
    text = p.read_text(encoding="utf-8")
    assert SECRET not in text and OTHER not in text
    row = lines(p)[0]
    assert row["envelope"]["reason"] == f"bad token {REDACTED}"
    assert row["envelope"]["list"] == [REDACTED, {"k": REDACTED}]
    assert row["envelope"][REDACTED] == 1


def test_secret_that_only_appears_after_stringifying_an_object_is_masked(tmp_path):
    class Boxed:
        def __str__(self):
            return f"Boxed({SECRET})"

    p = tmp_path / "a.jsonl"
    with TranscriptWriter(p, "a-1", secrets=[SECRET]) as w:
        w.emit("tool_result", obj=Boxed())
    assert SECRET not in p.read_text(encoding="utf-8")


def test_very_short_secrets_are_ignored_rather_than_mangling_every_line(tmp_path):
    p = tmp_path / "a.jsonl"
    with TranscriptWriter(p, "a-1", secrets=["ab"]) as w:
        w.emit("phase", name="abstract")
    assert lines(p)[0]["name"] == "abstract"


def test_mask_without_secrets_returns_the_input_unchanged():
    obj = {"a": ["b", 1]}
    assert mask(obj, []) is obj


def test_secret_values_reads_the_env_and_the_env_file_but_only_secret_keys(tmp_path):
    env_file = tmp_path / "creds.env"
    env_file.write_text(
        "# comment\nGLPI_APP_TOKEN=fileTokenValue11\nGLPI_UI_ADMIN_LOGIN=glpi\nPROXY_PORT=8080\n"
        "GLPI_UI_ADMIN_PASSWORD='filePassword22'\n",
        encoding="utf-8",
    )
    env = {"GLPI_API_TOKEN_INVENTORY": "envTokenValue33", "PATH": "/usr/bin", "GLPI_ENV_FILE": str(env_file)}
    vals = secret_values(env)
    assert sorted(vals) == sorted(["envTokenValue33", "fileTokenValue11", "filePassword22"])
    assert "glpi" not in vals and "8080" not in vals


def test_secret_values_with_no_env_file_does_not_fail(tmp_path):
    assert secret_values({"GLPI_ENV_FILE": str(tmp_path / "missing.env")}) == []


def test_reader_drops_a_torn_last_line_and_says_so(tmp_path):
    p = tmp_path / "a.jsonl"
    with TranscriptWriter(p, "a-1", secrets=[]) as w:
        w.emit("run_start")
        w.emit("op_start", op_id="upd-1")
    with open(p, "ab") as f:
        f.write(b'{"ts":"2026-12-10T00:00:00.000Z","run_id":"a-1","pid":1,"seq":3,"event":"op_res')
    r = read_transcript(p)
    assert [e["event"] for e in r.events] == ["run_start", "op_start"]
    assert r.dropped_tail is True
    assert r.bad_lines == []


def test_reader_reports_a_bad_line_in_the_middle_without_failing(tmp_path):
    p = tmp_path / "a.jsonl"
    good = '{"seq":1,"event":"run_start"}\n'
    p.write_text(good + "not json\n" + '{"seq":3,"event":"run_end"}\n', encoding="utf-8")
    r = read_transcript(p)
    assert [e["seq"] for e in r.events] == [1, 3]
    assert r.bad_lines == [2]
    assert r.dropped_tail is False


def test_reader_on_a_missing_file_is_empty(tmp_path):
    r = read_transcript(tmp_path / "nope.jsonl")
    assert r.events == [] and r.dropped_tail is False and r.bad_lines == []


def test_resume_appends_to_the_same_file_and_carries_seq_on(tmp_path):
    p = tmp_path / "a.jsonl"
    with TranscriptWriter(p, "b-1", secrets=[], pid=100) as w:
        w.emit("run_start")
        w.emit("op_start", op_id="upd-1")
    with TranscriptWriter(p, "b-1", secrets=[], pid=200) as w:
        w.emit("run_start", resumed=True)
    rows = lines(p)
    assert [r["seq"] for r in rows] == [1, 2, 3]
    assert [r["pid"] for r in rows] == [100, 100, 200]


def test_resume_after_a_torn_write_cuts_the_fragment_and_records_the_repair(tmp_path):
    p = tmp_path / "a.jsonl"
    with TranscriptWriter(p, "b-1", secrets=[], pid=100) as w:
        w.emit("run_start")
    torn = b'{"ts":"x","seq":2,"event":"op_st'
    with open(p, "ab") as f:
        f.write(torn)
    with TranscriptWriter(p, "b-1", secrets=[], pid=200) as w:
        w.emit("run_start", resumed=True)
    r = read_transcript(p)
    assert r.dropped_tail is False and r.bad_lines == []  # no corrupt line left in the file
    assert [e["event"] for e in r.events] == ["run_start", "transcript_repair", "run_start"]
    assert r.events[1]["dropped_bytes"] == len(torn)
    assert [e["seq"] for e in r.events] == [1, 2, 3]
