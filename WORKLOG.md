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

Session names (from `ListAgents`, 2026-12-10 15:30 UTC): Lead `assignment-pack-ce`, MCP `mcp-b2`, Agent A `agent-a-9b`, Agent B `agent-b-88`. Four older sessions (`assignment-pack-df`, `-e8`, `-ea` and a CLAUDE.md fork) were already running and are not part of the team.

| Time (UTC) | From → to | Tag | Message |
|---|---|---|---|
| 2026-12-10 15:30 | Lead → `mcp-b2` | KICKOFF | Area: MCP server. Worktree `D:\wt\mcp`, branch `feat/mcp-server`. Owns `mcp_server/`, `tests/mcp/`, `docs/tool-catalog.md`. Read design §1.2, §3.1-3.3, §3.7, §4, §5, §6, contract v3 §1-6, §10, §11 and the `glpi-mcp-invariants` skill. Stack: uv, `mcp` 2.3.0 (constructor handlers); step 3.2a must verify the `/version` route next to `/mcp`, the SDK's reply to an unknown tool, and `Client(server)` in-process, else send a CR (fallback `mcp<2`). Deliver 3.2a, 3.2b, 3.2c (T1-T10, HANDOFF), 3.2d interface drop (HANDOFF), then 3.3. Gate: `uv run python -m pytest tests/mcp -v -rA > test-output/mcp.txt 2>&1`, contract §11 MCP criterion. ACK with cwd, branch, short sha (expect `b64104f`), `import mcp` result. |
| 2026-12-10 15:30 | Lead → `agent-a-9b` | KICKOFF | Area: Agent A. Worktree `D:\wt\agent-a`, branch `feat/agent-a`. Owns `agents/agent_a/`, `tests/agent_a/`; `agents/common/` is Lead-owned, use only. Read design §1.2, §3.1, §3.2, §3.4, §3.7, §4, §5, §6, contract v3 §3, §5.1, §6, §7, §9, §9.1, findings "Agent A". Deterministic program (U1), ToolClient only. Start offline: loader, rules steps 1-2, report, tests on `workbook.xlsx`; runner on `fake_client` after M1; live only after `MERGED` for M2. Gate: `uv run python -m pytest tests/agent_a -v -rA > test-output/agent-a.txt 2>&1`, then two live runs, second with `writes == 0`. ACK with cwd, branch, short sha, `import openpyxl` result. |
| 2026-12-10 15:30 | Lead → `agent-b-88` | KICKOFF | Area: Agent B and harness. Worktree `D:\wt\agent-b`, branch `feat/agent-b`. Owns `agents/agent_b/`, `harness/`, `golden/`, `tests/agent_b/`, `tests/harness/`; `agents/common/` use only. Read design §1.2, §3.1, §3.2, §3.5-3.7, §4, §5, §6, contract v3 §3, §5.2-5.4, §6, §8, §9, §9.1, §11, findings "Agent B". Deterministic program (U1). Start offline: CSV parser, pure planner on a snapshot fixture (both §8.1 columns, 18 or 16 ops), checkpoint, question, harness skeleton. No `--answer yes` run without a GLPI slot; `--answer no` is free. Gate: `uv run python -m pytest tests/agent_b tests/harness -v -rA > test-output/agent-b.txt 2>&1`, three kill-window tests included, then golden 06. ACK with cwd, branch, short sha, `import yaml` result. |

| 2026-12-10 15:30 | `agent-b-88` → Lead | ACK | cwd `D:\wt\agent-b`, branch `feat/agent-b`, HEAD `b64104f`, `import yaml` works (PyYAML 6.0.4). Starting offline work: csvfile, planner on a snapshot fixture, checkpoint, question, harness skeleton. Will not run `--answer yes` without a slot; stays off `agents/common/`. |
| 2026-12-10 15:30 | `agent-a-9b` → Lead | ACK | cwd `D:\wt\agent-a`, branch `feat/agent-a`, HEAD `b64104f`, `import openpyxl` works (3.1.5). Reports a uv warning: `VIRTUAL_ENV` points at the main checkout's `.venv`, uv ignores it. Starting offline work: workbook.py, rules.py (steps 1-2), report.py, tests on `workbook.xlsx`. |
| 2026-12-10 15:30 | `mcp-b2` → Lead | ACK | cwd `D:\wt\mcp`, branch `feat/mcp-server`, HEAD `b64104f`, `import mcp` works (2.3.0). Starting 3.2a: the `/version` route beside `/mcp`, the SDK's unknown-tool behaviour, `Client(server)` in-process. |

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

Baseline recorded in step 3.0: the pack's own proxy tests, `cd proxy && uv run python -m unittest -v test_proxy > ../test-output/proxy.txt 2>&1`: 34 tests, OK (`test-output/proxy.txt`).

## 6. Transcript folders

Raw Claude Code sessions live in `~/.claude/projects/`. Never delete them; record each folder here before its worktree is removed.

| Session | Folder under `~/.claude/projects/` | Status |
|---|---|---|
| Lead (main checkout) | `d--Software-Development-assignment-pack` | exists |
| MCP teammate (`mcp-b2`) | `D--wt-mcp` | exists, 1 session file (checked 2026-12-10, step 3.1) |
| Agent A teammate (`agent-a-9b`) | `D--wt-agent-a` | exists, 1 session file |
| Agent B teammate (`agent-b-88`) | `D--wt-agent-b` | exists, 1 session file |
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
| | | | |

## 9. Resets of the shared GLPI

Who asked, the user's approval, and the time. Every reset also clears `state/`.

| Time (UTC) | Asked by | User approved | Reason |
|---|---|---|---|
| | | | |

## 10. Redactions

Every `[REDACTED]` replacement made in a transcript, with the file and what was replaced. None so far.

| File | What was replaced |
|---|---|
| | |
