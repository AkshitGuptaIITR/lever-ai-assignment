import json
import os

import pytest

from agents.common import jsonio


def test_canonical_json_sorts_keys_and_uses_compact_separators():
    assert jsonio.canonical_json({"b": 1, "a": [1, 2], "c": {"z": None, "y": True}}) == (
        '{"a":[1,2],"b":1,"c":{"y":true,"z":null}}'
    )


def test_canonical_json_is_independent_of_insertion_order():
    assert jsonio.canonical_json({"x": 1, "y": 2}) == jsonio.canonical_json({"y": 2, "x": 1})


def test_canonical_json_keeps_unicode_as_utf8_not_escapes():
    assert jsonio.canonical_json({"name": "Zoë"}) == '{"name":"Zoë"}'
    assert jsonio.canonical_bytes({"name": "Zoë"}) == '{"name":"Zoë"}'.encode("utf-8")


def test_sha256_known_vector():
    # SHA-256 of the three bytes "abc" (FIPS 180-2 test vector).
    assert jsonio.sha256_hex("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert jsonio.sha256_hex(b"abc") == jsonio.sha256_hex("abc")


def test_sha256_of_json_matches_hash_of_canonical_text():
    obj = {"b": 2, "a": 1}
    assert jsonio.sha256_of_json(obj) == jsonio.sha256_hex('{"a":1,"b":2}')


def test_sha256_file(tmp_path):
    p = tmp_path / "f.bin"
    p.write_bytes(b"abc")
    assert jsonio.sha256_file(p) == jsonio.sha256_hex(b"abc")


def test_atomic_write_creates_parent_folders_and_leaves_no_temp_file(tmp_path):
    target = tmp_path / "deep" / "er" / "state.json"
    jsonio.atomic_write_json(target, {"phase": "planned", "n": 1})
    assert json.loads(target.read_text(encoding="utf-8")) == {"phase": "planned", "n": 1}
    assert sorted(os.listdir(target.parent)) == ["state.json"]


def test_atomic_write_replaces_existing_content(tmp_path):
    target = tmp_path / "state.json"
    jsonio.atomic_write_json(target, {"v": 1})
    jsonio.atomic_write_json(target, {"v": 2})
    assert json.loads(target.read_text(encoding="utf-8")) == {"v": 2}
    assert os.listdir(tmp_path) == ["state.json"]


def test_atomic_write_of_unserialisable_object_leaves_the_old_file_untouched(tmp_path):
    target = tmp_path / "state.json"
    jsonio.atomic_write_json(target, {"v": 1})
    with pytest.raises(TypeError):
        jsonio.atomic_write_json(target, {"v": object()})
    assert json.loads(target.read_text(encoding="utf-8")) == {"v": 1}
    assert os.listdir(tmp_path) == ["state.json"]


def test_atomic_write_removes_its_temp_file_when_the_replace_is_interrupted(tmp_path, monkeypatch):
    target = tmp_path / "state.json"
    jsonio.atomic_write_json(target, {"v": 1})

    class SimulatedKill(BaseException):
        pass

    def boom(src, dst):
        raise SimulatedKill()

    monkeypatch.setattr(jsonio.os, "replace", boom)
    with pytest.raises(SimulatedKill):
        jsonio.atomic_write_json(target, {"v": 2})
    monkeypatch.undo()
    assert json.loads(target.read_text(encoding="utf-8")) == {"v": 1}
    assert os.listdir(tmp_path) == ["state.json"]
