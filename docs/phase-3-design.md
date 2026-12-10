# Phase 3 design: parallel build of the MCP server, Agent A, Agent B and the harness

**Status:** U1-U4 and G-13 decided by the user, 2026-12-10 (§9). **Owner:** Lead.

**Builds on:**
- `docs/contract.md` v2: the interfaces. They are binding, and where this file and the contract overlap, the contract wins.
- `docs/findings.md`: facts and the user's decisions D1-D8.
- `review/contract-review.md`.
- `docs/claude-code-playbook.md`, Phase 3.

This file covers how Phase 3 is built and run: the architecture of each area, the order of work, the gates, and how the Claude Code sessions work together. It does not repeat the contract. The contract changes this design needs are listed in §4 (contract v3), and the Lead applies them in step 3.0, before any teammate starts.

| Reader | Sections |
|---|---|
| Lead | all |
| MCP teammate | §1.2, §3.1-3.3, §3.7, §4, §5, §6 (3.0-3.4), Appendix A |
| Agent A teammate | §1.2, §3.1, §3.2, §3.4, §3.7, §4, §5, §6 |
| Agent B and harness teammate | §1.2, §3.1, §3.2, §3.5-3.7, §4, §5, §6 |

---

## 1. Starting point

### 1.1 Done in Phases 0-2

- The pack runs behind the proxy (Phase 0).
- `CLAUDE.md` and `.claude/` (hooks, skills, subagents) are committed (Phase 1).
- `docs/findings.md`, contract v2 and the review of v1 are committed (Phase 2).
- Nothing else exists yet: no product code, no worktrees, and no live results for checks T1-T10 (contract §10).

### 1.2 Gaps found while checking the plan against `ASSIGNMENT.pdf` and this machine

| # | Gap | Effect if ignored | Fixed in |
|---|---|---|---|
| G-1 | `WORKLOG.md` does not exist (playbook Phase 1 planned it). | The agent map and the first messages go unrecorded. | 3.0 |
| G-2 | Local Python 3.11 has none of `mcp`, `httpx`, `openpyxl` or `pytest`, and there is no requirements file. | Each worktree installs different versions, and the README cannot reach "under ten commands". | 3.0 (uv: `pyproject.toml` + `uv.lock`, U4) |
| G-3 | `.env` is gitignored, so a new worktree has no credentials. | Live tests fail in worktrees, or secrets get copied around. | §4 delta 12, 3.1 |
| G-4 | `POST /changeActiveEntities` is an API call, and the proxy faults it like a write (502, or a dropped-write 504). Contract §4.1 does not classify it. | A 504 on a scope change is treated as an unknown write, or is never retried. | §4 delta 1 |
| G-5 | Contract §9 runs the agents' live tests on `main` after the MCP merge, but the playbook merges only in Phase 4. | The agents cannot go live in Phase 3. | 3.2 (merge M1), 3.4 (merge M2) |
| G-6 | All four sessions share one GLPI. | An approved Agent B run changes the seed computers that everyone's expectations assume, and a reset wipes everyone's records. | §5.4 |
| G-7 | The Agent B gate counts "forwarded update writes across both processes", but a killed run never reaches its closing `session_info`. | The count cannot be taken. | §4 deltas 5 and 8 |
| G-8 | An agent that launches its own MCP server leaves the server running when the agent is killed. | Orphan servers keep sessions open, and their late writes go unseen. | §4 delta 3 |
| G-9 | A resumed run appends to the same transcript as the killed run. | A half-written last line breaks the status view and the gate. | §4 delta 4 |
| G-10 | The playbook's Agent B gate includes the measured pass rate of ≥8 golden tasks. | The full suite needs a reset approved by the user and must run on `main`. | Phase 4 (Lead). In Phase 3 each task is run on its own. |
| G-11 | The hooks resolve file paths against the session's own project folder. | A session rooted in one checkout that edits another checkout's `proxy/` is not blocked. | §5.2: every teammate session is rooted in its worktree. |
| G-12 | Contract §9 leaves "LLM or script" to each teammate. | Two teammates choose differently, and non-determinism breaks idempotency and the golden criteria. | §9, U1 |
| G-13 | The `claude` CLI is not on PATH in Git Bash on this machine; the VS Code extension runs its own copy. | The one recorded real agent turn (`claude -p`) cannot run. | 3.0 check, Appendix B |

---

## 2. Traceability: `ASSIGNMENT.pdf` → design → sub-phase → evidence

Every requirement has a place in the design, a sub-phase that builds it, and a file that proves it. "Golden NN" refers to the task list in §3.6.

### Tier 1: the MCP server

| ID | Requirement | Designed in | Built | Evidence |
|---|---|---|---|---|
| T1-01 | Tools shaped by tasks; the record types Tier 2 needs; one of them tree-scoped; a read tool for every write | contract §5; §3.3 | 3.3 | `docs/tool-catalog.md`; registration tests |
| T1-02 | Every write is read back by a listing scoped to the entity, as the UI lists it | contract §4.3 | 3.3 | live tests assert `readback.listed` and `fields_match` |
| T1-03 | The session starts with its entity; tools default to it and refuse outside its subtree; the tenant never comes from the prompt | contract §2; §3.1 | 3.2-3.3 | unit tests; golden 08 (refused with 0 proxy calls) |
| T1-04a | An empty read is not "none" until expiry, wrong scope and product error are ruled out | contract §3, §4.1 | 3.2 | backend unit tests; golden 09 |
| T1-04b | A lost write response is unknown; the next attempt checks before it creates | contract §4.1-4.2 | 3.2-3.3 | tool unit tests (scripted 504); golden 06 |
| T1-05a | Structured refusals, never raw exceptions | contract §3 | 3.2 | a unit test per refusal code |
| T1-05b | A fail-closed access map with ≥2 roles; a tool missing from a role's map is not listed | contract §5 | 3.2 | a registration test per role; golden 10 |
| T1-05c | Secrets never in logs, argv, tool results or the repo | §3.7 | all | post-edit hook; masking unit test; Phase 5 secret scan |
| T1-05d | `/version` returns the git commit | contract §2; §3.3 | 3.2 | unit test; golden 10 |
| T1-06 | A unit test per tool; a live create, scoped readback and delete per write tool (one process, proxy on); a registration test per role; one recorded real agent turn; committed counts; the tool catalog | contract §11; §3.3 | 3.2-3.4 | `test-output/mcp.txt`; `transcripts/agent-turn/`; `docs/tool-catalog.md` |

### Tier 2: the agents and the harness

| ID | Requirement | Designed in | Built | Evidence |
|---|---|---|---|---|
| A-1 | Report every row as created, matched existing, skipped with reason, or unknown | contract §7; §3.4 | 3.3 | `reports/agent-a/`; golden 01 |
| A-2 | Match by scope as well as name | contract §6 | 3.3 | golden 01 (Mumbai Office ×3, Support, Pune Lab) |
| A-3 | An absent required field is reported first | contract §7 step 1 | 3.2 | unit tests; golden 02 |
| A-4 | Never fill a value from a nearby row, a default or a guess | contract §5.1, §7 | 3.2-3.3 | unit tests; golden 02 (Users r10 and r23, Redington's phone) |
| A-5 | Refuse on ambiguity, naming what would resolve it | contract §3 (`resolve_hint`), §7 | 3.3 | golden 02 (Users r9 and r11) |
| A-6 | A second run changes nothing | contract §7 | 3.5 | golden 03 (`writes == 0`) |
| B-1 | Compute the differences against the computers in one entity | contract §8.1 | 3.2-3.3 | golden 04 |
| B-2 | One human check; exactly one question | contract §8.2 | 3.3 | golden 04 and 06 (one `question` event per run) |
| B-3 | Finalise by updating the fields that differ | contract §5.2, §8 | 3.3 | golden 06 (audit) |
| B-4 | One ticket per discrepancy group | D1, D8; contract §5.4 | 3.3 | golden 06 and 07 |
| B-5 | Set the state of every certified computer | D2; contract §8.1 | 3.3 | golden 06 |
| B-6 | A serial that matches several records is proved or skipped | D4 | 3.2 | golden 05 |
| B-7 | Killed mid-finalise and restarted: no duplicate tickets, no double updates, an audit that matches GLPI | contract §8.3; §3.5 | 3.3-3.5 | golden 06; the killed-and-resumed run in `transcripts/agent-b/` |
| H-1 to H-3 | A CLI per agent, persisted transcripts, a status view | contract §9.1; §3.6-3.7 | 3.3 | `harness status` |
| H-4 | ≥8 golden tasks with machine-checkable criteria, proxy on | §3.6 | 3.3-3.5 | `golden/` (10 tasks) |
| H-5 | Measured pass rate, failing tasks named | contract §9.1 | Phase 4 | `test-output/golden.txt`; `REPORT.md` |

### Section 04: how Claude Code is run (40% of the grade)

| ID | Requirement | Designed in | Evidence |
|---|---|---|---|
| CC-1 | One agent per area, each in its own worktree; changes staged by path | §5.1 | `WORKLOG.md` agent map; the hook blocks `git add -A` |
| CC-2 | A Lead that integrates, merges, runs the full suite and reruns every check | §6 gates G2, G4; Phase 4 | gate log in `WORKLOG.md`; reruns in `test-output/` |
| CC-3 | Handoffs carry the exact command and pass criterion | §5.3 | `HANDOFF` messages in `WORKLOG.md` |
| CC-4 | Agent-to-agent messages for parallel areas; subagents for bounded fan-out; the messages are shown | §5.2-5.5 | communication log in `WORKLOG.md`; session transcripts |
| CC-5 | Every claim verified; never through `\| tail` | gates in §6 | hook; counts in `test-output/` |
| CC-6 | Context engineering: `CLAUDE.md` rules enforced by checks, `.claude/`, `# Decision:` comments | existing `.claude/`; §3 | the repo |
| CC-7 | Keep going; pause before destructive operations | §5.6 | hook prompts; resets log in `WORKLOG.md` |

### Section 07: the live session

Evaluators will "change the proxy seed and add a record", then watch us debug. The design therefore:
- never depends on a fault schedule;
- refreshes the entity tree when a path does not resolve;
- pages every listing to the end;
- keeps seed ids and counts out of the agents' code (they live only in `golden/` and the tests);
- writes transcripts that say why a turn died (§3.7).

---

## 3. Architecture

### 3.1 Runtime view

```
python -m agents.agent_a run …     python -m agents.agent_b run …     python -m harness golden | status
        │ ToolClient (sync)                 │ ToolClient                       │ runs the agent CLIs; ToolClient for checks;
        │ launches its own server           │                                  │ reads state/, reports/, transcripts/
        ▼ 127.0.0.1:<free port>             ▼
┌──────────────── python -m mcp_server  (one process per role) ─────────────────┐
│ Starlette app:  /mcp (Streamable HTTP)  ·  /version                          │
│ role-gated registry (ROLE_TOOLS) → tool wrapper: process lock, budget,       │
│   exception → envelope                                                        │
│ tools/common: scope check · check-before-create · readback · unknown resolve │
│ GlpiBackend ─ LegacyRestBackend: session · scope cache · paging ·            │
│               fault classification · empty-read verification                 │
│ masked JSONL log                                                              │
└───────────────────────────────────────┬───────────────────────────────────────┘
                                        ▼ httpx, 130 s read timeout
                          proxy :8080 (faults) ──► GLPI 11.0.12 ──► MariaDB
```

- **Agent A's server** has role `onboarding` and entity `Root > Acme`. **Agent B's server** has role `inventory` and entity `Root > Acme > India > Engineering`.
- The agent's own configuration sets the entity (env `AGENT_A_ENTITY` / `AGENT_B_ENTITY`, with those defaults). The input file never sets it.
  - `# Decision:` the CSV's first line is only *checked* against the server's entity (contract §8.1), so the tenant never comes from the input.

### 3.2 Code layout and ownership

A file has exactly one owner. To change a file you don't own, send a message (§5.3); never edit it.

```
pyproject.toml, uv.lock, .python-version   deps (mcp, httpx, openpyxl, pyyaml), group `dev`    Lead (3.0)
                                           (pytest); Python 3.11; the lock pins everything
requirements.txt                           `uv export --no-hashes`, for pip users only          Lead (Phase 5)
pytest.ini                                 marker `live`; testpaths                           Lead (3.0)
.gitignore                                 + .venv/, logs/                                    Lead (3.0)
agents/__init__.py, agents/common/         transcript.py, jsonio.py                           Lead (3.0)
tests/common/                                                                                 Lead (3.0)

mcp_server/                                                                                   MCP teammate
  __main__.py  config.py  version.py  logsetup.py  envelope.py  roles.py  app.py  client.py
  backend/     base.py  http.py  legacy_rest.py  entities.py
  tools/       common.py  session.py  onboarding.py  inventory.py  tickets.py
  testing/     fake_backend.py  fake_client.py  fixtures/
  live_checks/ __main__.py  t01_….py … t10_….py
tests/mcp/unit/, tests/mcp/live/, docs/tool-catalog.md                                        MCP teammate

agents/agent_a/  __main__.py  workbook.py  rules.py  runner.py  report.py                     Agent A teammate
tests/agent_a/                                                                                Agent A teammate

agents/agent_b/  __main__.py  csvfile.py  planner.py  checkpoint.py  question.py
                 finalise.py  audit.py  runner.py                                             Agent B teammate
harness/         __main__.py  status.py  golden.py  assertions.py  procs.py                   Agent B teammate
golden/          01-….yaml … 10-….yaml                                                        Agent B teammate
tests/agent_b/, tests/harness/                                                                Agent B teammate
```

**`agents/common/`** is the only code the two agents share, so the Lead writes it before the split:
- `transcript.py`: an append-only JSONL writer with masking, and a reader that tolerates a truncated last line (§3.7).
- `jsonio.py`: canonical JSON (sorted keys, `,` and `:` separators, UTF-8), `sha256`, and an atomic write (temp file, fsync, `os.replace`).

### 3.3 MCP server

The contract defines the behaviour (§2-§6, §10, §11). Below are the design choices that turn it into code.

**Server shell** (`app.py`, `roles.py`, `envelope.py`):
- **Use the SDK's low-level `mcp.server.lowlevel.Server`, not the high-level `MCPServer`** (pinned `mcp>=2.3,<3`; in 2.x the handlers are constructor arguments, not decorators):
  - `on_list_tools` returns only `ROLE_TOOLS[role]`;
  - `on_call_tool` looks the name up in the role's registry and builds the `TOOL_NOT_AVAILABLE` envelope itself for anything else (contract §3).
  - `# Decision:` the high-level server answers an unknown tool with the SDK's own error. Step 3.2a checks this, and the other SDK assumptions in this section, before anything is built on them. Already confirmed on this machine (step 3.0): `Server(on_list_tools=, on_call_tool=)`, `Server.streamable_http_app()`, `Client(server)` for the in-process transport and `mcp.server.streamable_http_manager` all import under 2.3.0. Not yet confirmed: how a custom `/version` route is added next to `/mcp`, and what the SDK returns for an unknown tool name.
  - **Fallback:** if 3.2a finds an unworkable 2.x gap, pin `mcp<2` (1.30.0 resolves) and send the Lead a `CR`; the decorators exist there.
- **Every handler runs inside one wrapper.** The wrapper:
  1. takes the process lock;
  2. starts the tool budget;
  3. runs the handler;
  4. turns any exception into `INTERNAL`: one sanitised line, with the detail and an error id in the log;
  5. returns the envelope as structured content and as JSON text.
- **The registry** holds `ToolSpec(name, kind, input_schema, handler)`. `WRITE_TOOLS` is derived from `kind` and exported for the client.
- **`/version`** runs `git rev-parse HEAD` and `git status --porcelain` once at startup. Outside a git checkout it returns `{"commit": null, "dirty": null}`, never an invented value.
- **Binding:** `127.0.0.1` only (contract §2).

**Backend** (`backend/`):
- **`http.py`:** one async `httpx` client. Every response is classified once:

  | Class | Responses |
  |---|---|
  | `Ok` | 200, 201, 206 |
  | `NotForwarded` | `injected_502`; the proxy's 401 object, which also means the session expired, so re-init before the retry |
  | `Expired` | GLPI's 401 array (contract §3: both 401 forms mean expiry). A `200 []` is classified by the caller (contract §4.1). |
  | `Lost` | `injected_timeout`, `upstream_timeout`, `upstream_unreachable`, our own timeout, a GLPI 5xx |
  | `GlpiError(code)` | any other GLPI error array |

  A read retries on `NotForwarded` and `Lost`. For a write, `Lost` means `Unknown`.
- **`legacy_rest.py`** holds:
  - the session: open, and at most 2 re-inits per call;
  - `ensure_scope(entity_id, recursive)` with a cached current scope (delta 1);
  - paging to the `Content-Range` total;
  - the `[]` rules: from a collection GET, the empty check; from a read by id or a search, expiry;
  - retries.
- **`entities.py`:**
  - the entity tree cache, refreshed once when a path does not resolve;
  - the `Root` → `Root entity` mapping, with a `# Decision:` comment;
  - exact path resolution;
  - the subtree check.

**Tool layer** (`tools/`):
- **`common.py`** holds every invariant once, so no tool can skip one:
  - `resolve_scope(entity_path)` refuses `OUT_OF_SCOPE` before any GLPI call;
  - `check_before_create(itemtype, key)`;
  - `resolve_unknown(…)` looks up again, up to 3 times (contract §4.2);
  - `readback(…)` implements contract §4.3, including the User and ITILFollowup rules;
  - the budget's `write_sent` flag decides between `UPSTREAM_UNAVAILABLE` and `unknown`.
- **Each tool** is a short composition of these helpers, one module per task family.
- **`tickets.py`** builds the `RECONKEY-` and `RECONITEMS-` markers and compares them exactly, in code.

**Client** (`client.py`). This is the interface the agents and the harness use (delta 2):

```python
class ToolClient(Protocol):
    def list_tools(self) -> list[str]: ...
    def call(self, tool: str, args: dict) -> dict: ...   # always a contract §3 envelope; never raises for tool-level problems
    def close(self) -> None: ...

def connect(role: str, entity_path: str, *, log_file: Path) -> ToolClient: ...   # launch the server, wait for /version
```

- **Sync on top of the async SDK client** (through a blocking portal), so agent code stays plain sequential Python.
- **Client-side failures become envelopes.** A transport failure, or a client timeout (budget + 60 s):
  - on a write tool returns `{"status": "unknown", "safe_to_retry": true, …}`;
  - on a read tool returns `refused` with `UPSTREAM_UNAVAILABLE`.
- **Launch:**
  - the child runs `[sys.executable, "-m", "mcp_server"]` on a free port on `127.0.0.1`. `# Decision:` it uses the parent's own interpreter, never a bare `python` from PATH, so the child always runs in the same venv, whether or not `uv run` started the parent;
  - credentials reach it only through the inherited environment, never argv;
  - its stdin is a pipe from the parent. When the parent dies, the child reads EOF, finishes its in-flight call and exits.
  - `# Decision:` the server does not poll the parent with `os.kill(pid, 0)`, because on Windows that call *terminates* the target process.

**Tests** (`testing/`, `tests/mcp/`):

| Layer | Runs against | Proves |
|---|---|---|
| Backend | `httpx.MockTransport` replaying every response shape: `200 []`, both 401 forms, `injected_502`, `injected_timeout`, `upstream_*`, 206 paging, GLPI error arrays | classification, retries, re-init, the empty check, paging |
| Tools (test names start with the tool's name) | `FakeBackend`: an in-memory entity tree and items, with scripted outcomes | success, each refusal code, `unknown` and check-before-create, `fields_match` |
| Registration | an in-memory MCP client session per role | the listed tools equal `ROLE_TOOLS`; `TOOL_NOT_AVAILABLE`; an unknown role stops startup |
| Live (`-m live`) | the real proxy, with the server in the test process over the SDK's in-memory transport ("one process", delta 10) | create → read back through the paired read tool → delete or purge, per write tool (contract §11) |

- **Live tests touch scratch records only:**
  - names `zz-p3-<8 hex>`, computer serials `ZZTEST-<8 hex>`;
  - cleanup in `finally`;
  - seed records are never touched.

  When the credentials or the proxy are missing, a live test is *skipped* with a reason. The gate then fails on the skip, visibly.
- **`fake_client.py`:**
  - `FakeClient(handlers: dict[str, Callable | dict])` with a call log;
  - the envelope builders `ok()`, `refused()` and `unknown()`.

  It is the only source of envelope shapes for the agents. Agent B builds its stateful fake on top of it.
- **`live_checks/`:** one script per check T1-T10. Each prints what it observed and a verdict, and never a secret:

  ```
  uv run python -m mcp_server.live_checks --all > test-output/live-checks.txt 2>&1
  ```

### 3.4 Agent A

```
workbook.py   load the 6 sheets → Row(sheet, row_no, cells: {column: str | None}, required: {columns marked *})
   │ pure
rules.py      contract §7 steps 1-2, offline: required fields first, then duplicate keys (subset → "duplicate of row N"; conflict → AMBIGUOUS)
   │
runner.py     sheets in contract order; steps 3-7 through tools: list_entity_tree, session_info.can_create, ensure_*
   │
report.py     reports/agent-a/<run_id>.json and .md; writes = Δ session_info.writes over the run
```

- **Blank cells:** after stripping the outer whitespace of the whole cell, a blank is `None`. No other normalisation happens. A value never comes from another row or from a default.
- **From envelope to row status:**

  | Envelope | Row status |
  |---|---|
  | `ok` | `created` or `matched_existing` |
  | `refused` | `skipped_with_reason`, with `code`, `reason` and `resolve_hint` copied over |
  | `unknown` | retried once in the same run, which is safe because the tool checks before it creates. If still unknown: `unknown`, with `glpi_id`. |

  A record found on that retry is reported `created`, with a note. The first call's lookup had found nothing, so this run created it.
- **Dependent rows:** a child whose parent row was skipped or is unknown is skipped with `NOT_FOUND`, naming the parent row.
- **`run_id`:** `a-<UTC yyyymmddThhmmssZ>`. Exit codes follow delta 6.
- **Tests:**
  - offline rule tests run on `workbook.xlsx` itself, for Locations r4 and Users r10, r23 and r2/r10;
  - runner tests use `FakeClient`, including the path from `unknown` to found-on-retry;
  - live: two runs.

### 3.5 Agent B

**Lifecycle** (contract §8.2-8.3):

```
            plan            ask once        answer "yes"                   every op final
 (start) ─► planned ──────► asked ────────► approved ───► finalising ───► done
                              │ anything else
                              └────────────► declined
 Killed in any phase: the restart resumes the latest run, unless it is done or declined; then run n+1 starts.
```

| Module | Does |
|---|---|
| `csvfile.py` | Reads with universal newlines and keeps the file's own line numbers (1: entity, 2: comment, 3: header). |
| `planner.py` | **Pure:** `(rows, computers raw and expanded, value maps, users) → Plan`.<br>- Serials match by exact equality.<br>- A serial repeated in the CSV, or matching more than one GLPI computer, goes to `duplicate_serial`; 0 matches goes to `unknown_serial`.<br>- Ops are field-level, blanks never clear, asset names are compared but never written.<br>- The output is sorted and canonical, which gives `plan_sha256`. |
| `checkpoint.py` | The `run_id` lifecycle; an atomic save after every status change. |
| `question.py` | Renders the plan, with the 6 downgrades listed separately. Asks on stdin or takes `--answer`, and records `question` and `answer` events. |
| `finalise.py` | Runs the ops in plan order: updates by computer id, then tickets by kind. For each op that is not final: an `op_start` event, the tool call, the status, a checkpoint save, then an `op_result` event. Unknown ops are retried once at the end. The phase becomes `done` only when nothing is `pending` or `unknown` (delta 7). |
| `audit.py` | A fresh scoped readback (`list_computers`, `list_discrepancy_tickets`): each op's target against GLPI's value, plus `writes`. |

**Why a kill cannot duplicate anything.** This argument is written up for the reviewer:

| Where the kill lands | GLPI | On restart |
|---|---|---|
| Before `op_start` | unchanged | the op is `pending`; compare-and-set writes it |
| After the write is sent, before the checkpoint | written | the op is `pending`; compare-and-set reads the target and returns `already_applied`; the marker lookup returns `matched_existing` |
| After the checkpoint | written and recorded | the op is final and is skipped |
| The agent is dead, but its server finishes the in-flight call | written by the orphan before it exits | as in the second row |

The checkpoint only orders the work; GLPI decides what is done. No window gives a second ticket, because the marker is looked up in GLPI before every create. No window gives a second effective update, because updates are compare-and-set.

**Tests:**
- **Planner:** a snapshot fixture built from the `findings.md` tables, asserting both columns of contract §8.1 (18 or 16 ops).
- **Unit kill tests:** a stateful fake (computers and tickets) on `FakeClient` raises `SimulatedKill(BaseException)` at each of the three windows above. A fresh runner on the same state dir must then end with no duplicate ticket, one effective update per field, and one question.
- **Live:** golden 04-07.

### 3.6 Harness

- **`status.py`:**
  - as in contract §9.1;
  - `--run <run_id>` also prints the last 20 events and the last non-`ok` envelope with its reason. That is the start of a "why did this turn fail" answer.
- **`procs.py`:**
  - runs a CLI as a subprocess with stdin closed, and captures its output to a file;
  - a `python` at the start of a golden step's `run` list is replaced with `sys.executable` (`# Decision:` as for the MCP launcher, so agents run in the harness's own venv);
  - `kill_on(event, n, match=None)` follows the transcript and hard-kills the agent when the nth matching event appears. `Popen.kill()` is `TerminateProcess` on Windows and SIGKILL elsewhere.
  - Only the agent is killed, as the evaluators will do.
- **`golden.py`:**
  - loads `golden/*.yaml` in file order;
  - refuses to start if `state/` holds an unfinished run;
  - writes `test-output/golden.txt`: each task's verdict, its failing assertions, and a last line `executed= passed= failed= skipped=`.
  - A task whose seed precondition fails is `skipped`, named with its reason, and never counted as passed.
- **Assertion kinds** (a closed set): `report`, `checkpoint`, `transcript`, `server_log`, `mcp` (call a read tool as a role and check the envelope), `proxy_calls_delta` and `exit_code`.

**Example task:**

```yaml
id: "06"
name: b-kill-resume
requires: [seed_computers]            # precondition; unmet → skipped, named
steps:
  - run: [python, -m, agents.agent_b, run, --csv, inventory.csv, --answer, "yes", --state-dir, "{state}"]
    kill_on: {event: op_start, n: 6}                       # mid-updates
  - run: [python, -m, agents.agent_b, run, --csv, inventory.csv, --state-dir, "{state}"]
    kill_on: {event: op_start, match: "ticket-", n: 1}     # mid-tickets
  - run: [python, -m, agents.agent_b, run, --csv, inventory.csv, --state-dir, "{state}"]
    expect_exit: 0
assert:
  - transcript: {run: latest, event: question, count: 1}
  - checkpoint: {phase: done}
  - mcp: {role: inventory, tool: list_discrepancy_tickets, each_marker_count: 1}
  - report: {file: audit, all: "match == true"}
  - server_log: {rule: forwarded_puts_per_op}             # delta 8
```

**The golden tasks** (run in this order, after one approved reset):

| # | Task | What it runs | Machine-checkable pass criterion |
|---|---|---|---|
| 01 | `a-first-run` | Agent A | 26 created, 14 matched existing, 14 skipped, 0 unknown; every row's status equals the `findings.md` table |
| 02 | `a-refusals` | asserts on 01's report | Locations r4 and Users r10 and r23 are `MISSING_REQUIRED_FIELD` (reported first); Users r9 is `CONFLICT`; r11's hint names `India > Engineering`; Entities r2 and r3 are `GLPI_RIGHT_MISSING`; Entities r4 is matched |
| 03 | `a-second-run` | Agent A again | every row created in 01 is now `matched_existing`; the skips are unchanged; `writes == 0` |
| 04 | `b-decline` | Agent B `--answer no` | phase `declined`; exactly one `question` event; `writes == 0`; the plan has the op count of the v3.1 column |
| 05 | `b-serial-proof` | asserts on 04's plan | `SN10` maps only to ENG-LT-010 (no ops for 011 or 012); the 4 duplicate and 2 unknown serials appear only in their tickets |
| 06 | `b-kill-resume` | above | above |
| 07 | `b-rerun-after-done` | Agent B again | a new run `-2`; 0 update ops; every ticket `matched_existing`; `writes == 0` |
| 08 | `scope-refusal` | `mcp` as inventory: `list_users(entity_path="Root > Acme > Europe")` | `OUT_OF_SCOPE`; `proxy_calls_delta == 0` |
| 09 | `empty-read-under-expiry` | repeats an empty scoped listing (up to 300 times) until the server log shows an expiry in mid-call | that call ends `empty_verified: true` after a logged re-init; no call returned an unverified empty list |
| 10 | `registration-live` | starts each role's server | the listed tools equal `ROLE_TOOLS`; inventory calling `ensure_user` gets `TOOL_NOT_AVAILABLE`; `/version` equals `git rev-parse HEAD` |

- Task 09 depends on expiry counting API calls, never on the seed, so it holds under the evaluators' unseen seed.
- Tasks 01-03 run before Agent B, so `kiran.naidu` exists by then (`findings.md`, Agent B).

### 3.7 Cross-cutting: transcripts, logs, secrets, debugging

**Agent transcript** (delta 4): `transcripts/<agent>/<run_id>.jsonl`, one JSON object per line:

```
{"ts", "run_id", "pid", "seq", "event", …}
event ∈ run_start (agent, role, entity, args, server_log) | tool_call | tool_result (envelope) |
        question | answer (answer, source) | phase | op_start | op_result | report_written | run_end (exit_code)
```

- Each line is one write followed by a flush.
- A reader drops a malformed *last* line and says that it did.
- Dev runs on teammate branches are not committed. The committed transcripts come from Phase 4's run on `main`, plus the recorded agent turn.

**Server log** (delta 5): `logs/mcp/<role>-<UTC>-<pid>.jsonl`, or the path in `GLPI_MCP_LOG_FILE`, which the launcher sets and records in `run_start`. Its events:

| Event | Fields |
|---|---|
| `startup` | role, entity, `seed_fingerprint`, commit |
| `http` | method; path without its query; status; fault class; attempt; ms |
| `write_forwarded` | method, itemtype, id |
| `reinit` | reason |
| `tool` | name, status, code, ms |
| `error` | id, one sanitised line |

It never holds headers, bodies or tokens.

**Secrets:**
- Credentials come from the environment. If they are absent, the process itself reads the file named by `GLPI_ENV_FILE` (default `./.env`). No session prints it, and the Bash hook blocks reading `.env`.
- Both logs and transcripts pass through a masking filter that replaces any credential value with `[REDACTED]`, as defence in depth. A unit test proves the filter works.
- A token never appears in argv: the launcher passes the environment.

**Debugging** (the live session's "read a failed transcript"):
- Every `refused` or `unknown` envelope names the fault behind it (for example `504 injected_timeout after PUT /Computer/23`), so the transcript alone tells why a turn died.
- `harness status --run` shows the end of the run.

---

## 4. Contract v3 deltas (the Lead applies them in 3.0; teammates build against v3)

| # | Contract § | Change | Why |
|---|---|---|---|
| 1 | §4.1 | `POST /changeActiveEntities` is faulted like a write, but it is idempotent:<br>- it is retried on any failure;<br>- it is never `unknown`;<br>- it is not counted in `writes`.<br><br>`ensure_scope` skips the call when the cached scope already matches. The cache is cleared on re-init and on any failed scope call. Safe because one lock serialises each process's calls. | G-4; fewer API calls mean fewer faults and expiries. |
| 2 | §9 | The `ToolClient` interface and its client-side envelopes (§3.3). | The agents and the harness share one client. |
| 3 | §2, §9 | Launcher:<br>- a child server on a free `127.0.0.1` port;<br>- secrets only through the environment;<br>- `/version` as the readiness check;<br>- exit on stdin EOF after the in-flight call;<br>- `killSession` on shutdown. | G-8 |
| 4 | §9.1 | The transcript event schema and the append rules (§3.7). | G-9; the status view and the gates read one format. |
| 5 | §2 | The server's JSONL log, with `write_forwarded` events; its path is recorded in `run_start`. | G-7 |
| 6 | §9.1 | Exit codes for both agents:<br>- 0: done;<br>- 2: declined;<br>- 3: refused at start (entity mismatch, unreadable input);<br>- 4: `unknown` ops remain;<br>- 1: internal. | The harness asserts on them. |
| 7 | §8.3 | `done` only when every op is final. Unknown ops are retried once at the end of finalise; otherwise exit 4, and the run stays resumable. | Completes the lifecycle. |
| 8 | §11 | Agent B gate, write count: for each update op, at most one forwarded PUT. An extra PUT must follow an `unknown` result, or an `op_start` with no `op_result`, for the same op. | The v2 wording fails in the very kill window it is meant to test. |
| 9 | §9.1 | The golden task list (§3.6), the YAML schema and the assertion kinds. An unmet seed precondition gives `skipped`, named. | Completes review item P1-8. |
| 10 | §11 | "One process" means live tests run the server in-process over the SDK's in-memory MCP transport. Scratch naming rules. | Makes the claim literally true. |
| 11 | §7 | Agent A:<br>- one in-run retry of `unknown`, with the provenance note;<br>- dependent rows name their parent row;<br>- `run_id` format. | §3.4 |
| 12 | §2 | `GLPI_ENV_FILE`. | G-3 |
| 13 | §9 | If U1 is confirmed: both agents are deterministic Python programs. | G-12 |

**v3.1** (after 3.2c): the T1-T10 results go into `findings.md`, and the contract picks one column of §8.1 for the golden tasks to assert.

---

## 5. How Phase 3 runs in Claude Code

### 5.1 Agent map

| Agent | Session root | Branch | Owns | Model |
|---|---|---|---|---|
| Lead | `D:\Software Development\assignment-pack` | `main` | the contract, findings, `WORKLOG.md`, `CLAUDE.md`, shared scaffolding (§3.2), `transcripts/agent-turn/`, merges | opus |
| MCP teammate | `D:\wt\mcp` | `feat/mcp-server` | `mcp_server/`, `tests/mcp/`, `docs/tool-catalog.md` | opus |
| Agent A teammate | `D:\wt\agent-a` | `feat/agent-a` | `agents/agent_a/`, `tests/agent_a/` | sonnet; switch to opus if a gate fails twice |
| Agent B teammate | `D:\wt\agent-b` | `feat/agent-b` | `agents/agent_b/`, `harness/`, `golden/`, `tests/agent_b/`, `tests/harness/` | opus |
| Subagents | inside any session | none | `glpi-explorer` (sonnet), `test-runner` (haiku), `spec-auditor` (sonnet) | as in their files |

Each session's transcript folder under `~/.claude/projects/` (for example `D--wt-mcp`) is recorded in `WORKLOG.md` in step 3.1, and kept after the worktree is removed.

### 5.2 Sessions and the messaging channel

**Decision:** each teammate is its own Claude Code session, started inside its worktree. For example, open the worktree folder in its own VS Code window, or run `claude` from that folder. This is because:
1. its transcript then lands in that worktree's folder under `~/.claude/projects/`, which assignment §05 asks us to collect;
2. the hooks resolve paths against the session's root (G-11), so the pack stays protected;
3. a teammate cannot edit another area's checkout by accident.

**Messages** go between these sessions with `SendMessage`; the Lead finds them with `ListAgents`.
- Agent Teams may be used instead **only if** step 3.1 shows it can start a teammate rooted in a given worktree.
- If neither channel works, the user relays messages by hand, and `WORKLOG.md` says so.
- Step 3.1's smoke check decides, and `WORKLOG.md` records the result. Agent Teams and messaging sessions both meet assignment 04·04.

### 5.3 Message protocol

Every message starts with its tag. The Lead copies each one into `WORKLOG.md`: time, from → to, tag, and the text or a faithful summary.

| Tag | From → to | Must contain |
|---|---|---|
| `KICKOFF` | Lead → teammate | area, worktree, owned paths, sections to read, first deliverable, gate command and pass criterion |
| `ACK` | teammate → Lead | cwd, branch, `git rev-parse --short HEAD` |
| `CR` | teammate → Lead | contract §, the proposed text, the reason, who is affected |
| `CONTRACT` | Lead → all | the new version, what changed, what each teammate must do |
| `HANDOFF` | teammate → Lead (or another teammate) | `Task -> Files touched -> Exact command -> Pass criterion`, the commit sha, the `test-output/` path with counts |
| `BUG` | teammate → owner (cc Lead) | tool, args, envelope seen, envelope expected, a command that reproduces it |
| `GLPI` | teammate ↔ Lead | a slot request, a reset notice, a slot release (§5.4) |
| `MERGED` | Lead → all | the merged sha, the rerun counts, and "merge main into your branch now" |

**Example:**

```
HANDOFF feat/mcp-server @ <sha>
Task: M1 interface drop (envelope builders, ToolClient + launcher, FakeClient + fixtures, registration tests)
Files: mcp_server/envelope.py, mcp_server/client.py, mcp_server/roles.py, mcp_server/testing/fake_client.py,
       mcp_server/testing/fixtures/*.json, tests/mcp/unit/test_registration.py
Command: uv run python -m pytest tests/mcp -v -rA -m "not live" > test-output/mcp-m1.txt 2>&1
Pass: 0 failed, 0 errors; registration tests for both roles present; executed=<n> passed=<n> failed=0 skipped=<n>
```

### 5.4 Shared GLPI protocol

GLPI and the proxy are one mutable resource shared by four sessions.

| Who | May do without asking | Needs a slot from the Lead |
|---|---|---|
| MCP live tests | create, read back and delete scratch records (`zz-p3-…`), always cleaned up | none |
| Agent A | live runs (they are additive and idempotent) | none |
| Agent B | `--answer no` runs (0 writes) | any `--answer yes` run: it changes seed computers, and inventory.bot cannot delete its own tickets |
| Anyone | none | a reset; a change to the proxy seed |

**A slot works like this:**
1. The teammate sends `GLPI slot request`.
2. The Lead asks the user to approve the reset; the hook also asks.
3. The Lead runs `docker compose down -v && docker compose up -d --build` and clears `state/`.
4. The Lead broadcasts `GLPI reset at <time>: Agent A records are gone`.
5. The requester runs, then sends `GLPI slot released`.

Every reset is logged in `WORKLOG.md`: who asked, the user's approval, and the time.

**Faults during parallel work:**
- Session expiry is oldest-first across all clients, and faults follow the global call number, so parallel live work shifts everyone's faults.
- Nobody may assume a schedule. `proxy/logs/faults.log` is for debugging only; no test reads it, because grading runs with the log off.
- A killed process that never called `killSession` leaves a live token, which absorbs the next expiry. That is harmless, but it explains odd expiry timing.

### 5.5 Subagents, skills and context

- **Each teammate:**
  - `test-runner` runs its gate commands and saves `test-output/`;
  - `glpi-explorer` answers questions about GLPI's source in ≤10 lines;
  - `spec-auditor` audits the branch before each `HANDOFF`;
  - it uses the skills `gate-verification` (before every `HANDOFF`) and `glpi-mcp-invariants` (MCP).
- **The Lead:**
  - `ponytail-review` and `spec-auditor` on each merge diff;
  - `test-runner` for reruns on `main`;
  - `transcript-and-worklog` for `WORKLOG.md`.
- **Context:**
  - a teammate reads only its sections of this file and the contract sections its `KICKOFF` names;
  - before auto-compaction it runs `/compact Preserve contract version, owned paths, gate command, failing test names, open messages`;
  - long suites (live, golden) run in the background.

### 5.6 When to pause

- **Ask the user first:**
  - a reset;
  - a change to the proxy seed;
  - `git worktree remove`, `git branch -D`, any force push;
  - the decisions in §9.
- **Keep going without asking:**
  - edits in your own paths;
  - tests;
  - live runs that §5.4 allows;
  - commits by path on your own branch;
  - `CR` messages.

---

## 6. Implementation phases

```
          3.0           3.1          3.2                          3.3                    3.4              3.5
Lead      scaffold,     worktrees,   record T1-T10, v3.1,         answer CRs, review     review, merge    GLPI slots and resets,
          v3, WORKLOG   KICKOFF      merge M1                                            M2, agent turn   fast merges M2.x
MCP       ·             ACK          skeleton → backend →          18 tools, live tests,  HANDOFF          fix BUGs
                                     T1-T10 → interface drop      catalog
Agent A   ·             ACK          loader, rules 1-2, report    runner on FakeClient   ·                merge main → 2 live runs → HANDOFF
Agent B   ·             ACK          CSV, planner, checkpoint,    finalise, audit,       ·                merge main → decline → slot →
                                     harness skeleton             golden runner + YAMLs                   kill and resume → HANDOFF
```

**Critical path:** MCP skeleton → backend → T1-T10 → interface drop (M1) → tools → M2 → agents live → handoffs. The agents' offline work runs alongside it, so they are ready to go live as soon as M2 lands.

Commands run from the worktree's root, and every Python command goes through `uv run`, which always uses that worktree's own `.venv`. There is no activation step. Where this file writes a bare `python -m …` (the runtime view, the golden YAML), run it as `uv run python -m …`.

### 3.0 Lead bootstrap on `main` (Lead, serial)

1. Apply the §4 deltas as contract v3, and record the answers to U1-U3.
2. Build the shared scaffolding (§3.2, the Lead's rows): `pyproject.toml` (`uv add mcp httpx openpyxl pyyaml`, `uv add --dev pytest`), `uv.lock`, `.python-version` (3.11), `pytest.ini`, `.gitignore`, package `__init__.py` files, `agents/common/` and `tests/common/`.
3. Create `WORKLOG.md` with:
   - the planned agent map and the ownership table;
   - empty logs for communication, gates, resets, where the split failed, transcript folders and redactions.
4. Record the baseline that the pack is intact:

   ```
   cd proxy && uv run python -m unittest -v test_proxy > ../test-output/proxy.txt 2>&1
   ```
5. Check G-13: find or install the `claude` CLI that 3.4 needs, and note its path in `WORKLOG.md`.
6. Commit by path.

**Gate G0:**
- `uv run python -m pytest tests/common -v -rA > test-output/common.txt 2>&1` gives 0 failed;
- `uv run python -c "import mcp, httpx, openpyxl, yaml"` exits 0;
- `uv lock --check` exits 0 (the lock matches `pyproject.toml`);
- `git status` is clean.

### 3.1 Worktrees and team start (Lead and user)

1. **Lead:** `git worktree add -b feat/mcp-server D:\wt\mcp main`, and the same for `feat/agent-a` (`D:\wt\agent-a`) and `feat/agent-b` (`D:\wt\agent-b`).
2. **User, in each worktree:**
   - `uv sync`, which builds the worktree's own `.venv` from `uv.lock`, the `dev` group included;
   - set `GLPI_ENV_FILE` to the main checkout's `.env`;
   - start the Claude Code session there (§5.2).
3. **Lead:** sends a `KICKOFF` to each teammate (Appendix A). Each replies with an `ACK`.
4. **Lead:** records in `WORKLOG.md` the session names, the transcript folders and the messaging channel that works.

**Gate G1:**
- three `ACK`s whose cwd and branch match the agent map;
- three new folders in `~/.claude/projects/`.

### 3.2 Foundation (parallel; the MCP teammate is on the critical path)

**MCP teammate:**
- **a. Walking skeleton:**
  - `config.py`, `/version`, the low-level server with the role registry and stub tools;
  - `TOOL_NOT_AVAILABLE`, the masked log, the registration tests.

  This proves the §3.3 SDK assumptions first.
- **b. Backend core:**
  - response classification;
  - session and re-init;
  - scope and the scope cache;
  - paging, the empty-read check and retries;
  - backend unit tests on `MockTransport`.
- **c. T1-T10** through the backend → `HANDOFF` with `test-output/live-checks.txt`.
- **d. Interface drop:**
  - envelope builders;
  - `ToolClient` and the launcher;
  - `FakeClient` and fixtures

  → `HANDOFF`.

**Lead:**
- records T1-T10 in `findings.md`, each with the command that showed it;
- publishes contract v3.1 (the §8.1 column and any change a check forces) → `CONTRACT`;
- reviews and merges the interface drop (M1) → `MERGED`.

**Agent A teammate (offline):** the workbook loader, rules steps 1-2, the report writer, and their unit tests on `workbook.xlsx`.

**Agent B teammate (offline):**
- the CSV parser;
- the planner on a snapshot fixture (both §8.1 columns), the plan hash;
- the checkpoint store and lifecycle, the question rendering;
- the harness skeleton (`status`, the golden loader).

**Gate G2** (Lead, on `main` after M1):
- `uv run python -m pytest tests -v -rA -m "not live" > test-output/m1.txt 2>&1` gives 0 failed;
- `test-output/live-checks.txt` has a verdict for each of T1-T10;
- contract v3.1 has been announced.

### 3.3 Parallel build

- **MCP teammate:**
  - all 18 tools, built on the helpers;
  - a unit test per tool, and a live test per write tool;
  - `docs/tool-catalog.md`, with each tool's inputs, outputs, refusals, readback, and a "GLPI flaw it compensates for" column, which feeds `REPORT.md`.
- **Agent A teammate:**
  - the runner on `ToolClient` (steps 3-7);
  - the `unknown` retry, dependent rows and exit codes;
  - the report;
  - tests on `FakeClient`.
- **Agent B teammate:**
  - finalise and the audit;
  - the unit kill tests at all three windows;
  - the golden runner, the assertions and `procs.py`;
  - `golden/01-10` with the v3.1 column.
- **Expected messages:** a `CR` for any interface gap, and a `BUG` for any fixture that disagrees with the contract.

**Gate G3** (each teammate, on its own branch):

| Area | Command | Pass criterion |
|---|---|---|
| MCP | `uv run python -m pytest tests/mcp -v -rA > test-output/mcp.txt 2>&1` | contract §11: 0 failed; ≥1 unit test for each of the 18 tools, 1 live test for each of the 7 write tools, 1 registration test for each of the 2 roles; 0 skipped live tests |
| Agent A | `uv run python -m pytest tests/agent_a -v -rA > test-output/agent-a.txt 2>&1` | 0 failed |
| Agent B | `uv run python -m pytest tests/agent_b tests/harness -v -rA > test-output/agent-b.txt 2>&1` | 0 failed, including the three kill-window tests |

### 3.4 MCP integration (Lead)

1. The MCP teammate sends a `HANDOFF` with its G3 command and counts.
2. **Lead:**
   - runs `spec-auditor` and `ponytail-review` on `git diff main...feat/mcp-server`;
   - merges (M2);
   - reruns the MCP gate on `main` through `test-runner`;
   - compares the counts with the `HANDOFF`, and logs any difference in `WORKLOG.md`.
3. **Lead:** records the real agent turn (Appendix B) to `transcripts/agent-turn/`.
4. **Lead:** sends `MERGED` to both agent teammates, who merge `main` into their branches.

**Gate G4:**
- the MCP gate on `main` gives 0 failed, with counts equal to the `HANDOFF`'s;
- the agent-turn transcript shows ≥1 MCP tool call answered `status: ok`.

### 3.5 Agents live, then handoff

- **Agent A teammate:**
  - two live runs; the second must give `writes == 0`;
  - golden 01-03, run one at a time.
- **Agent B teammate:**
  - a live decline run (golden 04-05);
  - then a `GLPI` slot. After the reset, Agent A's first run goes first (as in the golden order), then golden 06, 07 and 08-10.
- **MCP teammate:**
  - fixes `BUG`s on `feat/mcp-server` and sends a `HANDOFF`;
  - the Lead fast-merges (M2.x) and sends `MERGED`.
- **Each agent teammate:** runs `spec-auditor` on its branch, then sends a `HANDOFF` carrying its contract §11 gate.

**Gate G5:**
- the contract §11 rows for Agent A and Agent B pass on their branches, with the latest `main` merged in;
- each of golden 01-10 has passed at least once on a teammate branch, with its output saved.

### Exit: what Phase 4 receives

- A `HANDOFF` for `feat/agent-a` and for `feat/agent-b`, each with its command and counts.
- `main` with the MCP server (M2.x), the agent-turn transcript, contract v3.x, and `findings.md` with T1-T10.
- `WORKLOG.md` with the agent map, every message, the gates, the resets, and where the split failed.
- **Phase 4 then:**
  1. merges A, then B;
  2. runs one approved reset;
  3. runs the full golden suite on `main` (giving `test-output/golden.txt` and the measured pass rate);
  4. reruns every gate;
  5. commits the killed-and-resumed transcript from golden 06.
- **Recommended in Phase 4:** a second golden run under another proxy seed (approved by the user, then restored). It rehearses the live session.

---

## 7. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| T1 or T8 fails, so fewer location or state updates | T1: likely | Both plans are already written (contract §8.1); v3.1 picks one; `REPORT.md` names the GLPI limitation. |
| The SDK lacks a needed hook: unknown-tool interception, a custom route beside Streamable HTTP, the in-memory transport | medium | 3.2a tests all three before anything is built on them. |
| Contention on the shared GLPI | high | §5.4 |
| A long golden suite: delays on 35% of list reads, and every write read back | high | Runs in the background; the time is measured in 3.5 and recorded in `WORKLOG.md`. |
| Areas drift from the contract | medium | One fake client, the `CR` protocol, `spec-auditor` before every `HANDOFF`. |
| Windows specifics: mixed CRLF, kill semantics, paths with spaces | medium | Universal newlines; `Popen.kill()`; the stdin-EOF watchdog; quoted paths. |
| Long sessions bloat their context | medium | Subagents take the noisy output; `/compact` with a preserve list. |
| A false claim (the costliest grading failure) | none, by design | Every number in `WORKLOG.md` or `REPORT.md` points to a file in `test-output/`. |

## 8. Out of scope for Phase 3

- **Tier 3:** only after Phase 4 is green.
  - The cheapest option is the mutation test: disable the subtree check in `backend/entities.py`, run its unit test (red), restore it (green), and save both outputs.
  - `/version` and the masked logs already exist, and `harness status --run` is the start of the "why did this turn fail" runbook.
- **The `/api.php` backend:** the user's decision; it goes under "left out" in `REPORT.md`.
- **`README.md`, `REPORT.md` and transcript packaging:** Phase 5. Phase 3 collects their inputs:
  - evidence of GLPI's flaws, in `findings.md` and the tool catalog;
  - where the split failed, in `WORKLOG.md`.

## 9. Decisions for the user

| # | Question | Recommendation | User's decision (2026-12-10) |
|---|---|---|---|
| U1 | Are Agent A and Agent B deterministic Python programs that call the MCP tools, or LLM-driven? | **Deterministic.** The rules leave no judgement calls, and determinism is what "a second run changes nothing", the golden criteria and kill-and-resume rely on. An LLM appears in the recorded real agent turn (Tier 1). `REPORT.md` lists "no LLM planner" under "left out". | **Deterministic.** Delta 13 applies. |
| U2 | Teammate channel: separate sessions with `SendMessage`, or Agent Teams? | Separate sessions rooted in each worktree (§5.2); step 3.1's smoke check confirms it. | **Separate sessions** rooted in each worktree. |
| U3 | Is the reset protocol (§5.4) approved: one reset in 3.5 for Agent B's approve runs, and one before Phase 4's suite? Each still needs your approval when it happens. | Yes | **Approved in principle.** Each reset is still confirmed when it happens. |
| U4 | How are Python and the dependencies managed? | uv: `pyproject.toml` + `uv.lock` + `.python-version`; `uv sync` per worktree; every command via `uv run`; `requirements.txt` exported for pip users | **uv.** |
| G-13 | How do we get the `claude` CLI for the recorded agent turn? | `npm install -g @anthropic-ai/claude-code` | **npm global install**, done in step 3.0. |

---

## Appendix A: `KICKOFF` messages

```
KICKOFF: MCP teammate
You own mcp_server/, tests/mcp/, docs/tool-catalog.md on feat/mcp-server (D:\wt\mcp). Nothing else.
Read: docs/phase-3-design.md §1.2, §3.1-3.3, §3.7, §4, §5, §6; docs/contract.md v3 §1-6, §10, §11; skill glpi-mcp-invariants.
Deliver in order: 3.2a skeleton, 3.2b backend core, 3.2c T1-T10 → HANDOFF, 3.2d interface drop → HANDOFF; then 3.3.
Gate: uv run python -m pytest tests/mcp -v -rA > test-output/mcp.txt 2>&1 → the contract §11 MCP criterion, with 0 skipped live tests.
Contract changes by CR to the Lead. GLPI use per §5.4. HANDOFF format per §5.3. Reply ACK with cwd, branch, short sha.
```

```
KICKOFF: Agent A teammate
You own agents/agent_a/, tests/agent_a/ on feat/agent-a (D:\wt\agent-a).
Read: docs/phase-3-design.md §1.2, §3.1, §3.2, §3.4, §3.7, §4, §5, §6; docs/contract.md v3 §3, §5.1, §6, §7; findings.md "Agent A".
Start offline (3.2): loader, rules steps 1-2, report. Use mcp_server.testing.fake_client once M1 is merged; live only after M2.
Gate: uv run python -m pytest tests/agent_a -v -rA > test-output/agent-a.txt 2>&1 → 0 failed; then two live runs, the second with writes == 0.
Reply ACK with cwd, branch, short sha.
```

```
KICKOFF: Agent B and harness teammate
You own agents/agent_b/, harness/, golden/, tests/agent_b/, tests/harness/ on feat/agent-b (D:\wt\agent-b).
Read: docs/phase-3-design.md §1.2, §3.1, §3.2, §3.5-3.7, §4, §5, §6; docs/contract.md v3 §3, §5.2-5.4, §6, §8, §9, §11; findings.md "Agent B".
Start offline (3.2): CSV parser, pure planner on a snapshot fixture, checkpoint, question, harness skeleton.
No --answer yes run without a GLPI slot (§5.4).
Gate: uv run python -m pytest tests/agent_b tests/harness -v -rA > test-output/agent-b.txt 2>&1 → 0 failed; then golden 06 per contract §11 (as amended by delta 8).
Reply ACK with cwd, branch, short sha.
```

## Appendix B: the recorded real agent turn (Lead, step 3.4)

1. **Start the onboarding server**, in a shell that has `GLPI_ENV_FILE` set:

   ```
   GLPI_MCP_ROLE=onboarding GLPI_MCP_ENTITY="Root > Acme" GLPI_MCP_PORT=8765 uv run python -m mcp_server
   ```
2. **Write `transcripts/agent-turn/mcp.json`:**

   ```json
   {"mcpServers": {"glpi": {"type": "http", "url": "http://127.0.0.1:8765/mcp"}}}
   ```

   It holds no secrets; the server reads them from its own environment.
3. **Run one headless turn** with only that server attached, and save its stream to `transcripts/agent-turn/<id>.jsonl`. The intended command is below. Check every flag against `claude --help` first; the CLI was not on PATH when this file was written (G-13).

   ```
   claude -p "Report this session's entity, then list its locations." \
     --mcp-config transcripts/agent-turn/mcp.json --strict-mcp-config \
     --allowedTools "mcp__glpi__session_info,mcp__glpi__list_locations" \
     --output-format stream-json --verbose > transcripts/agent-turn/<id>.jsonl
   ```
4. The headless run also writes its own session file under `~/.claude/projects/`. Record it in `WORKLOG.md`, so Phase 5 packages it.
