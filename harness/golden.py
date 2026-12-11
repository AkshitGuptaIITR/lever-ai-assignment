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
        if kind != "exit_code":
            from .assertions import SPEC_KEYS

            if not isinstance(spec, dict) or set(spec) - SPEC_KEYS[kind]:
                extra = sorted(set(spec) - SPEC_KEYS[kind]) if isinstance(spec, dict) else spec
                raise bad(f"assert {i}: '{kind}' does not understand {extra}; allowed keys {sorted(SPEC_KEYS[kind])}")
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


# ---- running the tasks -----------------------------------------------------------------------------------

import json  # noqa: E402
import os  # noqa: E402
import time  # noqa: E402
from typing import Callable  # noqa: E402

from .assertions import SKIP, Ctx, _resolve_run, check  # noqa: E402
from .procs import StepResult, run_step  # noqa: E402


@dataclass
class TaskResult:
    task: Task
    verdict: str  # "passed" | "failed" | "skipped"
    failures: list[str] = field(default_factory=list)
    reason: str | None = None  # why it was skipped
    seconds: float = 0.0
    notes: list[str] = field(default_factory=list)  # evidence printed under the verdict


def check_requires(name: str, spec: dict[str, Any], ctx: Ctx) -> str | None:
    """None if the precondition holds, else the reason. Preconditions are data in golden/preconditions.json.

    `computers`: the entity's computers as the inventory role sees them. Each listed row must exist with the
    given name and state name, and the count must match, so a task that needs the untouched seed is skipped
    (named, never passed) once an earlier task changed it.
    """
    from agents.agent_b import adapters

    if "agent_b_latest_phase" in spec:
        # A task that reads an earlier task's run: skipped, named, when that run is not there (never a false failure,
        # never a pass on whatever happens to be in the state directory).
        rid = _resolve_run(ctx, "agent-b", "latest")
        path = ctx.state_dir / "agent-b" / f"{rid}.json" if rid else None
        phase = json.loads(path.read_text(encoding="utf-8")).get("phase") if path and path.exists() else None
        if phase != spec["agent_b_latest_phase"]:
            return (f"precondition '{name}': the latest agent-b run is {rid or 'absent'} in phase {phase or 'none'}, "
                    f"expected phase '{spec['agent_b_latest_phase']}'. {spec.get('hint', '')}").strip()
        return None
    if ctx.mcp is None:
        return f"precondition '{name}' needs a tool client and none is available"
    role = spec.get("role", "inventory")
    try:
        comps = adapters.computers_from(ctx.mcp(role, "list_computers", {})[0])
        maps = adapters.maps_from(ctx.mcp(role, "resolve_computer_values", {})[0])
    except adapters.ToolProblem as exc:
        return f"precondition '{name}' could not be read: {exc}"
    if "computers" in spec and len(comps) != spec["computers"]:
        return f"precondition '{name}': {len(comps)} computers, expected {spec['computers']}"
    by_serial = {c.serial: c for c in comps}
    for row in spec.get("rows", []):
        c = by_serial.get(row["serial"])
        if c is None or c.name != row["name"]:
            return f"precondition '{name}': no computer {row['name']} with serial {row['serial']}"
        if maps.states.get(row["state"]) != c.states_id:
            return f"precondition '{name}': {row['name']} is no longer in state '{row['state']}'"
    return None


def run_task(
    task: Task,
    *,
    root: Path,
    state_dir: Path,
    transcripts_dir: Path,
    reports_dir: Path,
    out_dir: Path,
    mcp: Any,
    preconditions: dict[str, dict[str, Any]],
    env: dict[str, str] | None = None,
    step_timeout_s: float = 1800.0,
) -> TaskResult:
    t0 = time.monotonic()
    ctx = Ctx(state_dir=state_dir, transcripts_dir=transcripts_dir, reports_dir=reports_dir, mcp=mcp)
    for req in task.requires:
        spec = preconditions.get(req)
        reason = f"unknown precondition '{req}'" if spec is None else check_requires(req, spec, ctx)
        if reason:
            return TaskResult(task, "skipped", reason=reason, seconds=round(time.monotonic() - t0, 2))

    failures: list[str] = []
    variables = {"state": str(state_dir)}
    for i, step in enumerate(task.steps, start=1):
        argv = expand_argv(step.run, variables)
        res: StepResult = run_step(argv, cwd=root, output=out_dir / f"{task.id}-step{i}.txt", transcripts_dir=transcripts_dir,
                                   env=env, kill_on=step.kill_on, timeout_s=step_timeout_s)
        ctx.steps.append(res)
        if res.timed_out:
            failures.append(f"step {i}: timed out after {step_timeout_s}s")
        elif res.kill_missed:
            failures.append(f"step {i}: kill_on {step.kill_on} never fired; the agent exited {res.exit_code} first")
        elif step.expect_exit is not None and res.exit_code != step.expect_exit:
            failures.append(f"step {i}: exit {res.exit_code}, expected {step.expect_exit} (see {res.output.name})")
        if failures:  # later steps and assertions depend on this one
            return TaskResult(task, "failed", failures, seconds=round(time.monotonic() - t0, 2))
    for kind, spec in task.asserts:
        failures += check(ctx, kind, spec)
    skips = [f[len(SKIP):] for f in failures if f.startswith(SKIP)]
    if skips and len(skips) == len(failures):  # only skips: the task could not run here, which is not a pass
        return TaskResult(task, "skipped", reason="; ".join(skips), seconds=round(time.monotonic() - t0, 2))
    failures = [f for f in failures if not f.startswith(SKIP)] if skips else failures
    return TaskResult(task, "failed" if failures else "passed", failures, seconds=round(time.monotonic() - t0, 2), notes=ctx.notes)


def format_results(results: list[TaskResult]) -> str:
    lines = []
    for r in results:
        tag = {"passed": "PASS", "failed": "FAIL", "skipped": "SKIP"}[r.verdict]
        lines.append(f"[{tag}] {r.task.id} {r.task.name} ({r.seconds}s)")
        if r.reason:
            lines.append(f"       skipped: {r.reason}")
        lines += [f"       - {f}" for f in r.failures]
        lines += [f"       evidence: {n}" for n in r.notes]
    passed = sum(r.verdict == "passed" for r in results)
    failed = sum(r.verdict == "failed" for r in results)
    skipped = sum(r.verdict == "skipped" for r in results)
    failing = [f"{r.task.id} {r.task.name}" for r in results if r.verdict == "failed"]
    skipped_names = [f"{r.task.id} {r.task.name}" for r in results if r.verdict == "skipped"]
    lines.append("")
    if failing:
        lines.append("failing tasks: " + "; ".join(failing))
    if skipped_names:
        lines.append("skipped tasks (not counted as passed): " + "; ".join(skipped_names))
    # Decision: executed counts tasks that ran (passed + failed); a skipped task did not run.
    lines.append(f"executed={passed + failed} passed={passed} failed={failed} skipped={skipped}")
    return "\n".join(lines) + "\n"


def run_all(
    tasks: list[Task],
    *,
    root: Path,
    state_dir: Path,
    transcripts_dir: Path,
    reports_dir: Path,
    out_dir: Path,
    golden_dir: Path,
    mcp: Any,
    out_file: Path,
    env: dict[str, str] | None = None,
    step_timeout_s: float = 1800.0,
) -> tuple[int, str]:
    pre_path = Path(golden_dir) / "preconditions.json"
    preconditions = json.loads(pre_path.read_text(encoding="utf-8")) if pre_path.exists() else {}
    results = [
        run_task(t, root=root, state_dir=state_dir, transcripts_dir=transcripts_dir, reports_dir=reports_dir,
                 out_dir=out_dir, mcp=mcp, preconditions=preconditions, env=env, step_timeout_s=step_timeout_s)
        for t in tasks
    ]
    text = format_results(results)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(text, encoding="utf-8")
    bad = any(r.verdict != "passed" for r in results)
    return (1 if bad else 0), text


class LiveMcp:
    """Calls tools as a role over a real server (`connect()`), and counts the proxy API calls each call made."""

    ENTITIES = {"inventory": "Root > Acme > India > Engineering", "onboarding": "Root > Acme"}

    def __init__(self, logs_dir: Path) -> None:
        self.logs_dir = logs_dir
        self._clients: dict[str, Any] = {}
        self._logs: dict[str, Path] = {}

    def _proxy_calls(self) -> int | None:
        import httpx

        # Decision: the proxy's own health endpoint is not an API call, so reading it does not move the count.
        url = os.environ.get("GLPI_URL", "http://localhost:8080").rstrip("/") + "/_proxy/health"
        try:
            return int(httpx.get(url, timeout=10).json()["api_calls"])
        except Exception:  # noqa: BLE001
            return None

    def _client(self, role: str) -> Any:
        if role not in self._clients:
            from mcp_server.client import connect

            entity = os.environ.get("AGENT_B_ENTITY", self.ENTITIES["inventory"]) if role == "inventory" else self.ENTITIES[role]
            self._logs[role] = self.logs_dir / f"golden-{role}-{os.getpid()}.jsonl"
            self._clients[role] = connect(role, entity, log_file=self._logs[role])
        return self._clients[role]

    def __call__(self, role: str, tool: str, args: dict[str, Any]) -> tuple[dict[str, Any], int | None]:
        client = self._client(role)
        before = self._proxy_calls()
        env = client.call(tool, args)
        after = self._proxy_calls()
        return env, (None if before is None or after is None else after - before)

    def list_tools(self, role: str) -> list[str]:
        return self._client(role).list_tools()

    def server_url(self, role: str) -> str | None:
        c = self._client(role)
        # The contract names the attribute `server_url`; the launched client calls it `url` (reported as a BUG).
        return getattr(c, "server_url", None) or getattr(c, "url", None)

    def log_path(self, role: str) -> Path:
        self._client(role)
        return self._logs[role]

    def close(self) -> None:
        for c in self._clients.values():
            c.close()
        self._clients.clear()
