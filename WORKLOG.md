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

| Time (UTC) | From → to | Tag | Message |
|---|---|---|---|
| | | | |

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

One G0 note: the first run of `tests/common` (before commit) had 1 failure, 23 passed. The failure was a wrong sort order in my own test's expected list, not in the code; the test was fixed and the suite rerun (24 passed) before the first commit of the code.

Baseline recorded in step 3.0: the pack's own proxy tests, `cd proxy && uv run python -m unittest -v test_proxy > ../test-output/proxy.txt 2>&1`: 34 tests, OK (`test-output/proxy.txt`).

## 6. Transcript folders

Raw Claude Code sessions live in `~/.claude/projects/`. Never delete them; record each folder here before its worktree is removed.

| Session | Folder under `~/.claude/projects/` | Status |
|---|---|---|
| Lead (main checkout) | `d--Software-Development-assignment-pack` | exists |
| MCP teammate | `D--wt-mcp` (expected) | to be confirmed in 3.1 |
| Agent A teammate | `D--wt-agent-a` (expected) | to be confirmed in 3.1 |
| Agent B teammate | `D--wt-agent-b` (expected) | to be confirmed in 3.1 |
| Recorded agent turn (`claude -p`) | to be recorded in 3.4 | |

Messaging channel in use: to be decided by the smoke check in step 3.1.

## 7. Environment notes

- Python 3.11.8 on Windows 11; uv 0.13.7. `uv.lock` pins 43 packages; `mcp==2.3.0`, `httpx==0.29.0`, `openpyxl==3.1.5`, `pyyaml==6.0.4`, `pytest==9.2.0`.
- `claude` CLI (gap G-13): installed with `npm install -g @anthropic-ai/claude-code`, version 2.1.341, at `C:\Program Files\nodejs\claude.cmd`. npm warned that the package's postinstall script is not covered by `allowScripts`; `claude --version` and `claude --help` still run. `claude --help` lists every flag that Appendix B of the design uses: `--mcp-config`, `--strict-mcp-config`, `--allowedTools`, `--output-format` (with `stream-json`), `--verbose` and `--print`. The headless turn itself has not been run yet (step 3.4).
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
