# GLPI MCP server, Agent A, Agent B and the golden-task harness

An MCP server over GLPI 11.0.12 (behind the fault proxy), two deterministic agents that use it, and a harness that runs ten golden tasks against the real stack.

- **MCP server** (`mcp_server/`): 18 task-shaped tools, two roles (`onboarding`, `inventory`), scoped readback after every write, `/version` endpoint. Tools and refusals: [`docs/tool-catalog.md`](docs/tool-catalog.md).
- **Agent A** (`agents/agent_a/`): `workbook.xlsx` to an organisation plus a reconciliation report.
- **Agent B** (`agents/agent_b/`): `inventory.csv` to a reconciliation of the computers in `Root > Acme > India > Engineering`, one human question, crash-safe finalise.
- **Harness** (`harness/`, `golden/`): `golden` runs the tasks, `status` shows runs.
- What was built and left out, and how Claude Code was run: [`REPORT.md`](REPORT.md). Agent map, messages and gates: [`WORKLOG.md`](WORKLOG.md).

## Run it (6 commands)

You need Docker, Git and [uv](https://docs.astral.sh/uv/) (uv fetches Python 3.11 itself). The credential values come separately from the assignment; the commands below never print them.

```
git clone <repository-url> assignment-pack && cd assignment-pack      # or unzip the submission and cd into it
cp .env.example .env                                                  # then open .env and fill in the values you were sent
docker compose up -d --build                                          # 1-3 minutes; glpi-configure and glpi-init exit 0, that is expected
uv sync                                                               # builds .venv from uv.lock
uv run python -m pytest tests -m "not live" -v -rA                    # unit and registration tests, no GLPI needed
uv run python -m harness golden --out-file test-output/golden.txt     # the ten golden tasks, live, 12 to 22 minutes (two clean clones took 13 and 22)
```

The last line of `test-output/golden.txt` is `executed= passed= failed= skipped=`.

**Without uv (pip):** `requirements.txt` is exported from `uv.lock` (42 pinned packages, including `pytest`). With Python 3.11 or newer: `python -m venv .venv`, activate it (`. .venv/Scripts/activate` on Windows Git Bash, `. .venv/bin/activate` elsewhere), `pip install -r requirements.txt`, then run the same commands as above with `python` in place of `uv run python`. The agents and the harness start the MCP server with the interpreter they run in, so they need no `uv`. Tested: a fresh venv and plain `pip` gave 664 passed, 14 deselected for the offline tests (`test-output/pip-requirements-offline.txt`). The live commands were not run end to end this way. Regenerate the file after a change to `uv.lock` with `uv export --locked --no-hashes --no-emit-project -o requirements.txt`.

Notes:
- The commands are written for Git Bash or any POSIX shell (they use `&&`). The proxy listens on http://localhost:8080 (UI and API). GLPI's own port is not published.
- **The golden suite needs a fresh seed.** Task 01 expects Agent A's first run on seed data, and the tasks share state in order. To go back to seed: `docker compose down -v && docker compose up -d --build`. This deletes the database volumes.
- To also run the live tests (scratch records `zz-p3-…` only, always cleaned up): `uv run python -m pytest tests -v -rA`.
- If credentials or the proxy are missing, live tests are *skipped* with a reason, never counted as passed.

## Run the pieces by hand

Run these on a fresh seed, one at a time. Each agent starts and stops its own MCP server on a free `127.0.0.1` port and reads credentials from `.env` itself (set `GLPI_ENV_FILE` to use another file).

```
uv run python -m agents.agent_a run --workbook workbook.xlsx          # report in reports/agent-a/, transcript in transcripts/agent-a/
uv run python -m agents.agent_b run --csv inventory.csv               # asks one question on stdin: yes applies, anything else declines
uv run python -m harness status                                       # runs so far; add --run <run_id> for the end of one run
```

Exit codes: `0` done, `2` declined (Agent B), `3` refused at start, `4` unknown or transient rows remain (run again), `1` internal error. Killing Agent B mid-finalise and running the same command again resumes the same run; GLPI, not the checkpoint, decides what is already done.

To start the server alone (for example for an MCP client): `GLPI_MCP_ROLE=onboarding GLPI_MCP_ENTITY="Root > Acme" GLPI_MCP_PORT=8765 uv run python -m mcp_server`, then `GET http://127.0.0.1:8765/version` and MCP over `/mcp`. Roles: `onboarding` (Root > Acme) and `inventory` (Root > Acme > India > Engineering). `/version` returns `{"commit", "dirty"}` for the checkout the server was started from, read once at startup: after a commit or an edit, restart the server before trusting it. Outside a git checkout both are `null`.

## Where the evidence is

| What | Where |
|---|---|
| Test and golden output with counts | `test-output/`. Final results: `golden.txt` (working repo, 10 of 10 at `4b0dd53`), `clean-clone-1-golden.txt` (clean clone, 9 of 10: the failure), `clean-clone-2-golden.txt` (clean clone after the fix, 10 of 10), `phase5-lifetime-fix-offline.txt` (664 offline, current), `main-full-suite.txt` (676 with live tests, before the fix), `mutation/` (Tier 3: guard disabled, 12 of 233 MCP unit tests fail; restored, 233 pass), `live-checks.txt` (T1 to T10). Hand-run checks: `checklist-1.1-1.2/`, `checklist-1.3/`, `checklist-1.4/`. Other files there are earlier work-in-progress output. |
| Agent reports and transcripts | `reports/`, `transcripts/` |
| The killed-and-resumed Agent B run (golden 06) | `b-65ae417ba477-2` is the run in `golden.txt` (Phase 4); `b-6e395e8e259b-*` is the earlier live run on the Agent B branch (two real kills, resume); `test-output/checklist-1.3/` is a third, done by hand (one kill, resume, with GLPI snapshots before and after) |
| One recorded real agent turn against the server | `transcripts/agent-turn/` |
| Interfaces and facts | `docs/contract.md`, `docs/findings.md`, `docs/phase-3-design.md` |
| Claude Code sessions | `claude-code-transcripts/` |
