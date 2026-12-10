"""Golden task files: load, validate, and expand (docs/contract.md section 9.1).

This module only reads `golden/*.yaml`. Running the tasks (procs.py, assertions.py) builds on it.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

# Decision: the assertion kinds are a closed set (contract section 9.1), so a typo in a YAML file
# fails the load instead of silently asserting nothing.
ASSERTION_KINDS = frozenset({"report", "checkpoint", "transcript", "server_log", "mcp", "proxy_calls_delta", "exit_code"})
STEP_KEYS = frozenset({"run", "kill_on", "expect_exit"})
KILL_KEYS = frozenset({"event", "n", "match"})
TASK_KEYS = frozenset({"id", "name", "requires", "steps", "assert"})


class GoldenError(ValueError):
    """A golden file is malformed. The message names the file."""


@dataclass(frozen=True)
class Step:
    run: tuple[str, ...]
    kill_on: dict[str, Any] | None = None
    expect_exit: int | None = None


@dataclass(frozen=True)
class Task:
    id: str
    name: str
    path: Path
    requires: tuple[str, ...] = ()
    steps: tuple[Step, ...] = ()
    asserts: tuple[tuple[str, Any], ...] = field(default_factory=tuple)


def _parse_task(path: Path) -> Task:
    def bad(msg: str) -> GoldenError:
        return GoldenError(f"{path.name}: {msg}")

    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise bad(f"not valid YAML ({exc})") from None
    if not isinstance(doc, dict):
        raise bad("the file must be a mapping")
    extra = set(doc) - TASK_KEYS
    if extra:
        raise bad(f"unknown key(s) {sorted(extra)}")
    for key in ("id", "name"):
        if not isinstance(doc.get(key), str) or not doc[key]:
            raise bad(f"'{key}' must be a non-empty string (quote the id, as in id: \"06\")")
    if not path.name.startswith(doc["id"] + "-"):
        raise bad(f"file name must start with the id '{doc['id']}-'")
    requires = doc.get("requires") or []
    if not isinstance(requires, list) or not all(isinstance(r, str) for r in requires):
        raise bad("'requires' must be a list of names")

    steps: list[Step] = []
    for i, raw in enumerate(doc.get("steps") or [], start=1):
        if not isinstance(raw, dict) or set(raw) - STEP_KEYS:
            raise bad(f"step {i}: keys must be among {sorted(STEP_KEYS)}")
        run = raw.get("run")
        if not isinstance(run, list) or not run or not all(isinstance(a, (str, int)) for a in run):
            raise bad(f"step {i}: 'run' must be a non-empty list")
        kill = raw.get("kill_on")
        if kill is not None:
            if not isinstance(kill, dict) or set(kill) - KILL_KEYS or "event" not in kill:
                raise bad(f"step {i}: 'kill_on' needs 'event' and may have 'n' and 'match'")
            if not isinstance(kill.get("n", 1), int) or kill.get("n", 1) < 1:
                raise bad(f"step {i}: kill_on.n must be a positive integer")
        exp = raw.get("expect_exit")
        if exp is not None and not isinstance(exp, int):
            raise bad(f"step {i}: expect_exit must be an integer")
        steps.append(Step(tuple(str(a) for a in run), kill, exp))
    # A golden task may be pure assertions on an earlier task's output (e.g. 02, 05), so zero steps is allowed.

    asserts: list[tuple[str, Any]] = []
    for i, raw in enumerate(doc.get("assert") or [], start=1):
        if not isinstance(raw, dict) or len(raw) != 1:
            raise bad(f"assert {i}: each entry must have exactly one kind")
        (kind, spec), = raw.items()
        if kind not in ASSERTION_KINDS:
            raise bad(f"assert {i}: unknown kind '{kind}' (allowed: {sorted(ASSERTION_KINDS)})")
        asserts.append((kind, spec))
    if not asserts:
        raise bad("a task needs at least one assertion")
    return Task(doc["id"], doc["name"], path, tuple(requires), tuple(steps), tuple(asserts))


def load_tasks(golden_dir: str | Path) -> list[Task]:
    """All `golden/*.yaml`, in file order. Ids must be unique."""
    d = Path(golden_dir)
    tasks = [_parse_task(p) for p in sorted(d.glob("*.yaml"))]
    seen: dict[str, Path] = {}
    for t in tasks:
        if t.id in seen:
            raise GoldenError(f"{t.path.name}: id '{t.id}' is also used by {seen[t.id].name}")
        seen[t.id] = t.path
    return tasks


def expand_argv(run: tuple[str, ...] | list[str], variables: dict[str, str]) -> list[str]:
    """`{state}` style placeholders are filled in, and a leading `python` becomes sys.executable.

    Decision: agents run in the harness's own interpreter, never a `python` from PATH, so they use
    the same venv as the harness (same reasoning as the MCP launcher).
    """
    argv = [a.format(**variables) for a in run]
    if argv and argv[0] == "python":
        argv[0] = sys.executable
    return argv


def unfinished_state(state_dir: str | Path) -> list[str]:
    """Run ids in `state_dir` that are not done or declined. A golden run refuses to start if any exist."""
    from agents.agent_b.checkpoint import CheckpointStore

    return [cp.run_id for cp in CheckpointStore(state_dir).unfinished()]
