# Shared contract: MCP server, Agent A, Agent B (v1, locked 2026-12-10)

Every area builds against this file. Facts and the user's decisions (D1-D7) are in `docs/findings.md`; this file turns them into interfaces.

**Changing it:**
- Only the Lead changes this file.
- A teammate who needs a change messages the Lead with the change and the reason.
- The Lead updates the file, bumps the version, messages every teammate, and logs the message in `WORKLOG.md`.

**Assumption, not yet confirmed by the user:** the implementation is Python 3.11 with the official `mcp` SDK (the proxy is Python, and Python 3.11 is installed locally).

## 1. Layers

```
Agent A / Agent B  ──MCP──>  MCP tools  ──>  GlpiBackend (interface)  ──>  LegacyRestBackend  ──>  proxy :8080  ──>  GLPI
                                                                     └─>  (HL OAuth backend: not built)
```

- **Tools** speak in tasks and entity paths. They never see URLs, headers, Session-Tokens, search field ids or GLPI error arrays.
- **`GlpiBackend`** speaks in itemtypes, entity ids and outcomes. All legacy-API quirks live in `LegacyRestBackend`: session, scope, 206 paging, array errors and search ids.
- **`# Decision:`** at the interface: legacy only, because the pack provisions no OAuth client; the interface exists so `/api.php` can be added later.

## 2. Process, role and scope

- **One server process per role**, configured only from the environment, never from a prompt or argv:

  | Variable | Values |
  |---|---|
  | `GLPI_MCP_ROLE` | `onboarding` or `inventory`. Anything else stops the server at startup. |
  | `GLPI_MCP_ENTITY` | Session entity path. Agent A uses `Root > Acme`. Agent B uses `Root > Acme > India > Engineering`. |
  | `GLPI_URL` | Default `http://localhost:8080` (the proxy, nothing else). |
  | `GLPI_MCP_PORT` | Transport port. |
  | `GLPI_APP_TOKEN` | API client token. |
  | `GLPI_API_TOKEN_ONBOARDING` / `GLPI_API_TOKEN_INVENTORY` | The role picks one; the other is never read. |

- **Transport:** MCP Streamable HTTP. The same HTTP server answers `GET /version` with `{"commit": "<git sha>", "dirty": <bool>}`.
- **Startup:** `initSession`, resolve `GLPI_MCP_ENTITY` to an id, then `changeActiveEntities` with `is_recursive: true`.
- **After any re-init:** restore the same scope before retrying the call.
- **Every tool has an optional `entity_path`.** It defaults to the session entity. A path outside the session subtree is refused (`OUT_OF_SCOPE`) **before** any GLPI call.
- **Entity paths:**
  - The first input segment `Root` maps to GLPI's `Root entity`, with a `# Decision:` comment.
  - Every other segment must match exactly: case-sensitive, no trimming beyond the outer whitespace of the whole cell, no fuzzy matching.
  - For an unmatched path, the refusal's `resolve_hint` may *name* close candidates (e.g. `India > Engineering` for `India > Eng`), but never uses them.

## 3. Result envelope (every tool, no exceptions)

Every tool returns exactly one of these. A raw exception never crosses the MCP boundary. Secrets, tokens and tracebacks never appear in a result or a log.

```jsonc
// success
{"status": "ok",
 "result": { ... },                       // tool-specific, see §5
 "readback": {                            // writes only
    "entity_path": "Root > Acme > India", "id": 42,
    "listed": true,                       // found in the scoped listing (§4.3)
    "child_checked": true | null }}       // recursive records: also seen from one child entity

// refusal: nothing was written by this call
{"status": "refused", "code": "<CODE>", "reason": "<one sentence>",
 "resolve_hint": "<what would make this succeed>", "details": { ... }}

// unknown: a write may or may not have happened
{"status": "unknown", "reason": "<e.g. 504 upstream_timeout and no match found yet>",
 "glpi_id": 42 | null, "safe_to_retry": true}   // the tool checks before it creates on retry
```

### Refusal codes

| Code | When |
|---|---|
| `OUT_OF_SCOPE` | The target entity, record or value is outside the session subtree. |
| `MISSING_REQUIRED_FIELD` | A required input is blank. `details.fields` lists them. |
| `INVALID_VALUE` | A value outside the known vocabulary (profile, supplier type, state). |
| `NOT_FOUND` | A referenced entity, parent or user does not exist in scope. |
| `AMBIGUOUS` | More than one candidate: several matches, or a case- or whitespace-only near match in the same entity. |
| `CONFLICT` | An existing record's non-blank values differ from the input (generalises D5), or a computer's current value is neither the expected nor the target value. |
| `GLPI_RIGHT_MISSING` | The session's profile lacks the right, or GLPI answered `ERROR_RIGHT_MISSING`. |
| `UPSTREAM_UNAVAILABLE` | Read retries are exhausted (502s or timeouts). Never used for writes; writes use `unknown`. |
| `SESSION_FAILED` | `initSession` cannot succeed. |
| `TOOL_NOT_AVAILABLE` | The tool is not in this role's map. |
| `INTERNAL` | Anything else. A sanitised one-line reason; the full detail goes only to the masked server log. |

### Empty reads

A list result carries `"empty_verified": true` only when the list is empty **and** all three of these hold:
1. The session was confirmed alive. `getFullSession` returned an object with `session`; `[]` means expired.
2. The active entity was confirmed to be the expected one.
3. GLPI did not answer with an error.

Otherwise the call re-inits, restores scope and retries. If the doubt remains, it returns `UPSTREAM_UNAVAILABLE`. An empty list is never reported as "none" without this check.

## 4. `GlpiBackend` interface

```python
class GlpiBackend(Protocol):
    def open(self, entity_id: int) -> None: ...          # initSession + scope (recursive)
    def close(self) -> None: ...                          # killSession
    def whoami(self) -> SessionInfo: ...                  # alive check, active entity, profile rights
    def entity_tree(self) -> list[EntityNode]: ...        # id, name, completename, parent_id, ancestors
    def list_items(self, itemtype: str, entity_id: int, *, child_check: bool = False,
                   expand_dropdowns: bool = False) -> list[dict]: ...   # §4.3, pages to the end
    def get_item(self, itemtype: str, item_id: int, *, expand_dropdowns: bool = False) -> dict | None: ...
    def create(self, itemtype: str, payload: dict) -> WriteOutcome: ...
    def update(self, itemtype: str, item_id: int, payload: dict) -> WriteOutcome: ...
    def delete(self, itemtype: str, item_id: int, *, purge: bool) -> WriteOutcome: ...  # tests only (§7)

WriteOutcome = Applied(id) | NotApplied(code, reason) | Unknown(reason)
```

### 4.1 Retries and timeouts (inside the backend)

- **Client read timeout:** 130 s, which is longer than the proxy's 120 s upstream timeout plus the injected delay.
- **Reads:** up to 4 attempts, with backoff of 0.5, 1 and 2 s, on 502, 504 or a timeout.
- **An `[]` from a collection GET:** do the §3 empty check. If the session expired, re-init, restore scope and retry. At most 2 re-inits per call.
- **Writes, classified as in the `findings.md` write-outcome table:**

  | Response | Outcome |
  |---|---|
  | `injected_502`, or the proxy's expired-token 401 (after re-init and re-scope) | `NotApplied`, retried up to 3 times |
  | `injected_timeout`, `upstream_timeout`, `upstream_unreachable`, our own timeout, or a GLPI 5xx | `Unknown` |

  The backend **never** retries an `Unknown` write. The tool layer resolves it (§4.2).
- **206 is success.** `list_items` pages by `Content-Range` until it reaches the total. The page size is configurable; the default 50 is unverified (T4).

### 4.2 Check before create (tool layer)

Every create is preceded by a lookup on the natural key (§6), in the target entity. After an `Unknown` outcome, the tool looks up again, up to 3 times:
- **Found once:** treat it as `Applied`, then read back.
- **Found more than once:** refuse with `AMBIGUOUS`.
- **Still not found:** return `unknown` with `safe_to_retry: true`.

The next call creates only if the lookup still finds nothing. Updates are compare-and-set (§5.2), so repeating one is harmless.

### 4.3 Readback, "the way the UI lists it"

After every applied write, the tool:
1. switches the active entity to the record's **own** entity, `is_recursive: false`, which is what a user there sees;
2. lists the itemtype (paging to the end);
3. requires the id to be present **and** `entities_id` to equal that entity;
4. if the record is recursive and that entity has a child, also confirms it from one child;
5. restores the session scope. The scope never leaves the session subtree.

A record that cannot be confirmed after retries returns `unknown` with its `glpi_id`. Reading by id is never used as proof.

## 5. MCP tools and the role map (fail-closed)

A tool is registered only if the process's role has it in `ROLE_TOOLS`. Unlisted tools are not listed and cannot be called. `docs/tool-catalog.md` (owner: MCP teammate) documents each tool's inputs, outputs and refusals in full. The list below is the binding set.

| Tool | Kind | Pairs with | onboarding | inventory |
|---|---|---|---|---|
| `session_info` | read | none | ✓ | ✓ |
| `list_entity_tree` | read (tree-scoped) | none | ✓ | ✓ |
| `ensure_location` | write | `list_locations` | ✓ | |
| `list_locations` | read | | ✓ | |
| `ensure_group` | write | `list_groups` | ✓ | |
| `list_groups` | read | | ✓ | |
| `ensure_user` | write | `list_users` | ✓ | |
| `list_users` | read | | ✓ | ✓ |
| `ensure_supplier` | write | `list_suppliers` | ✓ | |
| `list_suppliers` | read | | ✓ | |
| `ensure_category` | write | `list_categories` | ✓ | |
| `list_categories` | read | | ✓ | |
| `list_computers` | read | | | ✓ |
| `find_computers_by_serial` | read | | | ✓ |
| `resolve_computer_values` | read | | | ✓ |
| `update_computer` | write | `list_computers` | | ✓ |
| `ensure_discrepancy_ticket` | write | `list_discrepancy_tickets` | | ✓ |
| `list_discrepancy_tickets` | read | | | ✓ |

**There is no entity-creation tool.** `session_info` reports the role's GLPI rights (`can_create: {entity: false, location: true, ...}`, from `getFullSession`; T7). Agent A uses it to skip Entities rows with `GLPI_RIGHT_MISSING`. Every write tool can therefore be tested live with create, readback and delete.

### 5.1 `ensure_*` (onboarding)

- **Input:** the full desired record. `entity_path`, `name` or `login`, the type-specific fields, and `recursive` where the sheet has Visible.
- **Result:** `{"outcome": "created" | "matched_existing", "id": N, "notes": [...]}`.
- **Matching:** by natural key (§6) in the **exact** entity only. A record inherited from a parent entity, or with the same name elsewhere, is not a match.
- **Existing record:** if every non-blank input equals GLPI, the result is `matched_existing`. Blank inputs never conflict and never clear anything; the difference goes into `notes`. If any non-blank input differs, the tool refuses with `CONFLICT`, naming the field and both values. Existing records are never updated.
- **Recursion where the sheet has no Visible column (D7):** categories are sent as `is_recursive=1`, suppliers as `is_recursive=0`.

### 5.2 `update_computer` (inventory)

- **Input:** `{"computer_id", "expected": {field: id}, "target": {field: id}}`. The fields are limited to `states_id`, `locations_id` and `users_id`.
- **Compare-and-set:**
  1. read the current values;
  2. if all fields already equal `target`, return `{"outcome": "already_applied"}` with no write;
  3. if every field is either its `expected` or its `target` value, write only the fields that differ, then read back;
  4. otherwise refuse with `CONFLICT`.
- **Value checks:** a target id is accepted only if `resolve_computer_values` proved it in scope. Otherwise the tool refuses with `OUT_OF_SCOPE` or `NOT_FOUND`.

### 5.3 `resolve_computer_values` (inventory)

- **What it returns:** name → id maps for `states` and `locations`, built from paired raw and `expand_dropdowns=true` reads of the computers in the session entity (D2). inventory.bot has no state, location or dropdown read right. It also returns `users` (login → id) from `list_users`.
- **Limit:** a value no computer uses cannot be resolved. Such a value is reported, never guessed.
- **Location scope:** a location is usable only if it is **proven** to be in or visible from the session entity. How to prove it with inventory.bot's rights is open (T1). Until T1 is settled, an unproven location is `OUT_OF_SCOPE`. This is the ENG-LT-035 → Berlin Office case.

### 5.4 `ensure_discrepancy_ticket` (inventory, D1)

- **Input:** `{"kind", "title", "items": [...]}`. The entity is always the session entity.
- **Marker:** `RECONKEY-` followed by the first 16 hex characters of `sha256("<entity_path>|<kind>")`, embedded in the content.
  - It uses only hex because GLPI stores ticket content as encoded HTML, so a raw `>` in a path may not survive (T5). That gets a `# Decision:` comment.
- **Before creating:** list the tickets in the session entity, and compare the marker exactly in code. If found, the result is `matched_existing` with no write.
- **Content:** always non-empty, because the description is mandatory. It holds the marker, the kind and one line per item (CSV line, serial, computer, the problem, what would resolve it).
- **Never** match a ticket by title; seed tickets already mention ENG-LT-007, 012 and 021.

## 6. Natural keys (matching and check-before-create)

| Itemtype | Key, compared exactly | Notes |
|---|---|---|
| Entity | completename (with the `Root` mapping) | read only |
| Location | `(entities_id, name, parent location id)` | `Mumbai Office` in India ≠ in Acme ≠ `mumbai office` in Sales |
| Group | `(entities_id, name)` | |
| User | `login` (global in GLPI) | Then compare the authorization `(profile, entity, recursive)`; a difference is a `CONFLICT` (D5) |
| Supplier | `(entities_id, name)` | |
| ITIL category | `(entities_id, completename)` | The parent must exist first |
| Computer | `serial`, equal in code, within the session entity | 0 matches: unknown serial. More than 1: duplicate (D4) |
| Ticket | the `RECONKEY-…` marker in the content, within the session entity | D1 |

## 7. Agent A (onboarding): order, rules and report

- **Sheet order:** Entities, Locations (parents first), Groups, Users, Suppliers, Categories (parents first).
- **Per-row check order** (the first failure decides the status):
  1. Required fields: an absent one is reported first, before anything else about the row (D6, Users r10, r23).
  2. Duplicate key in the same sheet: the earlier row wins; a later one is skipped as a "duplicate of row N".
  3. The entity path resolves exactly and lies within the session subtree.
  4. References resolve: parent location or category, profile, supplier type.
  5. The right exists (`session_info.can_create`). Entities rows are skipped with `GLPI_RIGHT_MISSING`.
  6. `ensure_*`.
- **Rows inside an entity that doesn't exist:** skipped with `NOT_FOUND`, and the `resolve_hint` names the Entities row that would have created it.
- **Report:** `reports/agent-a/<run_id>.json` and `.md`. One entry per workbook row:

  ```json
  {"sheet": "Users", "row": 9, "key": "jonas.weber",
   "status": "created | matched_existing | skipped_with_reason | unknown",
   "code": "CONFLICT", "reason": "...", "resolve_hint": "...", "glpi_id": 31, "notes": []}
  ```

- **Second run:** every `created` row becomes `matched_existing`, with zero writes. This is a gate check.

## 8. Agent B (inventory): plan, one question, crash-safe finalise

### 8.1 Plan

- **Entity check:** CSV line 1 must equal the server's session entity; otherwise refuse `OUT_OF_SCOPE`.
- **Parsing:** read with universal newlines.
- **Rows that change nothing in GLPI:**
  - A blank State* skips the whole row (`missing_required_field`).
  - State `Missing` changes no state, and the computer goes into the `unmapped_state` ticket. Its other fields are reconciled as usual.
  - Asset names are compared but never written (D3).
- **Field changes:** one `update_computer` op per computer, covering all its differing fields (`states_id`, `locations_id`, `users_id`).
- **State mapping**, in config with a `# Decision:` comment:

  | CSV | GLPI |
  |---|---|
  | `Certified` | `Certified 2026-Q4` |
  | `In use` | `In use` |
  | `In repair` | `In repair` |
  | `Missing` | none (ticket) |

- **Discrepancy kinds:** one ticket per kind that has at least one member.

  | Kind | Members (seed + CSV) |
  |---|---|
  | `duplicate_serial` | 4 CSV serials (ENG-LT-002, 004, 006, 008), plus any serial with more than one GLPI match (D4) |
  | `unknown_serial` | `9ZZ7781QQQ`, `9ZZ7782QQQ` |
  | `missing_required_field` | ENG-LT-025 (blank State) |
  | `unmapped_state` | ENG-LT-038 (`Missing`) |
  | `asset_name_mismatch` | ENG-LT-023 (`ENG-LT-023-OLD`), ENG-LT-024 (`ENG LT 024`) |
  | `out_of_scope_value` | ENG-LT-035 → Berlin Office |
  | `unresolved_value` | a location, user or state that can't be resolved in scope |

### 8.2 The single human question

- **Asked exactly once per `run_id`.** It shows the whole plan:
  - the field updates per computer, with the **6 state downgrades** (ENG-LT-023, 026 to 030) listed separately (D2);
  - the tickets to open, per kind;
  - the skipped rows, with their reasons.
- **The question:** "Apply this plan? [yes/no]". Anything but `yes` means declined, and nothing is written.
- **Binding:** the answer is stored in the checkpoint together with `plan_sha256`. After a restart the question is not asked again.
- **Killed before an answer was stored:** the same plan (same hash) is presented again. It is still the one question, never answered.

### 8.3 Checkpoint (`state/agent-b/<run_id>.json`, gitignored)

Written atomically (temp file, fsync, `os.replace`) after every status change.

```jsonc
{"schema": 1,
 "run_id": "b-<first 12 hex of sha256(entity_path|csv_sha256)>",   // the same CSV resumes the same run
 "entity_path": "Root > Acme > India > Engineering", "csv_sha256": "...",
 "phase": "planned | asked | approved | declined | finalising | done",
 "plan_sha256": "...",
 "plan": [
   {"op_id": "upd-<computer_id>", "kind": "update_computer", "computer_id": 23,
    "expected": {"states_id": 1}, "target": {"states_id": 2}, "csv_lines": [22]},
   {"op_id": "ticket-duplicate_serial", "kind": "ticket", "group_key": ["<entity_path>", "duplicate_serial"],
    "marker": "RECONKEY-…", "items": [ ... ]}],
 "approval": {"answer": "yes", "plan_sha256": "...", "at": "<UTC ISO>"},
 "ops": {"<op_id>": {"status": "pending | applied | already_applied | unknown | conflict", "glpi_id": 123, "at": "..."}}}
```

- **Resume:** GLPI is the truth; the checkpoint only orders the work. On restart, the run reloads the stored plan (it does not re-plan) and re-runs every op whose status isn't final. The compare-and-set and the marker lookup turn already-done work into `already_applied` or `matched_existing`. That is what guarantees no double updates and no duplicate tickets.
- **Audit report:** `reports/agent-b/<run_id>.json` and `.md`, built from a **fresh scoped readback** of every planned computer and ticket. It is not built from the checkpoint. Each op lists its target value, GLPI's actual value and whether they match.

## 9. Harness, transcripts and layout

| Path | Owner (worktree) |
|---|---|
| `mcp_server/` (backend, tools, role map, `/version`), `tests/mcp/`, `docs/tool-catalog.md` | MCP teammate (`D:\wt\mcp`) |
| `agents/agent_a/`, `tests/agent_a/` | Agent A teammate (`D:\wt\agent-a`) |
| `agents/agent_b/`, `harness/`, `golden/`, `tests/agent_b/` | Agent B and harness teammate (`D:\wt\agent-b`) |
| `docs/contract.md`, `docs/findings.md`, `WORKLOG.md`, `CLAUDE.md` | Lead only |

- **Generated output:** `transcripts/<agent>/<run_id>.jsonl` (agent runs, committed), `reports/` (committed examples), `state/` (gitignored) and `test-output/<area>.txt` (committed, with counts).
- **Before the MCP server merges:** the agents test against a fake MCP client that returns the §3 envelopes and the §5 tool shapes. Their live tests run after the merge, on `main`.
- **How each agent decides what to call** (LLM-driven or scripted) is up to its teammate. It may only reach GLPI through these MCP tools.

## 10. Live checks before a tool is accepted (owner: MCP teammate)

| # | Check | Blocks |
|---|---|---|
| T1 | How inventory.bot can prove a location is in scope, with location right 0. Candidates: GLPI refusing an out-of-scope `locations_id` on PUT; a search option exposing the location's entity. If neither works, fail closed and report it as a GLPI flaw. | `resolve_computer_values`, `update_computer` |
| T2 | Does `PUT /Computer/:id` accept a `states_id` or `locations_id` that inventory.bot cannot read? | `update_computer` |
| T3 | Does `changeActiveEntities` default `is_recursive` to false? | backend scope |
| T4 | The default page size, and the 206 / `Content-Range` behaviour | `list_items` |
| T5 | Does GLPI HTML-encode ticket content? (The marker is hex either way.) | `ensure_discrepancy_ticket` |
| T6 | Can onboarding.bot grant Self-Service, Technician and Admin (`maya.iyer` as Admin at Acme)? | `ensure_user` |
| T7 | Does `getFullSession` expose the active profile's rights for `session_info.can_create`? | `session_info` |

Each result is recorded in `docs/findings.md` by the Lead, with the command that showed it.
