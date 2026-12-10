# Review of `docs/contract.md` (v1), by priority (P0 to P3)

This review checks `docs/contract.md` against four sources:
- `ASSIGNMENT.pdf`;
- `docs/findings.md`, including decisions D1-D7;
- the seed's `glpi_profilerights`;
- `proxy/proxy.py`.

It was written on 2026-12-10. No live API calls were made, so each item that still needs one says so.

**Priorities:**

| Priority | Meaning | Fix by |
|---|---|---|
| **P0** | The contract misses a Tier 1 requirement, states something false, or rests a core agent job on an unchecked assumption. | v2, before anyone builds the affected section |
| **P1** | Teammates would build incompatible things, a report row or golden task would come out wrong, or a fault could cause a wrong write. | v2, before that area's gate |
| **P2** | Robustness and clarity: edge cases under faults, rules that are implied but not written. | During Phase 3 |
| **P3** | Editorial: cross-references, consistency, naming. | Any time |

**Verdict:** the contract is a sound base.
- **What is right:** it turns every user decision (API, Blanks, Entities, D1-D7) into an interface accurately, and its core mechanisms are correct. Role and scope come from the environment; there is one result envelope with an explicit `unknown`; the role map is fail-closed; creates check before they create; updates are compare-and-set; tickets carry a marker that is looked up in GLPI; the checkpoint is atomic; the audit is built from a fresh readback.
- **What is not:** against the assignment there are **3 P0 gaps**:
  1. the readback for `update_computer` proves nothing;
  2. the Tier 1 test matrix is missing, and the one sentence about it is false;
  3. Agent B's state resolution rests on an unchecked assumption.
- **Other items:** 8 P1, 12 P2 and 10 P3.

## Alignment with `ASSIGNMENT.pdf`

| Requirement (assignment section) | Contract | Status |
|---|---|---|
| Tools shaped by tasks; the record types Tier 2 needs; one tree-scoped; every write has a read (Tier 1 · 01) | §1, §5 | Met |
| Every write is followed by a listing readback scoped to the entity (Tier 1 · 02) | §4.3 | **Partly.** Creates are covered. Updates are not (P0-1). Users are undefined (P1-5). |
| The session is initialised with its entity; tools default to it and refuse outside its subtree; the tenant never comes from the prompt (Tier 1 · 03) | §2 | Met, but the active entity is shared state (P1-3) |
| An empty read is not "none" until expiry, scope and product error are ruled out (Tier 1 · 04) | §3, §4.1 | Met for collection GETs. Reads by id and searches are missing (P1-4). |
| A lost write response is unknown, and the next attempt checks before it creates (Tier 1 · 04) | §4.1, §4.2 | Met |
| Structured refusals; a fail-closed map with at least 2 roles; secrets never in logs, argv, results or the repo; `/version` (Tier 1 · 05) | §2, §3, §5 | Met (bind address: P2-8) |
| Tests: unit per tool; live create, scoped readback and delete per write tool, in one process with the proxy on; a registration test per role; one recorded real agent turn; output with counts; the tool catalog (Tier 1 · 06) | One sentence in §5; §9 | **Missing** (P0-2) |
| Agent A: report every row; match by scope; report an absent field first; never fill; refuse on ambiguity; a second run changes nothing | §5.1, §6, §7 | Met, except Entities r4 (P1-1) and conflicting duplicates (P2-3) |
| Agent B: compute the differences; one human check; update the fields; one ticket per group; set the state of every certified computer | §5.2-5.4, §8 | Met in design, but at risk from T1 and an unchecked read (P0-3, P1-2) |
| Agent B: a serial matching several records is proved or skipped | D4, §6 | Met (skipped) |
| Agent B: kill mid-finalise and restart, with no duplicate tickets, no double updates and an audit matching GLPI | §8.3 | Met for a single run. The run lifecycle is open (P1-6, P1-7). |
| Harness: a CLI per agent, persisted transcripts, a status view, at least 8 golden tasks with the proxy on, the pass rate, failures named | §9 | **Mostly missing** (P1-8) |
| Claude Code: agent map, a Lead that holds the gates, handoffs that carry the check, messages shown | Header, §9 | Partly. Ownership and the change process are defined; gate commands per area are not (P2-11). |

---

## P0: fix in v2 before building the affected section

### P0-1. The readback for `update_computer` proves nothing

- **Where:** §4.3 step 3; §5.2.
- **Problem:** the readback only requires the id to be listed with `entities_id` equal to the entity. For an update to an existing computer both are true before and after the write, whatever GLPI stored. The assignment requires a readback after *every* write (Tier 1 · 02), and for an update that means showing the new values.
- **Fix:**
  - In §4.3, require that the listed row's written fields equal the values sent.
  - For `update_computer`, compare `states_id`, `locations_id` and `users_id` from the raw listing row, never from a read by id.
  - Apply the same rule to creates: name, parent, recursion and profile.
  - Add `"fields_match": true` to the `readback` object in §3.
- **Owner:** Lead (contract); MCP teammate.

### P0-2. The Tier 1 test matrix is missing, and the one sentence about it is false

- **Where:** §5 ("Every write tool can therefore be tested live with create, readback and delete"), §9, §10.
- **The claim is false for 2 of the 7 write tools:**
  - `ensure_discrepancy_ticket`: inventory.bot's ticket right (429063) has CREATE but **no DELETE (8) and no PURGE (16)**, so the role cannot remove a ticket it created.
  - `update_computer` creates nothing, so its live test needs another shape.
  - The 5 onboarding tools are fine. The role can purge locations, groups and categories, and can delete and purge users and suppliers.
- **Nothing assigns the assignment's test list** (Tier 1 · 06): a unit test per tool; a live create, scoped readback and delete per write tool, in one process with the proxy on; a registration test per role; one recorded real agent turn; committed output with counts.
- **"One recorded real agent turn" has no owner.** It needs a model calling the MCP tools, but §9 lets each teammate choose "LLM-driven or scripted". If both agents are scripted, nobody delivers it.
- **Fix:** add a §10a test table with an owner, an exact command and a pass criterion per row. Suggested shapes:
  - **`update_computer`:** inventory.bot creates a scratch computer in Engineering (it has computer CREATE), updates it, reads it back, then purges it (it has PURGE). Seed computers are never touched.
  - **`ensure_discrepancy_ticket`:** create and read back as inventory.bot, then delete with a cleanup session for onboarding.bot in the same test process. State that tests, not the server, may read both tokens.
  - **Registration per role:** the listed tools equal `ROLE_TOOLS[role]` exactly, and calling a tool outside the map returns `TOOL_NOT_AVAILABLE`.
  - **Real agent turn:** name the owner and the transcript path (for example `transcripts/agent-turn/<id>.jsonl`).
- **Owner:** Lead (contract); MCP teammate for the rows.

### P0-3. Agent B's state resolution (D2) depends on a read that no live check covers

- **Where:** §5.3; §10.
- **Problem:** inventory.bot has right 0 on states, locations and dropdowns, so D2 builds `Certified` → `states_id` 1 by pairing raw `GET /Computer` reads with `expand_dropdowns=true` reads. Nothing checks that `expand_dropdowns` returns a name for a dropdown the session cannot read. T2 (does a PUT accept such an id) comes after this question. If the expanded read returns nothing usable, Agent B cannot set any state, and "set the state of every certified computer" fails.
- **Fix:**
  - Add **T8**: as inventory.bot, does `GET /Computer?expand_dropdowns=true` return the names of states 1-4 and locations 9, 10 and 12? It blocks `resolve_computer_values`.
  - Decide the fallback now: if T8 fails, unresolved values go to the `unresolved_value` ticket, and `REPORT.md` names this as a GLPI limitation.
- **Owner:** Lead (contract); MCP teammate (live check).

---

## P1: fix in v2 before the area's gate

### P1-1. Entities row r4 (Engineering) would be skipped instead of matched

- **Where:** §7, per-row order, step 5.
- **Problem:** step 5 skips *every* Entities row with `GLPI_RIGHT_MISSING`, and no step before it looks the entity up. Engineering exists (id 4), and `findings.md` expects r4 to be **matched existing**.
- **Fix:** for Entities rows, look up `Parent path > Name` in `list_entity_tree` first. On an exact match, return `matched_existing`; otherwise `GLPI_RIGHT_MISSING`.
- **Owner:** Lead; Agent A teammate.

### P1-2. T1 will probably fail, and then the op shape loses the certified states

- **Where:** §5.3 (location scope); §8.1 (field changes); §10 T1.
- **Problem:**
  1. **T1's first candidate is unlikely to work.** It hopes GLPI refuses an out-of-scope `locations_id`, but the seed already stores one: ENG-LT-033 in Engineering points at Berlin Office (id 12, Berlin, not recursive). Plan for that candidate failing.
  2. **Every location move is blocked meanwhile.** Until T1 is settled, no location is proven in scope, so all 7 moves are `OUT_OF_SCOPE`: ENG-LT-009, 013, 015, 017, 019 and 021 (Floor 3 → Floor 4 Lab), and ENG-LT-033 (Berlin Office → Floor 4 Lab).
  3. **The op shape takes the state changes down with them.** §8.1 builds one op per computer for all its differing fields. ENG-LT-009, 013, 015, 017 and 019 each carry a location change *and* a state change to Certified. If the op is refused whole, those 5 computers never become Certified, which breaks "set the state of every certified computer".
- **Fix:**
  - Make ops field-level: a field that cannot be proven goes into the `out_of_scope_value` or `unresolved_value` ticket, and the other fields are still applied.
  - Write down the expected plan for both T1 outcomes, so golden tasks know what to assert.
- **Owner:** Lead (contract); Agent B teammate.

### P1-3. The active entity is shared, mutable session state

- **Where:** §2 ("after any re-init"); §4 (`list_items`); §4.3.
- **Problem:**
  - **The readback moves the session.** It switches the session's active entity (step 1) and restores it later (step 5). Check-before-create lookups depend on the same state.
  - **Overlapping calls can duplicate a record.** MCP Streamable HTTP allows concurrent requests, and a model can issue tool calls in parallel. If one call's readback scope is active while another call's lookup lists, the lookup misses an existing record and the tool creates a duplicate.
  - **Re-init is ambiguous.** "Restore the same scope" does not say which one: the session's, or the one the in-flight readback needs.
  - **Recursion is unspecified.** `list_items` does not say whether it lists recursively.
- **Fix:**
  1. Run all GLPI calls in a process under one lock, held for the whole sequence of one tool.
  2. Every backend call sets the scope it needs (entity and recursion) instead of relying on what the last call left.
  3. A re-init restores the scope of the call in flight.
  4. `list_items` takes `recursive` explicitly.
- **Owner:** MCP teammate.

### P1-4. An `[]` from a read by id or a search is not handled

- **Where:** §4 (`get_item -> dict | None`); §4.1.
- **Problem:**
  - §4.1 deals with `[]` only for collection GETs, but the proxy answers *every* GET on an expired token with `200 []` (`proxy.py:293-295`).
  - `findings.md` notes that an `[]` from a read by id or from `/search` always means the session expired.
  - If `get_item` maps `[]` to `None`, the compare-and-set read reports "computer not found". That breaks the empty-read invariant.
- **Fix:** `get_item` and searches treat `[]` as an expired session: re-init, restore the scope, retry. They never return `None` for it; `None` means a 404 only.
- **Owner:** MCP teammate.

### P1-5. User lookup and readback are not defined

- **Where:** §4.2, §4.3, §6.
- **Problems:**
  - **The lookup is in the wrong place.** §4.2 looks up "in the target entity", while §6 says the login is global. A login that exists in another entity is missed, and the create then fails on GLPI's unique login. That outcome should be `CONFLICT`, not `INTERNAL`.
  - **The readback checks the wrong field.** §4.3 requires `entities_id` to equal the entity, but a user's visibility comes from its authorization (`Profile_User`: profile, entity, recursive). `glpi_users.entities_id` is only the default entity.
  - **One POST or two is unspecified.** The user and its authorization can be created in one POST (`_profiles_id`, `_entities_id`, `_is_recursive`) or in two. With two, a fault in between leaves a user with no authorization. Such a user may not be listed in any entity, so check-before-create would miss it (unverified; add a T-check if two calls are used).
- **Fix:**
  - Look users up globally by login.
  - Define a user's readback as: listed in the authorization's entity, with exactly that authorization.
  - Create the user and its authorization in one POST.
- **Owner:** MCP teammate.

### P1-6. Agent B's run lifecycle is defined only for one kill and restart

- **Where:** §8.3 (`run_id` = a hash of the entity path and the CSV hash; "the same CSV resumes the same run").
- **Problems:**
  - **Finished runs are undefined.** Nothing says what happens when the same CSV is run again after its run reached `done` or `declined`: re-plan, no-op, or refuse.
  - **A GLPI reset breaks resume.** If GLPI is reset but `state/` keeps the old checkpoint, the stale plan is replayed and every compare-and-set fails with `CONFLICT`.
  - **Golden tasks share state.** Nothing says how they keep their checkpoints apart.
  - **A declined run is stuck.** The same CSV can never be approved, because the question is never asked again.
- **Fix:**
  - Only `planned`, `asked`, `approved` and `finalising` resume.
  - `done` and `declined` start a new run (the `run_id` plus a counter), which re-plans against GLPI.
  - Add a `--state-dir` flag for golden tasks.
- **Owner:** Lead; Agent B teammate.

### P1-7. The D1 marker will match a stale ticket from an earlier run

- **Where:** §5.4 (marker = `sha256(entity_path|kind)`); D1.
- **Problem:**
  - The key contains neither a run nor the ticket's content. Once a `duplicate_serial` ticket exists, every later run in Engineering matches it as `matched_existing`, even when its members differ.
  - The live session will "change the proxy seed and add a record", then rerun. A newly added duplicate serial would never be reported, and the audit would show "matched" for a ticket that does not list it.
- **Fix:**
  - Keep D1's key; it survives a kill and restart.
  - Compare the ticket's item lines with the plan. If they differ, either add a follow-up to the same ticket, keyed by the item set, or refuse with `CONFLICT` and name the missing items.
  - **The user needs to confirm this**, because it extends D1.
- **Owner:** user (decision); Agent B teammate.

### P1-8. The harness half of Tier 2 has no contract

- **Where:** §9.
- **Problems:**
  - **No interface exists** for any harness requirement: a CLI per agent, a status view, at least 8 golden tasks with machine-checkable pass criteria, run with the proxy on, and a measured pass rate with failing tasks named.
  - **The one human question has no scriptable channel.** Golden tasks need to answer it through stdin or a flag, while the transcript still shows exactly one question.
  - **Resets need the user.** The obvious reset between tasks is `docker compose down -v`, a destructive operation that the hook pauses for the user's confirmation. Golden tasks cannot depend on an unattended reset.
- **Fix:** add a §9a with:
  - the CLI names and flags (`--state-dir`, `--answer`);
  - the golden task file format: setup, command, machine-checkable assertions;
  - the pass-rate output: `test-output/golden.txt`, with executed, passed, failed and skipped counts and the failing tasks named;
  - the reset strategy. Either the tasks are idempotent against the current GLPI state or clean up their own records, or one reset approved by the user runs before the full suite.
- **Owner:** Lead; Agent B and harness teammate.

---

## P2: fix during Phase 3

| # | Where | Issue | Fix |
|---|---|---|---|
| P2-1 | §3, §4.1 | A write whose 3 retries all hit `injected_502` was provably never applied. But `UPSTREAM_UNAVAILABLE` is "never used for writes", so that case has no defined result. | Allow `refused` with `UPSTREAM_UNAVAILABLE` for a write when every attempt was provably not forwarded (`injected_502`, the proxy's 401). Otherwise `unknown`. |
| P2-2 | §3 (empty reads) | The order of the alive check is not stated. Calling `getFullSession` *after* the empty read is sound, because an expired token stays expired until a new `initSession`; calling it *before* is not. GLPI's own expired-session 401 (an array, `["ERROR_SESSION_TOKEN_INVALID", …]`) is not listed for reads. | Say "check after the empty read", and treat both 401 forms as expiry. |
| P2-3 | §7 step 2 | "The earlier row wins" chooses silently when two rows with the same key *conflict*, for example the same login with a different entity. That goes against "refuse on ambiguity". It is harmless for Users r2/r10, where r10 is a subset with a missing field. | A later row that is identical or a subset: "duplicate of row N". Conflicting rows: both `AMBIGUOUS`. |
| P2-4 | §7 (second run) | "Zero writes" is a gate check, but nothing says how it is measured. The proxy's `api_calls` counts reads too. | Count POST, PUT and DELETE per run in the server's masked log, and put the number in the Agent A report. |
| P2-5 | §5.2 | `update_computer` accepts only ids that `resolve_computer_values` "proved". That ties two calls together through server memory, which is lost on a restart. | `update_computer` resolves its targets again itself. |
| P2-6 | §8.1 | There is no rule for a blank CSV `Location` or `User`: does it clear the value in GLPI, or mean "not recorded"? In the current data it occurs only in skipped duplicate rows. | Mirror the workbook decision: a blank never clears, and the difference is reported. |
| P2-7 | §5.1, §7 step 4 | Profiles and supplier types have no read tool, and the input form (name or id) is not stated. | `ensure_user` and `ensure_supplier` take the **name** and resolve it inside the tool. An unknown name is `INVALID_VALUE`. |
| P2-8 | §2 | The Streamable HTTP server has no authentication, holds a bot token, and has no stated bind address. | Bind to `127.0.0.1` only, with a `# Decision:` comment. |
| P2-9 | §4.1 | One read can take 4 attempts × 130 s in the worst case, which may exceed the MCP client's tool-call timeout. A client that gives up on a write tool sees an error while the server may still commit. | Cap each tool's total time below the client timeout, and return `unknown` or `UPSTREAM_UNAVAILABLE` at the cap. Agents treat a client-side timeout on a write as unknown. |
| P2-10 | Header | "Python 3.11 + `mcp` SDK" is still an unconfirmed assumption inside a contract marked as locked. | Confirm it with the user, or say v1 is locked except for this point. |
| P2-11 | §9 | Each agent tests against "a fake MCP client", but nobody owns it, so two separate fakes will drift. No gate command or pass criterion is defined per area. | The MCP teammate publishes one fake plus fixture envelopes. Add a gate table: area, exact command, pass criterion. |
| P2-12 | §2 | Refusing a path "before any GLPI call" implies a cached entity tree. The live session adds records, so a cache that is never refreshed turns a new entity into `NOT_FOUND`. | On a miss, refresh the tree once before refusing. |

## P3: editorial

| # | Where | Issue |
|---|---|---|
| P3-1 | §4 | The comment on `delete` says "tests only (§7)", but §7 is Agent A. The tests are in §10. |
| P3-2 | §2 vs §5.4 | §2 gives "every tool" an optional `entity_path`, but §5.4 says a ticket's entity is always the session entity. `update_computer` and `session_info` have no use for one either. List the tools that take it. |
| P3-3 | §5.4 | The marker hashes the `entity_path` string, which has no canonical spelling (`Root` or `Root entity`). Hash the entity id, or name the canonical form. |
| P3-4 | §8.3 | The final op statuses are not listed. A resume should re-run only `pending` and `unknown`. |
| P3-5 | §8.2 | `plan_sha256` is computed over a serialization that is not specified. Use canonical JSON (sorted keys, no whitespace). |
| P3-6 | §5 | For `TOOL_NOT_AVAILABLE`, the MCP SDK answers an unknown tool with its own error. Say whether the server intercepts it to return the §3 envelope. |
| P3-7 | §2 | Optional evidence: at startup, call `GET /_proxy/health` and log its `seed_fingerprint`. That shows all traffic goes through the proxy. |
| P3-8 | §6 | Parent categories and locations: say which entity the parent is looked up in, the same one or a recursive ancestor. Every current row uses the same entity. |
| P3-9 | §6 | Define a user authorization match as "an authorization with exactly this (profile, entity, recursive) exists". |
| P3-10 | `findings.md` | It cites `docs/findings-review.md` three times (lines 9, 238 and 282). That file was never committed and no longer exists. |

---

## What the contract gets right

- **The decisions are transcribed accurately:**

  | Decision | Where in the contract |
  |---|---|
  | API (legacy only) | §1 |
  | Blanks | §5.1 |
  | Entities (no create) | §5 |
  | D1 | §5.4, §8.3 |
  | D2 | §5.3, §8.1, §8.2 |
  | D3 | §8.1 |
  | D4 | §6, §8.1 |
  | D5 | §6 (`CONFLICT`) |
  | D6 | §7 step 1 |
  | D7 | §5.1 |

- **Tier 1 invariants are built in.** Role and scope come only from the environment, and an out-of-scope path is refused before any GLPI call. There is one envelope with an explicit `unknown` state. The role map is fail-closed. Writes are classified as `findings.md` says, including `upstream_unreachable` as unknown. Every create checks before it creates. The client timeout (130 s) exceeds the proxy's worst case.
- **Agent B is crash-safe.** GLPI is the source of truth, and the checkpoint is written atomically. A restart reloads the stored plan instead of planning again. Compare-and-set updates and the marker lookup make a resume harmless. The audit comes from a fresh readback, not from the checkpoint.
- **The process is clear.** Each worktree owns its paths, and only the Lead changes the contract, with the messages logged in `WORKLOG.md`. Live check results go into `findings.md` together with the command that showed them.
