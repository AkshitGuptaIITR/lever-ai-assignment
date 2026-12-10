# Claude Code Setup & Execution Playbook (GLPI MCP Assignment)

This playbook translates the requirements in `ASSIGNMENT.pdf` into a concrete **Claude Code** setup designed to maximize the **40% "Running Claude Code at scale"** rubric while keeping token usage lean and transcript tracking 100% intact.

> **Decision:** `claude-mem` is intentionally skipped. Project-native memory (`CLAUDE.md`, `WORKLOG.md`, and `docs/`) avoids background observer token burn, prevents auto-generated `CLAUDE.md` noise in git diffs, and keeps all agent handoffs explicit inside your `.jsonl` transcripts.

---

## 1. Global Setup (Do This First)

Before opening your first project session, configure your user-level Claude Code settings at `~/.claude/settings.json` (on Windows: `C:\Users\<YourUser>\.claude\settings.json`):

```json
{
  "cleanupPeriodDays": 365,
  "env": {
    "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1"
  }
}
```

### Why this is critical
1. **`cleanupPeriodDays: 365`**: Claude Code's default 30-day sweep deletes old `.jsonl` transcripts and subagent logs. Extending it protects your submission evidence.
2. **`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS: "1"`**: Enables Lead + Teammates with direct inter-agent messaging (required by Section 04.04).
3. **Short paths for worktrees**: Claude Code saves transcripts under:
   `~/.claude/projects/<encoded-project-path>/<session-id>.jsonl`
   (with subagents in `<session-id>/subagents/`).
   Every git worktree directory gets its **own** folder under `~/.claude/projects/`. Keep worktree paths short and consistent (e.g., `D:\wt\mcp`, `D:\wt\agent-a`, `D:\wt\agent-b`) and **never delete their folders in `~/.claude/projects/`** even after `git worktree remove`.

---

## 2. Repository Context Engineering (`.claude/` + `CLAUDE.md`)

Evaluators specifically inspect your committed `CLAUDE.md` and `.claude/` directory (skills, custom subagents, hooks).

### 2.1 Slim Root `CLAUDE.md` (< 150 lines)
Because `CLAUDE.md` loads on **every single turn** of every agent/teammate, keep it strictly to **hard rules and pointers**—never paste long guides or API dumps into it.

Include only:
- **Stack & Safety Rules:**
  - Proxy endpoint is `http://localhost:8080`. **Never** modify, bypass, or disable `proxy/`, `docker-compose.yml`, `seed/`, or `init/`.
  - **Never** read, print, log, pass in `argv`, or commit `.env` or any secret values.
- **Tier 1 Engineering Invariants:**
  - Task-shaped MCP tools (not 1:1 REST wrappers); every write has a matching read tool.
  - Every write is followed by a **scoped listing readback** matching UI visibility (read-by-ID is insufficient).
  - Session initializes with entity scope; tools default to it and refuse anything outside its subtree.
  - Empty read is never `"none"` until expired session, wrong scope, and product error are ruled out.
  - Lost write response (`504`/timeout) is `unknown`, not failed; next attempt checks before creating.
  - Fail-closed RBAC map (tool absent from role's map is not listed); structured refusals only, never raw exceptions.
  - Non-obvious choices get a `# Decision: ...` comment right beside the code.
- **Claude Code & Git Discipline:**
  - One agent per area in its own git worktree; stage changes **by explicit path** (`git add <file>`), never `git add -A` or `git add .`.
  - Handoffs must include the exact verification command and pass criterion.
  - Never verify tests through `| tail` or `| head`; always capture executed/passed/failed/skipped counts.
  - Pause and ask the user before destructive operations (`docker compose down -v`, `rm -rf`, `git reset --hard`, deleting branches/worktrees).
- **Skill Pointers:** One-line list telling agents which `.claude/skills/<name>/SKILL.md` to read for each task.

---

### 2.2 Skills to Put in `.claude/skills/`
Skills load on demand (only their YAML `name` and `description` sit in context until invoked), saving substantial tokens across sessions.

#### A. General Engineering Skills (Adapted from Your Local Library)
Port these from `C:\Users\Asus\.gemini\config\skills\` into `.claude/skills/<name>/SKILL.md` (removing any non-Claude-Code plugin command syntax):

| Skill | Purpose in This Project | Token / Quality Benefit |
|---|---|---|
| `karpathy-guidelines` | Think before coding, minimum code, surgical diffs, verifiable success criteria | Prevents speculative over-engineering and wasted generation tokens |
| `ponytail` | Smallest complete change, reuse existing helpers, no bloat | Keeps codebase small so future turns read fewer lines |
| `ponytail-review` | Senior-dev diff review: callers, edge cases, trust boundaries, data loss | Catches silent bugs before Lead merges a worktree |
| `sharp-edges` | "Pit of success" API design review | Hardens MCP tool schemas, explicit scope defaults, and RBAC against misuse |
| `spec-to-code-compliance` | Line-by-line check of code vs. `ASSIGNMENT.pdf` requirements | Prevents false claims in `REPORT.md` |

#### B. Assignment-Specific Skills (Create These in `.claude/skills/`)

1. **`.claude/skills/glpi-mcp-invariants/SKILL.md`**
   - Checklist every MCP tool and PR must pass:
     - Scoped listing readback implemented & verified against UI visibility.
     - Subtree boundary check (positive + negative out-of-scope refusal test).
     - Fault semantics handled: delayed response, `502` retry/refusal, `504` post-commit (`unknown` -> check before create), `200` empty body on expired session (re-auth + retry).
     - Fail-closed role registration test (`onboarding.bot` vs `inventory.bot`).
     - Structured refusal payload (no raw tracebacks, no secrets).

2. **`.claude/skills/gate-verification/SKILL.md`**
   - Rules for Lead & teammates before declaring any task done:
     - Run the exact test command **without** `| tail` or `| head`.
     - Save full raw output to `test-output/<area>.txt`.
     - Report exact printed counts: `executed`, `passed`, `failed`, `skipped`.
     - Format handoff messages as: `Task -> Files touched -> Exact Command -> Expected Pass Criterion`.

3. **`.claude/skills/transcript-and-worklog/SKILL.md`**
   - Checklist for maintaining `WORKLOG.md` and packaging `claude-code-transcripts/`:
     - Log every worktree/agent created, its branch, area owned, and exact inter-agent messages.
     - Log where any split failed or needed rework (honesty is graded).
     - List every secret redaction (`[REDACTED]`) made when copying raw `.jsonl` files.

---

### 2.3 Custom Subagents in `.claude/agents/` (Context & Token Shield)
Offload read-heavy, noisy, or repetitive checks to subagents so the **Lead session's context stays clean and cache-friendly**:

1. **`.claude/agents/glpi-explorer.md`** (Read-only tools, `model: haiku` or `sonnet`)
   - **Role:** Inspect GLPI PHP source inside the container/repo, query `seed/` SQL schema, inspect `workbook.xlsx` / `inventory.csv` edge cases, and compare `/api.php` vs `/apirest.php` capabilities.
   - **Rule:** Return only a structured summary, exact endpoint/table names, and file/line citations—never dump whole files into the Lead's context.

2. **`.claude/agents/test-runner.md`** (`model: haiku` or `sonnet`)
   - **Role:** Run unit, live single-process proxy-on integration, and golden-task suites; write full logs to `test-output/`.
   - **Rule:** Never pipe test output through `| tail`; return exact `executed / passed / failed / skipped` counts and only the tracebacks of failing tests.

3. **`.claude/agents/spec-auditor.md`** (Read-only tools, `model: sonnet`)
   - **Role:** Audit a worktree diff against `ASSIGNMENT.pdf`, checking for missing `# Decision:` comments, secret leaks, unverified claims, and `glpi-mcp-invariants`.

---

### 2.4 Hooks in `.claude/settings.json` (Deterministic Guardrails)
Enforce `CLAUDE.md` hard rules automatically in code instead of burning tokens repeating them in prompts. Use Python one-liners or scripts so hooks work reliably on Windows without `jq`:

- **`PreToolUse` (`Edit|Write`)**:
  - Exit code `2` (block) if `file_path` touches `proxy/`, `docker-compose.yml`, `seed/`, `init/`, or `.env`.
- **`PreToolUse` (`Bash`)**:
  - Exit code `2` (block) if command pipes tests through `| tail` or `| head`.
  - Exit code `2` (block) or require explicit user confirmation for destructive commands (`docker compose down -v`, `rm -rf`, `git push --force`, `git reset --hard`).
- **`PostToolUse` (`Edit|Write`)**:
  - Run a fast secret-pattern / syntax check on the edited file (e.g., `python -m py_compile <file>` or `ruff check <file>` / `tsc --noEmit`).

---

## 3. Token Optimization Rules (How to Run Sessions Cheaply & Cleanly)

Agent Teams spin up independent context windows per teammate, so follow these habits strictly:

1. **Plan before spawning teammates:** Use Plan Mode (`Shift+Tab`) in the Lead session to lock down shared interfaces (MCP tool names/schemas, refusal format, Agent B checkpoint file schema) *before* creating worktrees. Parallel teammates working off ambiguous interfaces burn 3x–4x tokens on rework.
2. **Disable unused MCP servers while coding:** Check `/context` regularly. Any attached MCP server injects its tool schemas into every turn. Only attach your GLPI MCP server when running live agent tests—use lightweight CLI tools (`rg`, `python`, `pytest`, `docker compose`) during development.
3. **Keep `CLAUDE.md` under 150 lines:** Put procedures in `.claude/skills/` so they load only when relevant.
4. **Tier your models:**
   - **Lead session & complex debugging (faults, GLPI quirks):** `opus` or `sonnet`.
   - **Bounded exploration & test execution subagents:** `haiku` or `sonnet`.
5. **Delegate noisy logs to subagents:** Never paste 500-line `docker compose logs`, raw SQL dumps, or huge HTTP traces into the Lead session. Have `glpi-explorer` or `test-runner` inspect them and return a 10-line summary.
6. **Reset/compact intentionally:**
   - Run `/usage` and `/context` to monitor burn.
   - Run `/rename <task>` then `/clear` when switching to an unrelated phase.
   - When a long session starts bloating, run `/compact Preserve current architecture decisions, exact test commands, and failing test names` *before* auto-compaction triggers.
7. **Work in steady bursts:** Anthropic's prompt caching discounts repeated prefixes heavily; long idle pauses past the cache TTL cause cache misses and re-bill the full prefix.

---

## 4. Step-by-Step Execution Plan

### Phase 0: Environment Bring-Up (Before Coding)
1. Copy `.env.example` to `.env` and fill in the provided credentials.
2. Start the stack:
   ```powershell
   docker compose up -d --build
   ```
3. Verify `http://localhost:8080` (UI login works, `Root entity > Acme > India` and 40 computers in `India > Engineering` are visible) and `http://localhost:8080/_proxy/health`.
4. Confirm `~/.claude/settings.json` has `cleanupPeriodDays: 365` and `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS: "1"`.

### Phase 1: Bootstrap Context Engineering (Lead Session #1)
1. Launch `claude` in `D:\Software Development\assignment-pack`.
2. Create and commit `CLAUDE.md`, `.claude/settings.json` (hooks), `.claude/skills/*`, `.claude/agents/*`, and an initial `WORKLOG.md` (recording your planned agent map).
3. Stage by path and commit on `main`.

### Phase 2: Discovery & Interface Lock (Lead + `glpi-explorer` Subagent)
1. Dispatch `glpi-explorer` subagent(s) in parallel to inspect:
   - `/api.php` (OAuth2) vs `/apirest.php` (App-Token + Session-Token) endpoints, entity scoping behavior, and profile/visibility quirks.
   - Exact schema and messy/ambiguous rows in `workbook.xlsx` and `inventory.csv`.
   - Exact fault behaviors in `proxy/proxy.py` and `proxy/config.yml` (read-only!).
2. In the Lead session (Plan Mode), lock down:
   - Choice of API (`/api.php` vs `/apirest.php`) per tool + `# Decision:` rationale (you will need **3 concrete things GLPI's APIs get wrong** for `REPORT.md`).
   - Shared contract: MCP tool list, input/output/refusal schemas, RBAC role map (`onboarding.bot`, `inventory.bot`), `/version` endpoint, and Agent B's crash-safe state/checkpoint design.
3. Save interface notes in `docs/` so every teammate can read them cleanly without burning chat tokens.

### Phase 3: Parallel Build via Worktrees & Agent Teams
Create dedicated git worktrees for independent areas (each with its own Claude Code teammate/session and clean path ownership):

| Agent / Role | Worktree & Branch | Owns | Gate / Handoff Check |
|---|---|---|---|
| **Lead** | `main` (repo root) | Integration, merges, full-suite verification, `WORKLOG.md` | Reruns every check after merge |
| **MCP Server Teammate** | `D:\wt\mcp` (`feat/mcp-server`) | MCP server, fault/scope/readback/RBAC layers, `/version`, `docs/tool-catalog.md`, unit + live CRUD tests | Unit tests + single-process live proxy-on CRUD + per-role registration tests pass with counts |
| **Agent A Teammate** | `D:\wt\agent-a` (`feat/agent-a`) | Agent A (`workbook.xlsx` ingestion, strict required-field checks, ambiguity refusals, idempotency, reconciliation report) | Second run changes nothing; unit + live tests pass with counts |
| **Agent B + Harness Teammate** | `D:\wt\agent-b` (`feat/agent-b`) | Agent B (`inventory.csv`, 1-question human check, serial disambiguation, crash-resume checkpointing), CLI harness, status view, >=8 golden tasks | Mid-finalise kill & restart produces 0 duplicate tickets/updates; >=8 golden tasks run proxy-on with measured pass rate |

**Orchestration Rules During Phase 3:**
- Let teammates coordinate via Agent Teams messaging when shared contracts/bugs surface (e.g., MCP Server teammate notifying Agent A/B when a tool schema or refusal code changes). Copy/summarize key inter-agent messages into `WORKLOG.md`.
- Every handoff must include: **exact command** + **pass criterion** (never "tests pass").
- Before removing any merged worktree (`git worktree remove ...`), verify its `.jsonl` directory exists in `~/.claude/projects/` and note the path in `WORKLOG.md`.

### Phase 4: Lead Gate Integration & Verification
1. Merge each feature branch into `main` one at a time.
2. In the Lead session (or via `test-runner` subagent), **re-run every check from scratch** on `main` with the proxy enabled:
   - Unit tests per tool
   - Live single-process create / scoped readback / delete per write tool (proxy on)
   - Registration test per role
   - At least one recorded real agent turn
   - Agent A double-run idempotency check
   - Agent B killed-mid-finalise & resumed run (save transcript to `transcripts/`)
   - All >= 8 golden tasks (proxy on), recording exact pass rate and naming any failures
3. Save all raw test outputs (with `executed`, `passed`, `failed`, `skipped` counts) to `test-output/`.
4. Run `spec-auditor` / `spec-to-code-compliance` skill against `ASSIGNMENT.pdf` to verify **zero false claims**.

### Phase 5: Documentation & Transcript Packaging
1. Write/finalize:
   - `README.md` (clean machine to running in **under 10 commands**)
   - `docs/tool-catalog.md`
   - `WORKLOG.md` (agent map, ownership, agent-to-agent messages, where splits failed, list of `[REDACTED]` edits)
   - `REPORT.md` (**2 pages max**: built vs. left out + why, 3 GLPI API flaws + compensations, how you ran Claude Code, golden-task pass rate + named failures, what you would revisit)
2. Collect **every** Claude Code `.jsonl` folder from `~/.claude/projects/` (Lead, all worktrees including removed ones, subagent subfolders, `claude -p` runs, false starts) into `claude-code-transcripts/`.
3. Run a secret scan across the entire repo and `claude-code-transcripts/`. Only replace actual secret values with `[REDACTED]` in `.jsonl` files and log every replacement in `WORKLOG.md`.
4. Verify `git status` and `git log` align cleanly with `claude-code-transcripts/` and `WORKLOG.md`, then zip and submit to `careers@uselever.ai`.
