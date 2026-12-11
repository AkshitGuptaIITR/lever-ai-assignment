# Pre-submission checklist

Personal checklist, not a deliverable. Part 1 is what to test yourself. Part 2 is what the assignment still needs before `claude-code-transcripts/` is built. Part 3 is the packaging order.

Run commands from the repo root in Git Bash. `[ ]` = not done yet.

---

## Part 1. Things to test yourself

### 1.1 No writes to GLPI (safe, any time). Run 2026-12-11 on `b0d6995`: all pass

Goldens 08 and 10 start a real MCP server, which logs in, so they cost a few proxy calls (18 for both together). They write nothing, and 08's refusal itself makes no call.

| ☑ | Check | How | Expect / result |
|---|---|---|---|
| ☑ | Counts match the claims | `uv run python -m pytest tests -m "not live" -v -rA > $TEMP/off.txt 2>&1`, then read the last line | `662 passed, 14 deselected` (`test-output/phase4-merged-offline.txt`). Result: `662 passed, 14 deselected in 25.56s`, exit 0 |
| ☑ | `/version` is the real commit | `GLPI_MCP_ROLE=onboarding GLPI_MCP_ENTITY="Root > Acme" GLPI_MCP_PORT=8765 uv run python -m mcp_server`, then `curl http://127.0.0.1:8765/version` | `commit` equals `git rev-parse HEAD`. Result: `b0d69958...`, equal; `dirty` true (untracked checklist) |
| ☑ | Role map is fail closed | `uv run python -m harness golden --only 10` | PASS: inventory is refused `ensure_user` with `TOOL_NOT_AVAILABLE`. Result: PASS 13.8 s. The stderr line "Tool ensure_user not listed by server" is expected here |
| ☑ | Scope refusal makes no proxy call | `uv run python -m harness golden --only 08` | PASS, `proxy_calls_delta == 0`. Result: PASS 8.55 s |
| ☑ | Hooks bite | Fed the hook scripts test inputs (with `cwd` set): staging everything, `cat .env`, a test run piped to tail, and edits to `proxy/proxy.py`, `.env`, `docker-compose.yml` are denied; `docker compose down -v` and `proxy/config.yml` ask; controls allowed | Result: 11 of 11 as expected. Not yet tried by asking a fresh Claude Code session |

### 1.2 Against the live stack, state as it is now (after the golden run). Run 2026-12-11 on `a1d8c93`

I could not sign in to the UI (it needs the `.env` admin, which I never read), so the "UI" rows were checked with fresh **scoped listings through the MCP read tools**. That is the same view the UI shows, but it is not the UI itself. The UI row was then checked by you by hand.

| ☑ | Check | How | Expect / result |
|---|---|---|---|
| ☑ | **UI is the ground truth** | Sign in at http://localhost:8080 with the UI admin from `.env`. Open `reports/agent-a/a-20261211T034843Z.md`; for 3 rows it calls `created`, find the record in the UI under the entity the report names; for 3 rows it calls `skipped_with_reason`, confirm they are **not** there | Done by listing: all **23 of 23** `created` rows are in a fresh `Root > Acme` subtree listing. Of 15 non-entity skipped rows, 12 are absent. The other 3 are explained: Hyderabad Hub is a seed location (id 5), `jonas.weber` is a seed user (that is the CONFLICT), `neha.kapoor` r10 is the same login created at r2. Entities r2 and r3 (skipped) were not listed. You then checked it in the UI with the admin login on 2026-12-11 (created rows present, skipped rows absent, 6 `RECONKEY-` tickets, computer statuses, India records hidden under Europe, no `zz-p3`) and everything matched |
| ☑ | One ticket per discrepancy group | In the UI, search tickets in `India > Engineering` for `RECONKEY-`; compare with `reports/agent-b/b-65ae417ba477-2.md` | Result: `list_discrepancy_tickets` returns **6 tickets** (ids 16 to 21), one per kind (`asset_name_mismatch`, `duplicate_serial`, `missing_required_field`, `unknown_serial`, `unmapped_state`, `unresolved_value`), no duplicate titles, 6 distinct `RECONKEY-` markers |
| ☑ | Computer states | The report's 16 update ops against the live computers | Result: all **16 update ops** (`states_id` 10 to state 1, 6 to state 2) match the live listing; the other 24 of 40 computers are untouched. **The earlier wording was wrong:** the updates change `states_id` only, nothing writes "Certified 2026-Q4". "Seed's own tickets untouched" was **not** checked (the listing only shows `RECONKEY-` tickets) |
| ☑ | Agent A rerun changes nothing | `uv run python -m agents.agent_a run --workbook workbook.xlsx`, open the new `reports/agent-a/*.md` | Result: run `a-20261211T071215Z`, exit 0, created 0, matched 37, skipped 17, **writes 0**. Same counts as the earlier second run |
| ☑ | Read a run like the live session will | `uv run python -m harness status`, then `--run <run_id>` for one run | Result: all runs listed; `--run b-65ae417ba477-2` shows phase `done`, 126 events, last non-ok envelope none; `--run a-20261211T071215Z` shows last non-ok envelope `ensure_user` refused `GLPI_RIGHT_MISSING` (Technician would silently become Self-Service) with its reason and what would resolve it |

No `zz-p3` scratch record appears in the locations, groups, suppliers, categories or users listings (0 hits in 16, 10, 8, 15 and 42 records).

The rerun left three new untracked files (`reports/agent-a/a-20261211T071215Z.{json,md}`, `transcripts/agent-a/a-20261211T071215Z.jsonl`). Commit or delete them before packaging.

### 1.3 Needs a fresh seed (this is destructive: `docker compose down -v && docker compose up -d --build`). Run 2026-12-11 on `e715fa4`, partly done

You ran the reset yourself. I checked it before using it: containers about 40 s old, proxy `api_calls` 0, fingerprint `4c388ec9`. Agent B's run id comes from the entity id and the CSV hash, so after a reset it is `b-65ae417ba477-N` again. To avoid colliding with the committed reports and the old `state/agent-b/`, the Agent B runs below used separate `--state-dir`, `--transcripts-dir` and `--reports-dir` folders in the scratchpad (`...\scratchpad\r13\`). Agent A has no `--reports-dir`, so its report went to `reports/agent-a/`.

| ☑ | Check | How | Expect / result |
|---|---|---|---|
| ☑ | Decline writes nothing | `uv run python -m agents.agent_b run --csv inventory.csv --answer no` | Result: exit 2, one question (`Apply this plan? [yes/no]`), report `declined`, **writes 0**. A read-only snapshot before and after is identical (same 40-computer digest, 0 tickets) |
| ☑ | **Kill and resume** | `--answer yes`; kill the process tree I started while it is finalising; run the same command again | Result: killed at **5 of 22 ops** (computers 1, 3, 5, 7, 9 changed in GLPI, matching the checkpoint). The same command resumed **the same run id `-2`** (`"resumed": true` in the transcript), ended `done`, exit 0, 17 writes (22 minus 5), no `-3` created. Final state: 16 computers changed, each equal to its target; **6 tickets, one per kind, 6 distinct markers**; audit `all_match` true, `written_not_matching` 0 |
| ☐ | Kill a second time at another moment | repeat with a different kill point | **Not done.** It needs a second fresh seed (another reset). Suggested kill point: in the ticket phase, after about 18 of 22 ops |
| ☑ | Agent A first run | `uv run python -m agents.agent_a run --workbook workbook.xlsx` | Result: **23 created, 14 matched, 17 skipped**, 23 writes, exit 0; Locations r4, Users r10 and Users r23 are `MISSING_REQUIRED_FIELD` |

**What the first kill did and did not test.** The op that was in flight when I killed it (`upd-10`, computer 10) had been sent with no result recorded. On resume it was sent again with `expected: {states_id: 2}` and came back `applied`, so the first call had not reached GLPI. The transcript shows 17 `update_computer` calls for 16 computers, and computer 10 is the only one called twice. This shows resuming from a pending op and a single write per computer. It does **not** show the case where GLPI committed the write but the answer was lost: that case is covered by the compare-and-set check (`expected`) and by unit tests, not by this live run.

**Stale local state.** The repo's own `state/agent-b/` still holds the checkpoints of the earlier runs (`b-65ae417ba477-{1,2,3}`, all finished on the old data). With the stack reset, a default `harness golden` or Agent B run would find them. Clear `state/` (it is gitignored) before the next default run.

Three new untracked files came from the Agent A run: `reports/agent-a/a-20261211T074535Z.{json,md}` and `transcripts/agent-a/a-20261211T074535Z.jsonl`. They are not scanned for secrets yet.

### 1.4 Rehearse the live session (the assignment changes the proxy seed and adds a record). Seed half done 2026-12-11

- ☑ **Seed change.** I changed only the `seed` line in `proxy/config.yml` (`candidate-2026` to `rehearsal-2026-b`; you approved the hook prompt), restarted only the proxy container (`docker compose restart proxy`; the database was untouched), and the fingerprint went from `4c388ec9` to `ed2359a2` with `api_calls` 0. Result: golden **09 PASS** (155.95 s, `skipped=0`, so the expiry probe did find a re-init), golden **08 PASS** (9.59 s), golden **10 PASS** (20.31 s). In those 143 API calls the fault log shows 7 injected 502s, about 35 delays, 1 session expiry and 2 expired-session `200 []` replies, so the schedule really was different and the three goldens did not depend on it. The seed is restored (`4c388ec9`, no diff in `proxy/config.yml`). Goldens 08 and 10 do not exercise faults much; 09 does.
- ☑ **Added record.** You added a location `Pune Lab` under `Root > Acme > India`. The first attempt landed in `Root entity` (outside Agent A's scope), so the rerun I made then could not see it and changed nothing, which is the correct refusal but not the test. The second attempt (id 19, `India`, confirmed by your screenshot) is the real one. Result of the rerun `a-20261211T081447Z`: exit 0, **0 created, 37 matched, 17 skipped, 0 writes**, the same counts as the first run. The workbook row `India > Engineering | Pune Lab` is `matched_existing` with GLPI id **13** (the Engineering one), not 19 and not the seed's id 2 (`Root > Acme`). No row's GLPI id differs from the first run. A fresh `Root > Acme` subtree listing shows 17 locations with no duplicate (entity, name) pair: ids 2, 13 and 19 are three different `Pune Lab` records in three different entities. So Agent A matched by scope as well as name and did not touch the new record.
  - Not tested: the Agent B variant (a second computer reusing `5CG2307X13`). Add it only if you want that case rehearsed too; golden 04 counts would change.
  - Leftover: the `Root entity` `Pune Lab` is still in GLPI. Agent A cannot see it. Delete it in the UI if you want the seed's records back to normal (I cannot, and the scoped role would not be allowed to).

### 1.5 Clean machine. Run 2026-12-11: first clone FAILED (9 of 10), fixed in `6489a37`, second clone **passes (10 of 10)**

Setup, both times: `docker compose down -v` (you approved each), `git clone` into a new folder, `.env` copied across as a file (never opened), then the README commands in order. `docker-compose.yml` fixes the project name `assignment-pack`, so a clone shares the working repo's containers and volumes unless that stack is removed first.

| Step | Clone 1 (`4a842f9`) | Clone 2 (`6489a37`, with the fix) |
|---|---|---|
| `git clone` | 1 s, 282 files | 1 s, 283 files |
| `docker compose up -d --build` | 35 s, both init containers exited 0, proxy `4c388ec9`, `api_calls` 0 | 39 s, same |
| `uv sync` | 3 s (warm uv cache, so a cold machine takes longer) | 2 s |
| `uv run python -m pytest tests -m "not live" -v -rA` | 39 s, 662 passed, 14 deselected | 32 s, **664 passed, 14 deselected** (two new tests) |
| `uv run python -m harness golden --out-file test-output/golden.txt` | 762 s, **`executed=10 passed=9 failed=1`** | 1291 s, **`executed=10 passed=10 failed=0 skipped=0`** |

README command count: 6 (under ten). Golden 06 took 243 s in clone 1 and 769 s in clone 2 (the others were within a few seconds of each other), so I changed the README's "about 15 minutes" to "12 to 22 minutes". I did not look into why 06 was slow in clone 2; it passed.

**What failed in clone 1: golden 06**, `server_log b-6e395e8e259b-2: logs\mcp\inventory-20261211T033219Z-30976.jsonl does not exist`. Cause, checked:
1. Agent B's run id is `sha256(entity_id | sha256(inventory.csv bytes))`. The committed blob is LF, and `core.autocrlf=true` gave the clone CRLF endings (37 CRs, 2219 bytes) and the working repo a different mix (35 CRs, 2217 bytes). Hashes `5c91892cf6a8` against `8fd4bdd2b18a`, so the same committed file gave different run ids in different checkouts.
2. The clone's id `b-6e395e8e259b-*` equalled the slot-3 evidence already committed, so the new run overwrote the committed reports and appended to the committed transcripts.
3. Golden 06 required the server log of every `run_start` in the transcript, including the old slot-3 ones. Those logs are under `logs/`, which is gitignored, so they are absent in a clone.

**Fix (`6489a37`).** `agents/agent_b/csvfile.py` hashes the CSV with line endings normalised (LF, CRLF, mixed and lone CR give one hash; a content change still changes it). `harness/assertions.py` reads only the latest lifetime of a run id (a lifetime starts at a `run_start` with `resumed: false`). Two new tests, each fails on the old code (one with the clone's own error). Offline: 664 passed, 14 deselected, 0 failed, 0 skipped (`test-output/phase5-lifetime-fix-offline.txt`).

**Clone 2 evidence.** New run id `b-9211290b095f-{1,2,3}`, so no collision. In that clone `git status` shows only the regenerated `test-output/golden*.txt` files modified, no reports or transcripts. Golden 06 shows one interrupted `update_computer` (`upd-10`) and one interrupted ticket (`ticket-asset_name_mismatch`) as evidence of real kills.

**Not covered.** The clone checkouts have CRLF endings (this Windows machine). A clone on a machine with LF endings was not tried; the hash fix means it would give the same run id, and the lifetime rule does not depend on line endings.

**Left on disk (yours to delete).** `D:\clean-test\assignment-pack` (clone 1, its reports and transcripts are modified, throwaway) and `D:\clean-test\run2` (clone 2). The stack now running on port 8080 belongs to clone 2 and holds the post-golden state. The working repo's own stack is down.

---

## Part 2. What ASSIGNMENT.pdf still needs (before packaging)

Section references are to the PDF: 03 the work, 04 how you run Claude Code, 05 deliverables.

### Deliverables (§05)

| Status | Item | What is left |
|---|---|---|
| done | Repo with full history | Do not squash or rebase. Branches `feat/*` are merged into `main`. |
| done | `README.md`, under ten commands | Clean-clone test passed after a fix (1.5). The evidence table now says which files are final and which Agent B run set is the golden-06 evidence. |
| done | `docs/tool-catalog.md` | Skim once for rows that disagree with `REPORT.md`. |
| done | `test-output/` with counts | The README table names the final files and says the rest are earlier work-in-progress. The hand-run checks (1.1 to 1.4) and the two clean clones are saved in `test-output/checklist-*` and `test-output/clean-clone-*`. |
| done | `transcripts/` incl. killed-and-resumed Agent B run | The README says which set is which: `b-65ae417ba477-2` is the run in `golden.txt`, `b-6e395e8e259b-*` is the slot-3 run, and `test-output/checklist-1.3/` is the hand-run kill and resume. |
| ◐ | `WORKLOG.md` | §1, §3, §4 and §6 filled (below). §10 (redactions) is filled at packaging. |
| ☑ | `REPORT.md`, two pages at most | Rendered through Edge (A4, 18 mm margins): 2 pages at 10 pt and at 11 pt, 1073 words. Claims checked against their sources: the two memory kills are real (golden 01 in slot 2, golden 06 in slot 3); the workbook has 5 Technician rows, of which 3 are refused as ungrantable and 2 are skipped for other reasons, and the REPORT now says so; the clean-clone failure and its fix, the second-seed scope (08, 09, 10 only) and the two skipped reviews were added. The REPORT is not re-rendered if you edit it again. |
| ☐ | `claude-code-transcripts/` | Part 3. |

### `WORKLOG.md` gaps (§04 evidence: agent map, ownership, communication, where the split failed)

- ☑ **§4 subagent table.** Filled: 8 runs (6 `spec-auditor`, 2 `glpi-explorer`, no `test-runner`), from the saved subagent transcripts.
- ☑ **§6 transcript folders.** Filled: all 7 Lead sessions and the three teammate sessions, with what each is.
- ☑ **§3 communication log.** Rows added from 17:32 on 12-10 to 03:41 on 12-11, written from the `SendMessage` calls in the saved sessions (summaries, with a note on the source); 12 blank lines that broke the table were removed.
- ◐ **§10 redactions** filled for the first copy: 34 files identical to their sources, scan 0 hits, no replacement, and the 377 literal `[REDACTED]` strings explained (instruction text and our masking code). Redo the copy, comparison and scan after the last session closes and update §10.
- ☑ §1 agent map: note added (final Lead session, teammates ended, the four older sessions are in the Lead folder and are packaged too). Which older file is which name was not recorded; §6 says what each file's first prompt shows.

### Claims check (§06: "anything claimed and found false costs more than anything left undone")

- ◐ **Not run:** the `spec-to-code-compliance` skill on `REPORT.md` and `README.md`. Done by hand instead: every file path they name was checked (all exist except `claude-code-transcripts/`, which is built at packaging), and the numbers and claims listed in the REPORT row above were checked against their sources. A skill run would check the rest.
- ☑ `REPORT.md` lists the two reviews not done (a row in the "left out" table).
- ◐ No number anywhere without a file in `test-output/`: the numbers in `REPORT.md` and `README.md` now point to files there; `WORKLOG.md` numbers were not all re-checked.

### Tier 3 (stretch, any one)

☑ **Mutation test done** (2026-12-11): `is_within` in `mcp_server/backend/entities.py` forced to `return True`. `tests/mcp/unit`: baseline 233 passed; mutated 12 failed, 221 passed; restored (`git checkout`, empty diff) 233 passed. Outputs: `test-output/mutation/{1-baseline-green,2-mutated-red,3-restored-green}.txt`. The UI-only tool and the runbook were not started.

### Optional

- ☑ `requirements.txt` for pip users: exported with `uv export --locked --no-hashes --no-emit-project -o requirements.txt` (42 pinned packages, includes `pytest`). Tested in a fresh venv with plain `pip` (no uv): 664 passed, 14 deselected, same as under uv (`test-output/pip-requirements-offline.txt`). The README has a short pip note. The live commands were not run end to end through pip; the agents start the server with `sys.executable`, so they should not need uv.
- ◐ A second golden run under another proxy seed: goldens 08, 09 and 10 were run under another seed (1.4, `test-output/checklist-1.4/`) and the REPORT says so; the full suite was not. Not yet recorded in `WORKLOG.md`.

---

## Part 3. Packaging order

1. Finish the `WORKLOG.md` and `REPORT.md` items above and commit them. Nothing should be left uncommitted, because the transcripts are checked against the git history.
2. Do the manual tests you want (Part 1) **before** packaging, so those sessions are included.
3. Close every Claude Code session you still have open, so their `.jsonl` files stop changing. The Lead session that does the packaging is the last one; its own file will keep growing, so copy it last and say so in `WORKLOG.md`.
4. Build `claude-code-transcripts/`: copy **unchanged** the four folders under `~/.claude/projects/` (`d--Software-Development-assignment-pack`, `D--wt-mcp`, `D--wt-agent-a`, `D--wt-agent-b`), including their `<session-id>/subagents/` folders and the headless `claude -p` session (`decd2a26…`). Add any other directory you used Claude Code from, even a throwaway one.
5. Secret scan the copy with the six known values (counts only, never print them). Replace any hit with `[REDACTED]` and add one row per replacement to `WORKLOG.md` §10. Edit nothing else.
6. Only now remove the worktrees (`git worktree remove`, asks first), after §6 of `WORKLOG.md` lists their transcript folders.
7. Zip it. **Do not zip the folder as it is.** The working folder holds `.env` (real tokens), `.venv/`, `logs/` and `state/`. Zip the repo with `.git` but without those, or use `git bundle create ../submission.bundle --all` plus the untracked-but-wanted folders. Check the zip for a `.env` file before sending it.
8. Send to careers@uselever.ai. Then book the live session: 20 min walkthrough, 40 min debugging with changed seed and a new record, 15 min reading a failed transcript, 15 min questions.
