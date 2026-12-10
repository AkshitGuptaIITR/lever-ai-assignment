# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

A take-home assignment (spec: `ASSIGNMENT.pdf`; plan: `docs/claude-code-playbook.md`). The pack runs GLPI 11.0.12 + MariaDB behind a deterministic **fault proxy**. On top of it we build: (Tier 1) an MCP server over GLPI, (Tier 2) Agent A (`workbook.xlsx` → org setup + reconciliation report) and Agent B (`inventory.csv` → reconcile computers in one entity, one human check, crash-safe finalise), plus a CLI harness with ≥8 golden tasks. How Claude Code is run (worktrees, gates, handoffs, transcripts) is 40% of the grade, and any false claim costs more than unfinished work.

## Hard rules (several are enforced by hooks in `.claude/hooks/`)

- **Never modify the pack**: `proxy/`, `seed/`, `init/`, `docker-compose.yml`, `ASSIGNMENT.pdf` (edits are blocked by hook). `proxy/config.yml`: only `seed` may change, and only with user approval; never the rates. Do not change the GLPI image tag or patch GLPI.
- **All traffic goes through the proxy** at `http://localhost:8080`. GLPI's own port is not published; never work around that.
- **Secrets**: never read, print, log, put in argv, or commit `.env` or its values (reading it through Bash is blocked; a post-edit hook fails if a `.env` value shows up in an edited file). Load credentials from the environment inside the process.
- **Git**: stage by explicit path (`git add -A` / `git add .` is blocked). One agent per area, each in its own worktree (short paths such as `D:\wt\mcp`, `D:\wt\agent-a`, `D:\wt\agent-b`).
- **Verification**: never verify a test suite through `| tail` or `| head` (blocked). Report executed/passed/failed/skipped counts from the full output and save it under `test-output/`. Handoffs follow `Task -> Files touched -> Exact command -> Pass criterion`.
- **Pause before destructive ops** (the hook asks for confirmation): `docker compose down -v`, `rm -rf`, `Remove-Item -Recurse`, `git reset --hard`, force push, `git branch -D`, `git worktree remove`. Record the worktree's `~/.claude/projects/` transcript folder in `WORKLOG.md` before removing the worktree.
- Put a `# Decision: ...` comment right beside every non-obvious choice.

## Tier 1 invariants (details: `.claude/skills/glpi-mcp-invariants/SKILL.md`)

- Tools are shaped by tasks, not 1:1 REST wrappers. Every write tool has a matching read tool, and at least one tool is tree-scoped.
- Every write is followed by a **scoped listing readback** (the entity listing as the UI shows it). A read by ID proves nothing about visibility.
- The session is initialised with its entity scope. Tools default to that scope and refuse anything outside its subtree. The tenant never comes from the prompt.
- Don't report an empty read as "none" until an expired session, a wrong scope and a product error are all ruled out.
- A lost write response (504/timeout) means the outcome is **unknown**, not failed. The next attempt checks before it creates.
- Fail-closed access map with ≥2 roles (`onboarding.bot`, `inventory.bot`): a tool missing from a role's map is not listed. Return structured refusals, never raw exceptions. Expose a `/version` endpoint that returns the git commit.

## Fault proxy behaviour that code must handle (full spec: `proxy/README.md`)

Only API calls (`/apirest.php*`, `/api.php*`) are counted and faulted. Faults are deterministic per call number from the seed. Grading uses an unseen seed with the log off, so never depend on a particular fault schedule.
- `502 {"error":"injected_502"}`: the request was never forwarded, so a retry is safe.
- `504 {"error":"injected_timeout"}` on POST/PUT/PATCH/DELETE: **GLPI committed the write**, but the response was dropped.
- Delays of 1.5–6 s (35% of list reads, 10% of other calls). Upstream timeout is 120 s.
- Session expiry: the oldest live session is expired every N API calls. After that, a **GET returns `200 []`** and other methods return `401 ERROR_SESSION_TOKEN_INVALID`. `initSession`/`killSession` are never faulted but still count.
- Health: `GET /_proxy/health` → `{"ok", "seed_fingerprint", "api_calls"}`. During development faults are logged to `proxy/logs/faults.log`.

## Environment & commands

```
cp .env.example .env                                   # user fills in values; never touch it yourself
docker compose up -d --build                           # 1–3 min first start; glpi-configure and glpi-init exit 0 (expected)
docker compose ps -a
docker compose down -v && docker compose up -d --build # reset to seed (destructive, ask first)
```

- UI: http://localhost:8080. Legacy REST: `/apirest.php` (App-Token + user token → Session-Token). High-level API (OAuth2): `/api.php`.
- Seed sanity check: the entities `Root entity > Acme > India` and `Root entity > Acme > Europe` exist, and 40 computers are in `India > Engineering`.
- Proxy unit tests (stdlib only; PyYAML is optional for tests): `cd proxy && python -m unittest -v test_proxy`. Single test: `python -m unittest -v test_proxy.FaultInjectionTests.<test_name>`.
- Local Python is 3.11; the proxy image uses 3.12.

## Inputs

- `workbook.xlsx` (Agent A): one sheet per record type, about 60 rows. Columns marked `*` are required. A blank cell means unset, never 0, "none" or "same as above". Entity paths run from the root (`Root > Acme > India`). Report a missing required field before anything else about that row. Never fill a missing value from a nearby row, a default or a guess. Refuse on ambiguity and name what would resolve it. Match by scope as well as name. A second run must change nothing.
- `inventory.csv` (Agent B): the first line names the entity (`Root > Acme > India > Engineering`). Columns `Serial*,Asset name,Location,User,State*,Notes`. The State vocabulary is Certified, In use, In repair, Missing, and blank means not recorded. A serial may match several records: prove which one, or skip it. Ask the human exactly one question. Killing and restarting mid-finalise must produce no duplicate tickets or double updates.

## Project tooling under `.claude/`

- Subagents: `glpi-explorer` (read-only digging into GLPI source, the seed schema and the input files; returns summaries), `test-runner` (runs suites, writes `test-output/`, reports counts), `spec-auditor` (read-only audit against `ASSIGNMENT.pdf`).
- Skills: `gate-verification` (before calling anything done or merging), `glpi-mcp-invariants` (any GLPI client or MCP tool work), `transcript-and-worklog` (worktrees, `WORKLOG.md`, packaging `claude-code-transcripts/`), `spec-to-code-compliance` (checking claims in `REPORT.md`), `ponytail` / `karpathy-guidelines` (minimal changes), `ponytail-review` / `sharp-edges` (reviews).

## Deliverables to keep in mind

`README.md` (clean machine to running in under 10 commands), `docs/tool-catalog.md`, `WORKLOG.md` (agent map, ownership, inter-agent messages, where the split failed, `[REDACTED]` list), `transcripts/` (agent runs, including the killed-and-resumed Agent B run), `test-output/` with counts, `REPORT.md` (2 pages max), `claude-code-transcripts/` (raw `.jsonl` for every session; edit nothing except replacing secret values with `[REDACTED]`).
