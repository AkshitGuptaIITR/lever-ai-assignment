# REPORT

Every number below points to a file in `test-output/`, `reports/` or `WORKLOG.md`.

## What I built

- **Tier 1, MCP server** (`mcp_server/`): 18 tools, two roles, fail-closed role map, `/version`. Every write is read back through an entity-scoped listing. A lost write answer is `unknown`, and the next attempt looks before it creates. Tool catalog: `docs/tool-catalog.md`. One real agent turn: `transcripts/agent-turn/`. Tests: `test-output/phase5-lifetime-fix-offline.txt` (664 passed, 14 live deselected, 0 failed, 0 skipped, current `main`). The last run that included the live tests was before the fix below: `test-output/main-full-suite.txt`, 676 passed, 0 failed, 0 skipped.
- **Tier 2, Agent A, Agent B, harness.** Both agents are deterministic Python programs on the same `ToolClient`; the harness runs 10 golden tasks with machine-checked criteria.
- **API choice.** Legacy `/apirest.php` only, behind a backend interface. Why: the seed has no OAuth client and the supplied tokens are legacy-only; creating one would change GLPI state.

## What I left out, and why

| Left out | Why |
|---|---|
| `/api.php` (OAuth) backend | See above; the interface allows adding it. |
| LLM-driven agents | The rules leave no judgement calls, and determinism is what "second run changes nothing" needs. The only LLM use is the recorded turn. |
| Tier 3 (UI-only tool, runbook, mutation test) | Only the mutation test was done: with `is_within` forced to `True`, 12 of 233 MCP unit tests fail; restored, 233 pass (`test-output/mutation/`). No UI-only tool, no runbook. |
| Agent B location updates (T1) | inventory.bot cannot prove a location is in scope, so the plan has 16 field updates, not 18. |
| 5 Technician users in Agent A's workbook (T6) | onboarding.bot cannot grant that profile. Three (r3, r20, r22) are refused before any write; the other two are skipped for other reasons (r9 conflicts with an existing user, r13 names an entity that does not exist). |
| Full golden run on another proxy seed | Only goldens 08, 09 and 10 ran under another seed, and passed (`test-output/checklist-1.4/`). The full suite ran on the default seed only. |
| Two reviews | `ponytail-review` was never run on the MCP diff, and the M2 fix pass was not re-audited. |

## Three things GLPI's APIs get wrong, and how each tool compensates

1. **A write can succeed and silently do something else (T6).** `POST /User` with the Technician profile answers success and gives the user Self-Service. `ensure_user` keeps an explicit list of profiles it cannot grant and refuses *before* writing; the readback stays as a safety net (`CONFLICT`, `written: true`). Integer rights do not predict it; only a readback shows it.
2. **A partial result is a "success".** A list returns `206` with 15 rows by default (T4), and lists also include records inherited from parent entities. Every list pages by `Content-Range` to the end and returns `entity_path` per row; empty reads are verified against expiry before they count as "none".
3. **A write stores values it cannot vouch for (T1).** `PUT locations_id` is stored as sent for an in-scope id, an out-of-scope id and a nonexistent id alike, and the role cannot read locations to check. Agent B refuses location targets (fail closed), and names the limit.

(The `200 []` on an expired session comes from the proxy, not from GLPI.)

## How I ran Claude Code

- **Agent map.** A Lead on `main` and three teammates, one per area, each in its own worktree and session (`D:\wt\mcp`, `D:\wt\agent-a`, `D:\wt\agent-b`); changes staged by path; files owned by exactly one session. Messages between sessions (`KICKOFF`, `ACK`, `CR`, `HANDOFF`, `BUG`, `GLPI`) are in `WORKLOG.md` §3.
- **Gates.** The Lead reran each handoff from a clean `git clone`, never from the teammate's worktree. Reruns changed what we believed: T6 overturned a Phase 2 assumption and the expected counts (26/14/14 became 23/14/17); an MCP teammate's "re-init verified in every run" was retracted; `git archive` exports broke the `/version` test, so clones are used.
- **Subagents.** From the saved subagent transcripts: `spec-auditor` 6 runs (Lead 4, Agent A 1, Agent B 1) and `glpi-explorer` 2 runs (Lead); `test-runner` was never called. Hooks block edits to the pack, `git add -A`, `| tail` and reading `.env`.
- **Live GLPI** was a shared resource: slots, and four resets, each run or approved by the user (`WORKLOG.md` §9).
- **Where it went badly.** Audits never reached "merge": each returned fixes, each fix invalidated earlier live evidence, and the contract moved during review. Sessions dropped and were resumed twice, the MCP teammate hit a usage limit, and Claude Code killed a live run for low memory (it wrote nothing; evidence in `WORKLOG.md` §5). The audit exit rule is in §5; the entry in §8.

## Golden tasks: pass rate

**Working repo: 10 of 10** in one run on merged `main` @ `4b0dd53` after a reset (`test-output/golden.txt`: `executed=10 passed=10 failed=0 skipped=0`). **Clean clone: 9 of 10, then 10 of 10.** The README run on a fresh clone at `4a842f9` failed golden 06 (`test-output/clean-clone-1-golden.txt`: `executed=10 passed=9 failed=1`). Cause: Agent B's run id hashed the raw CSV bytes, so the clone's line endings gave it the run id of committed evidence, and the golden then required that old run's gitignored server logs. Fixed in `6489a37` (the hash ignores line endings; the assertions read only the latest lifetime of a run id; two tests that fail on the old code). A second fresh clone passed (`test-output/clean-clone-2-golden.txt`: `executed=10 passed=10 failed=0 skipped=0`). Limits: each result is one run; both clones had CRLF checkouts; the agents' unit tests use their own fakes, so idempotence is proven only by the live second run (Agent A `writes 0`, Agent B run `-3` `writes 0`); the real kill window of golden 06 is not observed, only that the tool call was sent without an answer; the full suite under an unseen proxy seed is untested.

## What I would revisit

- Run T1-T10 *before* writing expected counts; T6 forced three documents to be rewritten.
- Set the audit exit rule on day one, and freeze the contract before the agents start.
- Put `harness/` and `golden/` on `main` early; Agent A found they were missing when it needed them.
- Run the README on a clean clone before calling the suite green; ours failed there and passed in every checkout it was built in.
- Run fewer sessions at once (16 GB); two live runs were lost to memory (golden 01 in slot 2, golden 06 in slot 3).
- Add the full second-seed run; the mutation test covers one guard only.
