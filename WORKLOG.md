# WORKLOG

Owner: Lead. This file is evidence for how Claude Code was run (assignment section 04). Every number in it points to a file in `test-output/`. Maintained with the `transcript-and-worklog` skill.

Plan: `docs/phase-3-design.md`. Interfaces: `docs/contract.md` (v3). Facts and decisions D1-D8: `docs/findings.md`.

## 1. Agent map

Planned in step 3.0; the session names, transcript folders and the working messaging channel are filled in at step 3.1 (§6).

| Agent | Session root | Branch | Owns | Model |
|---|---|---|---|---|
| Lead | `D:\Software Development\assignment-pack` | `main` | contract, findings, `WORKLOG.md`, `CLAUDE.md`, shared scaffolding, `transcripts/agent-turn/`, merges | opus (the user switched this session to sonnet during step 3.0) |
| MCP teammate | `D:\wt\mcp` | `feat/mcp-server` | `mcp_server/`, `tests/mcp/`, `docs/tool-catalog.md` | opus |
| Agent A teammate | `D:\wt\agent-a` | `feat/agent-a` | `agents/agent_a/`, `tests/agent_a/` | sonnet; switch to opus if a gate fails twice |
| Agent B teammate | `D:\wt\agent-b` | `feat/agent-b` | `agents/agent_b/`, `harness/`, `golden/`, `tests/agent_b/`, `tests/harness/` | opus |
| Subagents | inside any session | none | `glpi-explorer` (sonnet), `test-runner` (haiku), `spec-auditor` (sonnet) | as in their files |

The Lead owns these shared files, written in step 3.0: `pyproject.toml`, `uv.lock`, `.python-version`, `pytest.ini`, `.gitignore`, `agents/__init__.py`, `agents/common/` (`transcript.py`, `jsonio.py`), `tests/common/`. A file has one owner; to change one you do not own, send a `CR` or `BUG` message (design §5.3).

## 2. Decisions

| Date | Decision | By | Where it applies |
|---|---|---|---|
| 2026-12-10 | U1: both agents are deterministic Python programs; the only LLM use is the recorded agent turn | user | contract §9 (delta 13) |
| 2026-12-10 | U2: teammates are separate sessions, each rooted in its worktree, talking by `SendMessage` | user | design §5.2 |
| 2026-12-10 | U3: the reset plan is approved in principle (one in 3.5, one before Phase 4's suite); each reset is still confirmed when it happens | user | design §5.4 |
| 2026-12-10 | U4: uv manages Python and dependencies (`pyproject.toml`, `uv.lock`, every command via `uv run`) | user | design §9 |
| 2026-12-10 | G-13: the `claude` CLI is installed with `npm install -g` | user | §7 below |
| 2026-12-10 | `mcp` pinned `>=2.3,<3` (uv resolved 2.3.0). The 2.x low-level `Server` takes `on_list_tools` / `on_call_tool` in its constructor. Fallback if 3.2a finds a gap: `mcp<2` (1.30.0) | Lead | contract "Stack"; design §3.3 |

## 3. Communication log

Every message between sessions, copied here with time, from → to, tag and the text or a faithful summary. Tags are defined in design §5.3.

Session names (from `ListAgents`): Lead `assignment-pack-ce`. At 15:30 UTC: MCP `mcp-b2`, Agent A `agent-a-9b`, Agent B `agent-b-88`. From 15:39 UTC, after the resume described in §8: MCP `mcp-68`, Agent A `agent-a-13`, Agent B `agent-b-5a`. From 15:58 UTC, after the second resume: MCP `mcp-ec`, Agent A `agent-a-f9`, Agent B `agent-b-50`. Four older sessions (`assignment-pack-df`, `-e8`, `-ea` and a CLAUDE.md fork) were already running and are not part of the team.

| Time (UTC) | From → to | Tag | Message |
|---|---|---|---|
| 2026-12-10 15:30 | Lead → `mcp-b2` | KICKOFF | Area: MCP server. Worktree `D:\wt\mcp`, branch `feat/mcp-server`. Owns `mcp_server/`, `tests/mcp/`, `docs/tool-catalog.md`. Read design §1.2, §3.1-3.3, §3.7, §4, §5, §6, contract v3 §1-6, §10, §11 and the `glpi-mcp-invariants` skill. Stack: uv, `mcp` 2.3.0 (constructor handlers); step 3.2a must verify the `/version` route next to `/mcp`, the SDK's reply to an unknown tool, and `Client(server)` in-process, else send a CR (fallback `mcp<2`). Deliver 3.2a, 3.2b, 3.2c (T1-T10, HANDOFF), 3.2d interface drop (HANDOFF), then 3.3. Gate: `uv run python -m pytest tests/mcp -v -rA > test-output/mcp.txt 2>&1`, contract §11 MCP criterion. ACK with cwd, branch, short sha (expect `b64104f`), `import mcp` result. |
| 2026-12-10 15:30 | Lead → `agent-a-9b` | KICKOFF | Area: Agent A. Worktree `D:\wt\agent-a`, branch `feat/agent-a`. Owns `agents/agent_a/`, `tests/agent_a/`; `agents/common/` is Lead-owned, use only. Read design §1.2, §3.1, §3.2, §3.4, §3.7, §4, §5, §6, contract v3 §3, §5.1, §6, §7, §9, §9.1, findings "Agent A". Deterministic program (U1), ToolClient only. Start offline: loader, rules steps 1-2, report, tests on `workbook.xlsx`; runner on `fake_client` after M1; live only after `MERGED` for M2. Gate: `uv run python -m pytest tests/agent_a -v -rA > test-output/agent-a.txt 2>&1`, then two live runs, second with `writes == 0`. ACK with cwd, branch, short sha, `import openpyxl` result. |
| 2026-12-10 15:30 | Lead → `agent-b-88` | KICKOFF | Area: Agent B and harness. Worktree `D:\wt\agent-b`, branch `feat/agent-b`. Owns `agents/agent_b/`, `harness/`, `golden/`, `tests/agent_b/`, `tests/harness/`; `agents/common/` use only. Read design §1.2, §3.1, §3.2, §3.5-3.7, §4, §5, §6, contract v3 §3, §5.2-5.4, §6, §8, §9, §9.1, §11, findings "Agent B". Deterministic program (U1). Start offline: CSV parser, pure planner on a snapshot fixture (both §8.1 columns, 18 or 16 ops), checkpoint, question, harness skeleton. No `--answer yes` run without a GLPI slot; `--answer no` is free. Gate: `uv run python -m pytest tests/agent_b tests/harness -v -rA > test-output/agent-b.txt 2>&1`, three kill-window tests included, then golden 06. ACK with cwd, branch, short sha, `import yaml` result. |

| 2026-12-10 15:30 | `agent-b-88` → Lead | ACK | cwd `D:\wt\agent-b`, branch `feat/agent-b`, HEAD `b64104f`, `import yaml` works (PyYAML 6.0.4). Starting offline work: csvfile, planner on a snapshot fixture, checkpoint, question, harness skeleton. Will not run `--answer yes` without a slot; stays off `agents/common/`. |
| 2026-12-10 15:30 | `agent-a-9b` → Lead | ACK | cwd `D:\wt\agent-a`, branch `feat/agent-a`, HEAD `b64104f`, `import openpyxl` works (3.1.5). Reports a uv warning: `VIRTUAL_ENV` points at the main checkout's `.venv`, uv ignores it. Starting offline work: workbook.py, rules.py (steps 1-2), report.py, tests on `workbook.xlsx`. |
| 2026-12-10 15:30 | `mcp-b2` → Lead | ACK | cwd `D:\wt\mcp`, branch `feat/mcp-server`, HEAD `b64104f`, `import mcp` works (2.3.0). Starting 3.2a: the `/version` route beside `/mcp`, the SDK's unknown-tool behaviour, `Client(server)` in-process. |

| 2026-12-10 15:39 | Lead → `mcp-68`, `agent-a-13`, `agent-b-5a` | (plain nudge, no tag) | After the sessions were resumed (see §8): "Your session was resumed after the earlier one dropped off the session list; please continue your KICKOFF work. Nothing changed in the plan or contract. Reply with a one-line re-ACK (cwd, branch, short sha). Keep this session running; don't switch conversations in the panel." One message per teammate, naming that teammate's first task. |

| 2026-12-10 15:40 | `agent-a-13` → Lead | ACK (re-ACK) | cwd `D:\wt\agent-a`, branch `feat/agent-a`, HEAD `b64104f`; main is at `21a4094`, not merged (docs only, no need). Has read the design and contract and dumped `workbook.xlsx`. Next: `workbook.py`, `rules.py` steps 1-2, `report.py`, tests. **Question:** a step-2 subset duplicate has no refusal code in contract §3; plans `DUPLICATE_ROW` with a `# Decision:` comment unless told otherwise. |
| 2026-12-10 15:40 | `agent-b-5a` → Lead | ACK (re-ACK) | cwd `D:\wt\agent-b`, branch `feat/agent-b`, sha `b64104f`. Offline work: has read the design, contract and findings, extracted the seed computer and user fields for the planner fixture. Next: `csvfile.py`, the planner. |
| 2026-12-10 15:40 | `mcp-68` → Lead | ACK (re-ACK) with 3.2a findings | cwd `D:\wt\mcp`, branch `feat/mcp-server`, HEAD `b64104f`, clean. SDK probes on mcp 2.3.0 done; no CR needed. (1) `/version` works beside `/mcp` through `Server.streamable_http_app(custom_starlette_routes=[Route(...)])`, checked over real uvicorn on 127.0.0.1 and with `Client("http://127.0.0.1:<port>/mcp")`. (2) An unknown tool name reaches our own `on_call_tool` unchanged, so we return `TOOL_NOT_AVAILABLE` ourselves; a handler that raises gives the client `MCPError: Internal server error`, so every handler needs the wrapper. (3) `Client(server)` works in-process. Extra: the SDK does not validate call args against the listed input schema (an extra arg was accepted), so the wrapper must validate inputs itself. Next: skeleton (config, version, logsetup, roles, app, `__main__`, registration tests). |
| 2026-12-10 15:42 | Lead → all three | CONTRACT | Contract v3 amended in §7: a row skipped as a duplicate of an earlier row gets report code `DUPLICATE_ROW` (agent-side, no tool returns it). Approved as Agent A proposed. Affects Agent A only; MCP and Agent B need do nothing. The text is in `docs/contract.md` on `main` (`ae95eec`); merging `main` is optional until the next `MERGED`. Sent as three separate messages. Agent A's names the carry-on tasks and says step 1 (required fields) still comes first. The MCP message also accepts the 3.2a findings and adds guidance: since the SDK does not validate arguments, the one wrapper validates them itself and answers a missing or blank required input with `MISSING_REQUIRED_FIELD` (`details.fields`) and a wrong type or unknown value with `INVALID_VALUE`, never an exception. Agent B's message adds that golden 01/02 criteria are unchanged. |

| 2026-12-10 15:42 | `agent-a-13` → Lead | PROGRESS (not a HANDOFF) | `feat/agent-a` @ `23b2d18`. Done: `workbook.py`, `rules.py` steps 1-2, `report.py` and their tests; `uv run python -m pytest tests/agent_a -v -rA > test-output/agent-a.txt 2>&1` gave 57 passed, 0 failed, 0 skipped. On `workbook.xlsx`: exactly 3 rows stopped offline, all `MISSING_REQUIRED_FIELD` (Locations r4, Users r10, Users r23); Users r10 carries a note that it shares its key with r2; r9 and r11 pass steps 1-2; no step-2 duplicates or conflicts. `DUPLICATE_ROW` applied. **Question:** a later row that adds a cell which an earlier same-key row lacks is marked `AMBIGUOUS` for the group (contract defines only subset and conflict), to avoid filling a blank from a nearby row. Not done: `runner.py`, `__main__.py`, runner tests, live runs (wait for M1 and M2). |
| 2026-12-10 15:43 | Lead → `agent-a-13` | CONTRACT (answer) | Confirmed: group `AMBIGUOUS`, all rows skipped, every row named. Written into contract §7 step 2 on `main`. Rationale: merging would fill a blank from a nearby row or give an order-dependent `CONFLICT`. Also reported that the Lead's rerun reproduced 57 passed. |

| 2026-12-10 15:44 | `agent-a-13` → Lead | PROGRESS (not a HANDOFF) | `feat/agent-a` @ `3af4465`: `runner.py` and `__main__.py` drafted, **not tested** (no `FakeClient` until M1). Covers steps 3-7, the in-run retry of `unknown`, dependent rows, entity rows, `writes` as the delta of `session_info.writes`, transcript events and exit codes 0/1/3/4. The 57 offline tests still pass. Guesses about tool argument names and result keys are marked `ASSUMED` (4 places): `session_info.result.{entity_path, can_create{...}, writes}`; `list_entity_tree.result.entities[{id, path}]`; `ensure_*` args (`entity_path`, `name`/`login`, `first_name`, `last_name`, `email`, `profile`, `type`, `phone`, `parent_location`/`parent_category`, `recursive` bool; blank cells omitted) and result `{outcome, id, notes}`. Asks to be told when M1 is on `main`. |
| 2026-12-10 15:45 | Lead → `mcp-68` | (interface check, no tag in the protocol) | Sent Agent A's `ASSUMED` list and asked for "confirmed" or an amendment per line, ideally before 3.2d; the reply becomes the first section of `docs/tool-catalog.md` and the `fake_client` fixture shapes. Also asked for the `list_*` result keys and row fields, and for Agent B's inventory-tool shapes in the 3.2d catalog draft. T1-T10 stay first. |
| 2026-12-10 15:45 | Lead → `agent-a-13` | (reply) | Verified the progress report (57 passed; diff only in `agents/agent_a/`; 4 `ASSUMED` markers). Told it the shapes went to MCP for confirmation, that M1 is not on `main` yet and it will be told when it is, and to re-read contract §7/§9.1 against `runner.py` and then idle rather than build speculative code. |

| 2026-12-10 15:45 | `agent-a-13` → Lead | PROGRESS (review of its own runner) | Re-read `runner.py` against contract §7 (with both amendments) and §9.1: nothing blocking. Matches: exit codes 0/1/3/4 (2 unused, it is Agent B's), `run_id` format, transcript events, `writes` as a delta (null, never 0, if either end can't be read), envelope mapping, dependent rows, rows inside a non-existent entity, Entities rows. **Gaps, its own choices:** (1) it checks `can_create` before the `ensure_*` call while references resolve inside the tool, so a row with both problems reports `GLPI_RIGHT_MISSING`, not `INVALID_VALUE`/`NOT_FOUND` (contract §7 puts references before the right); (2) a missing `can_create.entity` key reports `TOOL_NOT_AVAILABLE`, which §7 does not define; (3) `run_id` has one-second resolution, two same-second runs would share a transcript and overwrite a report. Also: transcript folder is `transcripts/agent-a/`. Idle until M1. |
| 2026-12-10 15:47 | Lead → `agent-a-13` | CONTRACT (answers) | (1) Keep the order; written into §7: steps 4 and 7 both happen inside `ensure_*`, so a row with both problems reports `GLPI_RIGHT_MISSING` and its notes say the reference was not checked. (2) Fail closed: a missing key reads as `false`, so `GLPI_RIGHT_MISSING` with a reason naming the missing key; `TOOL_NOT_AVAILABLE` is the wrong code (it means the role map). `can_create` always has all six keys (§5). (3) Do guard it: wait until no transcript or report for that `run_id` exists, keeping the format. Folders are `transcripts/agent-a/` and `reports/agent-a/`. |
| 2026-12-10 15:47 | Lead → `mcp-68` | CONTRACT (addendum to the interface check) | `session_info.result.can_create` must always hold all six keys (`entity`, `location`, `group`, `user`, `supplier`, `category`); contract §5 now says so. |
| 2026-12-10 15:47 | Lead → `agent-b-5a` | CONTRACT FYI | Report and transcript folders are `reports/agent-b/` and `transcripts/agent-b/` (hyphen), contract §9. Nothing else for Agent B. |

| 2026-12-10 15:47 | `agent-b-5a` → Lead | PROGRESS (not a HANDOFF) | `feat/agent-b` @ `bad8636`, offline part of 3.2 done and committed: `csvfile.py`, `planner.py`, `checkpoint.py`, `question.py`, `harness/status.py`, `golden.py` (loader and validator), `__main__.py` (`status`, `golden --list`). 112 passed, 0 failed (local run). Planner fixture from the seed dump and `findings.md`; asserts both §8.1 columns (18 or 16 ops) and plan-hash stability. A bug caught by its own shuffle test: duplicate-serial line numbers were listed in input order, which changed the plan hash; fixed. Next, without M1: `finalise.py`, `audit.py`, a stateful fake in `tests/agent_b` for the three kill windows, later moved onto `fake_client`. **Questions for the MCP teammate via the Lead:** (1) the `result` shape of `list_computers` (needs id, name, serial, `states_id`, `locations_id`, `users_id` as raw ids); (2) the `result.outcome` strings of `update_computer` on a real write (§5.2 names only `already_applied`). **Decision recorded:** a transient refusal (`UPSTREAM_UNAVAILABLE`, `SESSION_FAILED`) is stored as op status `unknown`, not `refused`, so it is retried once and then ends the run with exit 4, never `done` with an op unapplied. |
| 2026-12-10 15:49 | Lead → `agent-b-5a` | CONTRACT (answers) | (2) Pinned in §5.2: `update_computer` result `{outcome: "applied" \| "already_applied", computer_id, changed: [fields]}`; only those two outcomes, an `applied` result carries the `readback`. Decision accepted and written into §8.3, with `INTERNAL` added to the transient list (an `INTERNAL` refusal also leaves the outcome unsettled); `CONFLICT` is final `conflict`, every other refusal final `refused`. (1) `list_computers` shape forwarded to the MCP teammate with a proposal; until it answers, code against the proposal and keep the shape in one adapter function. |
| 2026-12-10 15:49 | Lead → `mcp-68` | (interface check, second item) | Forwarded Agent B's `list_computers` question with a proposed shape: `result.computers = [{id, name, serial, entity_path, states_id, locations_id, users_id}]` (raw ids) plus `empty_verified`, a `total`, all pages. Also told it that `update_computer` outcomes are now pinned in §5.2 (`applied` / `already_applied` with `changed`). To be answered together with Agent A's list. |

| 2026-12-10 15:48 | `agent-a-13` → Lead | DONE (for the three changes) | `feat/agent-a` @ `ef62c93`: 71 passed, 0 failed, 0 skipped (`test-output/agent-a.txt`; 57 earlier tests plus 14 new in `tests/agent_a/test_runner_local.py`). (1) Step order kept; rows with a reference get the note "Not checked: <column> '<value>' (the right is checked before references are resolved)". (2) Fail closed: an absent `can_create` key gives `GLPI_RIGHT_MISSING` naming the key, for `ensure_*` sheets and Entities rows; `TOOL_NOT_AVAILABLE` only when `can_create.entity` is true, since no tool creates entities. (3) `unique_run_id()` keeps the format and waits one second at a time while a transcript, `.json` or `.md` for that id exists; 5 tests, one per file kind. Idle until M1. |
| 2026-12-10 15:50 | Lead → `agent-a-13` | CONTRACT (acceptance) | All three accepted. `TOOL_NOT_AVAILABLE` when `can_create.entity` is true is correct and now written into §7 step 5. Told that the Lead's rerun reproduced 71 passed, that M1 is not on `main` yet, and that Agent B's and Agent A's tool-shape questions are with the MCP teammate. |

| 2026-12-10 15:50 | `mcp-68` → Lead | STATUS (not a HANDOFF) | 3.2a committed as `3f38f5d` (23 passed); 3.2b (backend core: response classification, session and re-init, scope cache, paging, verified empty reads, write outcomes, startup with entity resolution) committed as `5b7b246`. `uv run python -m pytest tests/mcp -v -rA` gave 83 passed, 0 failed, 0 skipped (`test-output/mcp-3.2b.txt`). **GLPI notice:** at the start of 3.2c db, glpi and proxy had exited with code 255 about 17 minutes earlier, probably a Docker restart. It did not reset anything; it ran `docker start` on the three existing containers (`assignment-pack-db-1`, `-glpi-1`, `-proxy-1`). Volumes intact; `/_proxy/health` answers with `seed_fingerprint` 4c388ec9; the proxy's `api_calls` is back at 0 because the proxy restarted. Next: T1-T10 scripts; will answer the interface check (tool shapes, `list_computers`, `update_computer`, the transient-only rule, `can_create` with six keys) in one reply before 3.2d; T7 will print all six `can_create` keys for both roles. |
| 2026-12-10 15:52 | Lead → `mcp-68` | GLPI (acknowledgement) | Accepted: restarting stopped containers is not a reset. Rule from now on: `docker start` of existing containers is allowed and must be reported; anything that recreates or removes them or touches volumes (`down`, `up --build`, `rm`, volume commands) needs a GLPI slot from the Lead. Asked it to answer the interface check as soon as it is a quick job, without delaying T1-T10, because Agent A is idle and Agent B is coding against a proposal. |

| 2026-12-10 15:58 | Lead → `mcp-ec` | (resume nudge) | Session resumed after the previous process stopped writing at about 15:53 UTC. Continue 3.2c; branch at `5b7b246` with 3 uncommitted files (live-check scripts and `test-output/live-checks.txt` in progress): check `git status`, commit work-in-progress by path as soon as it is coherent. Reply with which of T1-T10 are done and what it was running when it stopped (a long live check or a prompt waiting for approval). |
| 2026-12-10 15:58 | Lead → `agent-b-50` | (resume nudge) | Resumed; branch at `ae2e7c6`, clean. Continue. Asked for a PROGRESS message on the commits after `bad8636` (finalise and kill-window tests, runner/audit/adapters/CLI, `procs.run_step`, golden assertion kinds): sha, exact test command, executed/passed/failed/skipped counts, which kill windows are covered. Commit work-in-progress by path; say what it was doing when it stopped. |
| 2026-12-10 15:58 | Lead → `agent-a-f9` | (resume nudge) | Resumed. Nothing needed: branch at `ef62c93` (71 passed, accepted); stay idle until M1 is merged. |

All three KICKOFFs were sent with `SendMessage` and reported as delivered to each session's inbox. Common to all three: replies go to `assignment-pack-ce`; rules repeated: never read or print `.env`, all traffic via the proxy, stage by explicit path, never pipe test output through `tail`/`head`, HANDOFF format `Task -> Files touched -> Exact command -> Pass criterion`.

## 4. Subagent fan-outs

| Time (UTC) | Session | Subagent | Task | Result |
|---|---|---|---|---|
| | | | | |

## 5. Gate log

| Gate | Where | Command | Counts (file) | Result |
|---|---|---|---|---|
| G0 | `main` @ `4b2fd75` | `uv run python -m pytest tests/common -v -rA > test-output/common.txt 2>&1` | executed=24 passed=24 failed=0 skipped=0 (`test-output/common.txt`) | pass |
| G0 | `main` @ `4b2fd75` | `uv run python -c "import mcp, httpx, openpyxl, yaml"`; `uv lock --check` | both exit 0 | pass |
| G0 | `main` @ `4b2fd75` | `git status --short` before the rerun | empty | pass |
| G1 | `D:\wt\*` | three ACKs (cwd, branch, short sha) and the folders under `~/.claude/projects/` | ACKs from `mcp-b2`, `agent-a-9b`, `agent-b-88`: cwd and branch match the agent map, all at `b64104f`. Folders `D--wt-mcp`, `D--wt-agent-a`, `D--wt-agent-b` each hold 1 session file. | pass |

One G0 note: the first run of `tests/common` (before commit) had 1 failure, 23 passed. The failure was a wrong sort order in my own test's expected list, not in the code; the test was fixed and the suite rerun (24 passed) before the first commit of the code.

Spot checks by the Lead (not gates; the formal rerun happens at merge):

| Time (UTC) | What | Command | Counts | Compared with the teammate's claim |
|---|---|---|---|---|
| 2026-12-10 15:42 | Agent A progress report, `feat/agent-a` @ `23b2d18` | `uv run python -m pytest tests/agent_a -v -rA` in `D:\wt\agent-a`, output to a scratch file (not committed); `git diff --stat b64104f..HEAD` for the file list | executed=57 passed=57 failed=0 skipped=0 | Same as the teammate's `test-output/agent-a.txt` (57 passed). All 8 changed files are in Agent A's owned paths (`agents/agent_a/`, `tests/agent_a/`) or `test-output/`. |
| 2026-12-10 15:44 | Agent A runner progress, `feat/agent-a` @ `3af4465` | `uv run python -m pytest tests/agent_a -v -rA` in `D:\wt\agent-a`, scratch output; `git diff --stat 23b2d18..HEAD`; `grep -n ASSUMED agents/agent_a/runner.py`; import check of `runner` and `__main__` | executed=57 passed=57 failed=0 skipped=0; imports ok | Matches the claim (57 offline tests still pass, both modules import). Diff: `__main__.py`, `runner.py`, one line in `rules.py`, all in `agents/agent_a/`. The runner itself has no tests yet, as the teammate said. |
| 2026-12-10 15:47 | Agent B offline work, `feat/agent-b` @ `bad8636` | `uv run python -m pytest tests/agent_b tests/harness -v -rA` in `D:\wt\agent-b`, scratch output; `git diff --stat b64104f..HEAD`; grep of the seed snapshot fixture for token/password/secret | executed=112 passed=112 failed=0 skipped=0 (the 224 `PASSED` lines are each test twice: progress line and `-rA` summary); fixture: 0 matches | Matches the claim (112 passed). 18 files changed, all in `agents/agent_b/`, `harness/`, `tests/agent_b/`, `tests/harness/`. Both §8.1 columns are tested (`test_t1_proves_column_has_18_update_ops`, `test_t1_fails_column_has_16_update_ops`). No `test-output/agent-b.txt` yet; the teammate says it will be produced at the real gate. |
| 2026-12-10 15:48 | Agent A DONE report, `feat/agent-a` @ `ef62c93` | `uv run python -m pytest tests/agent_a -v -rA` in `D:\wt\agent-a`, scratch output; `git diff --stat 3af4465..HEAD`; read of the new test file's header and test names | executed=71 passed=71 failed=0 skipped=0 | Matches the claim and the teammate's committed `test-output/agent-a.txt` (71 passed). Diff: `runner.py`, `tests/agent_a/test_runner_local.py` (14 new tests), `test-output/agent-a.txt`. The new tests use a stub that fails on any tool call, so no envelope shape is invented. |
| 2026-12-10 15:51 | MCP status, `feat/mcp-server` @ `5b7b246` (commits `3f38f5d` 3.2a, `5b7b246` 3.2b) | `uv run python -m pytest tests/mcp -v -rA -m "not live"` in `D:\wt\mcp`, scratch output; `git diff --stat b64104f..HEAD`; `docker compose ps -a`; `curl /_proxy/health` | executed=83 passed=83 failed=0 skipped=0 (no `live` marker exists yet, so nothing reached GLPI); containers db, glpi, proxy running and healthy; volumes `assignment-pack_db_data`, `assignment-pack_glpi_data` present; `seed_fingerprint` `4c388ec9`, `api_calls` 0 | Matches the claim and the teammate's `test-output/mcp-3.2b.txt` (83 passed). All 23 changed files are in `mcp_server/`, `tests/mcp/` or `test-output/`. |

Baseline recorded in step 3.0: the pack's own proxy tests, `cd proxy && uv run python -m unittest -v test_proxy > ../test-output/proxy.txt 2>&1`: 34 tests, OK (`test-output/proxy.txt`).

## 6. Transcript folders

Raw Claude Code sessions live in `~/.claude/projects/`. Never delete them; record each folder here before its worktree is removed.

| Session | Folder under `~/.claude/projects/` | Status |
|---|---|---|
| Lead (main checkout) | `d--Software-Development-assignment-pack` | exists |
| MCP teammate (`mcp-b2`, then `mcp-68` after the resume) | `D--wt-mcp` | exists, 1 session file `0103ba52-8243-4d72-a3bc-8e9b69a3a1bf` (checked 2026-12-10, step 3.1; still 1 file after the resume) |
| Agent A teammate (`agent-a-9b`, then `agent-a-13`) | `D--wt-agent-a` | exists, 1 session file `7a977700-c7c5-4115-ab72-71ff53ce80ef` |
| Agent B teammate (`agent-b-88`, then `agent-b-5a`) | `D--wt-agent-b` | exists, 1 session file `43dccef8-cefb-4e4a-a5ec-33890b264198` |
| Recorded agent turn (`claude -p`) | to be recorded in 3.4 | |

Messaging channel in use: **separate sessions with `SendMessage`** (decision U2). The step 3.1 smoke check worked: `ListAgents` showed all three sessions, each KICKOFF was delivered, and each teammate replied with an ACK. No manual relay was needed. Agent Teams was not tried.

## 7. Environment notes

- Python 3.11.8 on Windows 11; uv 0.13.7. `uv.lock` pins 43 packages; `mcp==2.3.0`, `httpx==0.29.0`, `openpyxl==3.1.5`, `pyyaml==6.0.4`, `pytest==9.2.0`.
- `claude` CLI (gap G-13): installed with `npm install -g @anthropic-ai/claude-code`, version 2.1.341, at `C:\Program Files\nodejs\claude.cmd`. npm warned that the package's postinstall script is not covered by `allowScripts`; `claude --version` and `claude --help` still run. `claude --help` lists every flag that Appendix B of the design uses: `--mcp-config`, `--strict-mcp-config`, `--allowedTools`, `--output-format` (with `stream-json`), `--verbose` and `--print`. The headless turn itself has not been run yet (step 3.4).
- Worktrees created in step 3.1 with `git worktree add -b <branch> D:/wt/<name> main`, all at `b64104f`: `D:\wt\mcp` (`feat/mcp-server`), `D:\wt\agent-a` (`feat/agent-a`), `D:\wt\agent-b` (`feat/agent-b`). The user ran `uv sync` in each and set the user-level variable `GLPI_ENV_FILE` to the main checkout's credentials file (a path only).
- Agent A saw a uv warning in its session: `VIRTUAL_ENV` points at the main checkout's `.venv`, which does not match the worktree's `.venv`, so uv ignores it. Harmless, because every command runs through `uv run`; it shows the sessions inherited a shell where the main venv had been activated.
- One transient Git Bash fork failure (Win32 error 299) while the Lead listed a transcript folder; the check was repeated with the Glob tool and gave the result above.
- uv's cache is on C: and the repo is on D:, so `link-mode = "copy"` is set in `pyproject.toml`.

## 8. Where the split failed

Honest record of interface mismatches, merge friction, and work that had to be serialised or redone. Empty so far.

| Date | What happened | Cost | Fix |
|---|---|---|---|
| 2026-12-10 | The three teammate sessions ACKed, then dropped off `ListAgents` within minutes. Their session files showed the KICKOFF had been received, and the worktrees were still unchanged at `b64104f`. The user reported that the windows showed a different Claude Code conversation. Cause not confirmed: a session only receives messages while it is running, and switching the panel to another conversation ended the live one. | About 10 minutes of no teammate progress, plus two extra Lead turns. No work lost. | The user resumed each original conversation with `claude --resume <session-id>` in its worktree. The resumed sessions have new names: MCP `mcp-68`, Agent A `agent-a-13`, Agent B `agent-b-5a` (previously `mcp-b2`, `agent-a-9b`, `agent-b-88`). The session files, and so the transcript folders in §6, are unchanged: one file per teammate. Rule going forward: keep each teammate window on its own conversation. **Update 2026-12-10 15:55:** the cause above is not confirmed and may be wrong. At 15:55 all three teammates were absent from `ListAgents` while their branches showed new commits (Agent B: 4 since its last report; MCP: all ten `live_checks` scripts written). So `ListAgents` seems to leave out sessions that are mid-turn, and the earlier absence may have been the same effect: right after their ACKs the teammates were busy reading documents, which leaves no commits. The user's observation that a window showed another conversation is also true as reported. Lesson: a missing `ListAgents` row is not proof that a session is dead; check the branch for commits, and a message still reaches a busy session. |
| 2026-12-10 | Second stall. At 15:56 UTC the MCP and Agent B session files had not been written for about 3 minutes, no branch had moved since 15:55, and none of the three teammates was listed. The user judged the agents dead and resumed all three with `claude --resume <session-id>`; the new names are MCP `mcp-ec`, Agent A `agent-a-f9`, Agent B `agent-b-50`. Branch heads were identical before and after the resume (`5b7b246`, `ef62c93`, `ae2e7c6`). Cause unknown: the Lead could not tell a dead session from one waiting on an approval prompt or a long command; the sessions run in a mode that asks for approval. | About 5 minutes of no progress on the critical path; no work lost (MCP had 3 uncommitted files on disk). | Resume by session id. The three session files are still the only ones in `D--wt-mcp`, `D--wt-agent-a`, `D--wt-agent-b`. Teammates were asked to commit work-in-progress by path as soon as it is coherent, and to say what they were doing when they stopped. |

## 9. Resets of the shared GLPI

Who asked, the user's approval, and the time. Every reset also clears `state/`.

| Time (UTC) | Asked by | User approved | Reason |
|---|---|---|---|
| 2026-12-10 ~15:50 | none: **not a reset** | not needed | The stack (db, glpi, proxy) was found stopped (exit code 255, probably a Docker restart). The MCP teammate ran `docker start` on the three existing containers. Volumes intact, same seed fingerprint, no data removed; only effect: the proxy's `api_calls` counter went back to 0, which restarts its fault schedule. Recorded so the live-test timings are explained. |

## 10. Redactions

Every `[REDACTED]` replacement made in a transcript, with the file and what was replaced. None so far.

| File | What was replaced |
|---|---|
| | |
