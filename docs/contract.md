# Shared contract: MCP server, Agent A, Agent B (v3.1, locked 2026-12-10)

Every area builds against this file. Facts and the user's decisions (D1-D8) are in `docs/findings.md`; this file turns them into interfaces.

**Changing it:**
- Only the Lead changes this file.
- A teammate who needs a change messages the Lead with the change and the reason.
- The Lead updates the file, bumps the version, messages every teammate, and logs the message in `WORKLOG.md`.

**Stack (confirmed by the user, 2026-12-10):** Python 3.11 with the official `mcp` SDK, managed with uv (`pyproject.toml`, `uv.lock`; decision U4 in `docs/phase-3-design.md` §9).
- **Commands:** every Python command is run as `uv run python -m …` from the worktree's root. Where this file writes a bare `python -m …`, read it as `uv run python -m …`.
- **SDK:** `mcp` is pinned `>=2.3,<3`. In 2.x the low-level `mcp.server.lowlevel.Server` takes its handlers in the constructor (`on_list_tools=`, `on_call_tool=`), not as decorators; `Server.streamable_http_app()` gives the Starlette app; `mcp.client.client.Client(server)` connects in-process. `FastMCP` was renamed `MCPServer`. Step 3.2a of the design checks these before anything is built on them.

**Changes in v3** (from `docs/phase-3-design.md` §4; "delta" is that table's number):

| Area | Change | Delta |
|---|---|---|
| Scope calls | `POST /changeActiveEntities` is faulted like a write but is idempotent: retried on any failure, never `unknown`, not counted in `writes`. The scope is cached and the call skipped when unchanged (§2, §4, §4.1). | 1 |
| Client | The `ToolClient` interface and its client-side envelopes (§9). | 2 |
| Launcher | A child server on a free `127.0.0.1` port; secrets only through the environment; `/version` as the readiness check; exit on stdin EOF (§2). | 3 |
| Transcripts | The event schema and the append rules (§9.1). | 4 |
| Server log | A JSONL log with `write_forwarded` events (§2). | 5 |
| Exit codes | Both agents: 0 done, 2 declined, 3 refused at start, 4 `unknown` ops remain, 1 internal (§9.1). | 6 |
| Agent B lifecycle | `done` only when every op is final; `unknown` ops are retried once at the end of finalise (§8.3). | 7 |
| Agent B gate | At most one forwarded PUT per update op, unless an `unknown` result or an `op_start` with no `op_result` explains more (§11). | 8 |
| Golden tasks | The task list, the YAML schema and the assertion kinds (§9.1). | 9 |
| Live tests | "One process" means the server runs in the test process over the in-memory transport; scratch naming (§11). | 10 |
| Agent A | One in-run retry of `unknown`; dependent rows name their parent row; `run_id` format (§7). | 11 |
| Credentials | `GLPI_ENV_FILE`, so worktrees share one credentials file without copying it (§2). | 12 |
| Agents | Both agents are deterministic Python programs, not LLM-driven (§9). | 13 |
| Agent A report code | `DUPLICATE_ROW` for a row skipped as a duplicate of an earlier row (§7). Added 2026-12-10 on the Agent A teammate's question; not one of the design's 13 deltas. | - |
| Agent A duplicates | A later row that adds a non-blank cell an earlier same-key row lacks makes the whole group `AMBIGUOUS` (§7). Clarified 2026-12-10, same source. | - |
| Agent B results | `update_computer` returns outcome `applied` or `already_applied` with `changed` (§5.2); a transient refusal (`UPSTREAM_UNAVAILABLE`, `SESSION_FAILED`, `INTERNAL`) is stored as op status `unknown`, never `refused` (§8.3). Added 2026-12-10 on the Agent B teammate's questions. | - |
| Client address | `ToolClient.server_url` (a string, or `None` on `FakeClient`): the launched server's base URL, so golden 10 can call the real `GET /version` (§9). Added 2026-12-10 on the Agent B teammate's question. | - |
| Rights and ordering | `can_create` always has six keys, a missing key reads as `false` (§5); steps 4 and 7 of §7 both happen inside `ensure_*`, so the right check comes first; `<agent>` folders are `agent-a` / `agent-b`, and Agent A never reuses a `run_id` file (§9). Clarified 2026-12-10, same source. | - |

**Changes in v3.1** (2026-12-10, after the live checks T1-T10; results and the commands that showed them are in `docs/findings.md`, "Live checks T1-T10"):

| Area | Change | Source |
|---|---|---|
| Agent B plan | **T1 failed**, so the golden tasks assert the right-hand column of §8.1 ("T1 fails"): 16 update ops, no location field is ever written, ENG-LT-035 goes to `unresolved_value`. | T1 |
| Page size | GLPI's default page is **15** rows, not 50 (§4.1). | T4 |
| `ensure_user` | onboarding.bot **cannot grant Technician**: GLPI answers success and silently gives Self-Service. The tool refuses such a create with `GLPI_RIGHT_MISSING` before any write; any other readback mismatch is `CONFLICT` with `details.written: true` (§3, §5.1). The workbook's expected outcome changes: 23 created, 14 matched, 17 skipped (§9.1 tasks 01 and 02). | T6 |
| Result shapes | The confirmed `result` shape of every tool is now in §5.5. `ensure_supplier` and `ensure_category` take no `recursive` argument. | MCP teammate, 2026-12-10 |
| Plan hash | `plan_sha256` is defined (§8.2) and the checkpoint gains `plan_report` (§8.3). | Agent B CR 2 |
| Golden 07 | The run number is "not 06's", not a fixed `-2` (§9.1). | Agent B CR 1 |

**Changes in v2** (from the review in `review/contract-review.md`):

| Area | Change | Review item |
|---|---|---|
| Readback | Readbacks compare the written fields from the listing row (`fields_match`). | P0-1 |
| Tests | Added the Tier 1 test matrix and gates (§11), and removed the false claim that every write tool is deletable by its own role. | P0-2, P2-11 |
| Live checks | Added T8 (`expand_dropdowns` names for unreadable dropdowns) with a fallback, plus T9 and T10. | P0-3 |
| Agent A | Entities rows are looked up before the right check. | P1-1 |
| Agent B ops | Ops are field-level: an unprovable field never blocks the others. The expected plan is given for both T1 outcomes. | P1-2 |
| Backend scope | One lock per process; every call sets its own scope. | P1-3 |
| Expired sessions | An `[]` from a read by id or a search means expiry. | P1-4 |
| Users | Users are looked up globally, created in one POST, and read back by authorization. | P1-5 |
| Agent B runs | The run lifecycle is defined, and a `--state-dir` flag added. | P1-6 |
| Tickets | A stale ticket gets one followup (D8). | P1-7 |
| Harness | Added the harness contract and reset strategy (§9.1). | P1-8 |
| Robustness | All the P2 items. | P2-1 to P2-12 |
| Editorial | All the P3 items. | P3-1 to P3-10 |

## 1. Layers

```
Agent A / Agent B  ──MCP──>  MCP tools  ──>  GlpiBackend (interface)  ──>  LegacyRestBackend  ──>  proxy :8080  ──>  GLPI
                                                                     └─>  (HL OAuth backend: not built)
```

- **Tools** speak in tasks and entity paths. They never see URLs, headers, Session-Tokens, search field ids or GLPI error arrays.
- **`GlpiBackend`** speaks in itemtypes, entity ids and outcomes. All legacy-API quirks live in `LegacyRestBackend`: session, scope, 206 paging, array errors and search ids.
- **`# Decision:`** at the interface: legacy only, because the pack provisions no OAuth client. The interface exists so that `/api.php` can be added later.

## 2. Process, role and scope

- **One server process per role**, configured only from the environment, never from a prompt or argv:

  | Variable | Values |
  |---|---|
  | `GLPI_MCP_ROLE` | `onboarding` or `inventory`. Anything else stops the server at startup. |
  | `GLPI_MCP_ENTITY` | The session entity path. Agent A uses `Root > Acme`; Agent B uses `Root > Acme > India > Engineering`. |
  | `GLPI_URL` | Default `http://localhost:8080` (the proxy, nothing else). |
  | `GLPI_MCP_PORT` | The transport port. The server binds to **`127.0.0.1` only** (`# Decision:` it has no authentication and holds a bot token). |
  | `GLPI_MCP_TOOL_BUDGET_S` | The longest one tool call may take, in seconds. Default 300 (§4.1). |
  | `GLPI_APP_TOKEN` | The API client token. |
  | `GLPI_API_TOKEN_ONBOARDING` / `GLPI_API_TOKEN_INVENTORY` | The role picks one, and the server never reads the other: the launcher passes the child only its own role's token (and the app token), and log masking uses only those secrets. Only tests may read both (§11). (Enforced from M2 follow-up, 2026-12-10, after the M2 audit found the code loaded both.) |
  | `GLPI_ENV_FILE` | Optional. The credentials normally come from the environment; if they are absent, the process itself reads this file (default `./.env`). No session prints it. A worktree sets it to the main checkout's file, so credentials are never copied. |
  | `GLPI_MCP_LOG_FILE` | The server's log file. Default `logs/mcp/<role>-<UTC>-<pid>.jsonl`. The launcher sets it and records it in the agent's `run_start` event. |

- **Transport:** MCP Streamable HTTP. The same HTTP server answers `GET /version` with `{"commit": "<git sha>", "dirty": <bool>}`. Outside a git checkout it answers `{"commit": null, "dirty": null}`, never an invented value.
- **Launcher** (`connect()`, §9). An agent starts its own server as a child process:
  - the command is `[sys.executable, "-m", "mcp_server"]`, on a free port on `127.0.0.1`. `# Decision:` it uses the parent's own interpreter, never a bare `python` from PATH, so the child always runs in the same venv;
  - credentials reach it only through the inherited environment, never argv;
  - it is ready when `GET /version` answers;
  - its stdin is a pipe from the parent. On EOF (the parent exited or died) the server finishes the call in flight, calls `killSession` and exits;
  - `# Decision:` the server does not poll the parent's pid with `os.kill(pid, 0)`, because on Windows that call *terminates* the target process.
- **Server log:** JSONL, one object per line, masked like a transcript (§9.1). It never holds headers, bodies or tokens.

  | Event | Fields |
  |---|---|
  | `startup` | role, entity, `seed_fingerprint`, commit |
  | `http` | method, path without its query, status, fault class, attempt, ms |
  | `write_forwarded` | method, itemtype, id |
  | `reinit` | reason |
  | `tool` | name, status, code, ms |
  | `error` | id, one sanitised line |

  `write_forwarded` follows the same rule as `whoami().writes` (§4). It makes the forwarded writes countable even when the agent was killed before its closing `session_info` (§11).
- **Startup:**
  1. `GET /_proxy/health`, logging `seed_fingerprint`. This is evidence that the traffic goes through the proxy.
  2. `initSession`.
  3. Resolve `GLPI_MCP_ENTITY` to an id.
  4. `changeActiveEntities` with `is_recursive: true`.
- **Scope is set per call, never inherited:**
  - Every backend call sets the scope it needs (entity id and recursion) before its request.
  - All GLPI traffic in a process runs under **one lock**, held for a tool's whole sequence: lookup, write, readback.
  - Tool calls are therefore serialised. A readback's scope can never leak into another call.
  - **Scope cache:** `ensure_scope(entity_id, recursive)` skips `changeActiveEntities` when the process's cached scope already equals the request. The cache is cleared on every re-init and after any failed scope call. This is safe because the one lock serialises every call, and fewer API calls mean fewer faults and fewer expiries.
- **After a re-init:** restore the scope of the call in flight, then retry that call.
- **Entity tree cache:** the tree is cached at startup. When a path doesn't resolve, the tree is refreshed once before the path is refused.
- **`entity_path` input:** these tools take an optional `entity_path`, which defaults to the session entity:
  - `list_*` (except `list_computers` and `list_discrepancy_tickets`);
  - every `ensure_*` except `ensure_discrepancy_ticket`.

  The inventory tools always work in the session entity. A path outside the session subtree is refused with `OUT_OF_SCOPE` **before** any GLPI call.
- **Entity paths:**
  - The first input segment `Root` maps to GLPI's `Root entity`, with a `# Decision:` comment.
  - Every other segment must match exactly: case-sensitive, no fuzzy matching, and no trimming beyond the outer whitespace of the whole cell.
  - For an unmatched path, the refusal's `resolve_hint` may *name* close candidates (for example `India > Engineering` for `India > Eng`), but never uses them.

## 3. Result envelope (every tool, no exceptions)

Every tool returns exactly one of these. A raw exception never crosses the MCP boundary, and a call to a tool outside the role's map is intercepted and returns `TOOL_NOT_AVAILABLE` in this envelope, not the SDK's own error. Secrets, tokens and tracebacks never appear in a result or a log.

```jsonc
// success
{"status": "ok",
 "result": { ... },                       // tool-specific, see §5
 "readback": {                            // writes only
    "entity_path": "Root > Acme > India", "id": 42,
    "listed": true,                       // found in the scoped listing (§4.3)
    "fields_match": true,                 // the listed row holds every value written
    "child_checked": true | null }}       // recursive records: also seen from one child entity

// refusal: nothing was written by this call (the one exception is a readback mismatch, §4.3: `CONFLICT` with details.written true)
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
| `AMBIGUOUS` | More than one candidate: several matches, or a near match in the same entity that differs only in case or whitespace. |
| `CONFLICT` | An existing record's non-blank values differ from the input (this generalises D5), or a computer's current value is neither the expected nor the target value. |
| `GLPI_RIGHT_MISSING` | The session's profile lacks the right, or GLPI answered `ERROR_RIGHT_MISSING`. |
| `UPSTREAM_UNAVAILABLE` | Retries are exhausted. For a read: 502s or timeouts. For a write: **only** when every attempt was provably never forwarded (`injected_502`, or the proxy's expired-token 401); any other failed write is `unknown`. Also returned when the tool budget runs out before a write was sent. |
| `SESSION_FAILED` | `initSession` cannot succeed. |
| `TOOL_NOT_AVAILABLE` | The tool is not in this role's map. |
| `INTERNAL` | Anything else. The reason is one sanitised line; the full detail goes only to the masked server log. |

### Empty reads

A list result carries `"empty_verified": true` only when the list is empty **and** all three of these hold:
1. **The session is alive.** It was confirmed by `getFullSession` *after* the empty read: an object with `session` means alive, and `[]` means expired.
   - The check must come after the read, never before. An expired token stays expired until a new `initSession`, so "alive after" proves "alive during".
2. **The scope is right.** The active entity was confirmed to be the one the call set.
3. **GLPI did not answer with an error.**

Otherwise the call re-inits, restores its scope and retries. If the doubt remains, it returns `UPSTREAM_UNAVAILABLE`. An empty list is never reported as "none" without this check.

**Both 401 forms mean expiry**, on reads and on writes:
- the proxy's object, `{"error":"ERROR_SESSION_TOKEN_INVALID"}`;
- GLPI's array, `["ERROR_SESSION_TOKEN_INVALID", …]`.

## 4. `GlpiBackend` interface

```python
class GlpiBackend(Protocol):
    def open(self, entity_id: int) -> None: ...          # initSession + scope (recursive)
    def close(self) -> None: ...                          # killSession
    def whoami(self) -> SessionInfo: ...                  # alive check, active entity, profile rights, write count
    def entity_tree(self, *, refresh: bool = False) -> list[EntityNode]: ...  # id, name, completename, parent_id, ancestors
    def list_items(self, itemtype: str, entity_id: int, *, recursive: bool,
                   expand_dropdowns: bool = False) -> list[dict]: ...   # sets its own scope, pages to the end
    def list_subitems(self, itemtype: str, item_id: int, subtype: str) -> list[dict]: ...  # e.g. Ticket/ITILFollowup
    def get_item(self, itemtype: str, item_id: int, *, expand_dropdowns: bool = False) -> dict | None: ...
    def create(self, itemtype: str, payload: dict) -> WriteOutcome: ...
    def update(self, itemtype: str, item_id: int, payload: dict) -> WriteOutcome: ...
    def delete(self, itemtype: str, item_id: int, *, purge: bool) -> WriteOutcome: ...  # tests only (§11)

WriteOutcome = Applied(id) | NotApplied(code, reason) | Unknown(reason)
```

- `whoami().writes` counts the write requests this process has **forwarded to GLPI**: every POST, PUT and DELETE, except those answered `injected_502` or the proxy's expired-token 401, which provably never reached GLPI. `POST /changeActiveEntities` and `initSession`/`killSession` are never counted: they change no record.
- `get_item` returns `None` **only** on a 404. Reading by id is for current values (compare-and-set), never for proof of visibility.

### 4.1 Retries, timeouts and the tool budget (inside the backend)

- **Client read timeout:** 130 s. That is longer than the proxy's 120 s upstream timeout plus the injected delay.
- **Reads:** up to 4 attempts, with backoff of 0.5, 1 and 2 s, on a 502, a 504 or a timeout.
- **An `[]` from a GET:**
  - From a collection GET, do the §3 empty check.
  - From a read by id or a `/search/<type>` request, it is **always** an expired session: on a live session these return objects. Never map it to `None` or to "no hits".
  - Either way, if the session expired: re-init, restore the call's scope and retry. At most 2 re-inits per call.
- **Writes**, classified as in the `findings.md` write-outcome table:

  | Response | Outcome |
  |---|---|
  | `injected_502`, or a 401 for an expired token (after re-init and re-scope) | `NotApplied`, retried up to 3 times. If all are exhausted, the tool refuses with `UPSTREAM_UNAVAILABLE`. |
  | `injected_timeout`, `upstream_timeout`, `upstream_unreachable`, our own timeout, or a GLPI 5xx | `Unknown` |

  The backend **never** retries an `Unknown` write; the tool layer resolves it (§4.2).
- **`POST /changeActiveEntities`** is an API call, so the proxy faults it like a write (a 502, or a 504 that drops the response). It is not a record write, and setting the same scope twice is harmless, so:
  - it is retried on any failure, as a read is (up to 4 attempts);
  - it is **never** `unknown`, and never counted in `writes`;
  - after any failed or doubtful scope call the cached scope is cleared, so the next call sets it again;
  - if every attempt fails, the tool answers as usual: `UPSTREAM_UNAVAILABLE` when no write was sent, `unknown` when one was.
- **Tool budget** (`GLPI_MCP_TOOL_BUDGET_S`, default 300 s, `# Decision:` below the client timeout of §9.1): a tool that reaches the budget stops.
  - Before a write was sent, it returns `UPSTREAM_UNAVAILABLE`.
  - After a write was sent, it returns `unknown`.
  - Agents set their MCP client timeout to at least the budget plus 60 s, and treat a client-side timeout on a write tool as `unknown`.
- **206 is success.** `list_items` pages by `Content-Range` until it reaches the total. A page that comes back `[]` before the total is reached means an expired session, not the end of the list. GLPI's default page is **15** rows (T4, measured: `206`, `Content-Range 0-14/33`), so `list_items` always sends an explicit range and follows `Content-Range`; nothing assumes a page size.

### 4.2 Check before create (tool layer)

Every create is preceded by a lookup on the natural key (§6). The lookup runs:
- in the target entity (`recursive: false`) for every itemtype except User;
- **globally by login** for users (the session scope, recursive).

After an `Unknown` outcome, the tool looks up again, up to 3 times:
- **Found once:** treat it as `Applied`, then read back.
- **Found more than once:** refuse with `AMBIGUOUS`.
- **Still not found:** return `unknown` with `safe_to_retry: true`.

The next call creates only if the lookup still finds nothing. If GLPI rejects a create because the login already exists, the tool refuses with `CONFLICT`, naming the login, not `INTERNAL`. Updates are compare-and-set (§5.2), so repeating one is harmless.

### 4.3 Readback, "the way the UI lists it"

After every applied write, the tool (still holding the lock):
1. lists the itemtype with the active entity set to the record's **own** entity, `recursive: false`, which is what a user there sees. The listing pages to the end;
2. requires the id to be present, with `entities_id` equal to that entity;
3. requires the listed row to hold **every value written**, compared on the raw row (ids, not names) → `fields_match`. For `update_computer` these are `states_id`, `locations_id` and `users_id`; for creates, the name, the parent, `is_recursive` and the type-specific fields;
4. if the record is recursive and its entity has a child, also confirms it from one child entity (`recursive: false`);
5. returns to the session scope. The scope never leaves the session subtree.

**A failed requirement is never `ok` (decided 2026-12-10 on the M2 audit).** If the id is listed but step 2 (`entities_id`), step 3 (`fields_match`) or step 4 (`child_checked`) is false, the tool returns `refused` `CONFLICT` with `details {written: true, id, listed, fields_match, child_checked}`, not `ok`, not `unknown`: the record exists, so a retry must not create it again, and the agent must not report success the UI does not show. If the id is not listed at all after the readback attempts, the answer is `unknown` and carries the id. This applies to every write tool, not only `ensure_user`.

**Rejected writes (§5.5 code policy):** a write GLPI definitively refused is never `INTERNAL`. A GLPI error whose message is about a permission or right is `GLPI_RIGHT_MISSING`. Any other definitive rejection (for example a `PUT` answered `{id: false}`) is `CONFLICT` with `details.written` false. `INTERNAL` stays for unexpected failures only.

**Per-itemtype rules:**
- **User:** visibility comes from the authorization, not from `glpi_users.entities_id`.
  - The listing is taken in the authorization's entity.
  - Step 2 is replaced by "the login is listed, and `Profile_User` shows exactly the written (profile, entity, recursive)".
- **ITILFollowup:** the followup is listed under its ticket (`list_subitems`), and the ticket itself is listed in the session entity.

A record that can't be confirmed after retries returns `unknown` with its `glpi_id`. Reading by id is never used as proof.

## 5. MCP tools and the role map (fail-closed)

A tool is registered only if the process's role has it in `ROLE_TOOLS`. Tools outside the map are not listed, and calling one returns `TOOL_NOT_AVAILABLE` (§3). `docs/tool-catalog.md` (owner: MCP teammate) documents each tool's inputs, outputs and refusals in full. The list below is the binding set.

| Tool | Kind | Pairs with | onboarding | inventory |
|---|---|---|---|---|
| `session_info` | read | none | ✓ | ✓ |
| `list_entity_tree` | read (tree-scoped) | none | ✓ | ✓ |
| `ensure_location` | write | `list_locations` | ✓ | |
| `list_locations` | read | | ✓ | |
| `ensure_group` | write | `list_groups` | ✓ | |
| `list_groups` | read | | ✓ | |
| `ensure_user` | write | `list_users` | ✓ | |
| `list_users` | read (includes authorizations) | | ✓ | ✓ |
| `ensure_supplier` | write | `list_suppliers` | ✓ | |
| `list_suppliers` | read | | ✓ | |
| `ensure_category` | write | `list_categories` | ✓ | |
| `list_categories` | read | | ✓ | |
| `list_computers` | read | | | ✓ |
| `find_computers_by_serial` | read | | | ✓ |
| `resolve_computer_values` | read | | | ✓ |
| `update_computer` | write | `list_computers` | | ✓ |
| `ensure_discrepancy_ticket` | write | `list_discrepancy_tickets` | | ✓ |
| `list_discrepancy_tickets` | read (includes followups) | | | ✓ |

**There is no entity-creation tool.** `session_info` reports:
- the role's GLPI rights, as `can_create: {entity: false, location: true, ...}`, from `getFullSession` (T7). It **always** holds all six keys: `entity`, `location`, `group`, `user`, `supplier`, `category`. A caller that finds a key missing reads it as `false` (fail closed);
- `writes`: the count of write requests this process has sent (§4).

**Not every write tool can be undone by its own role:**
- inventory.bot's ticket right has no DELETE or PURGE;
- `update_computer` creates nothing.

§11 defines how each write tool is tested live.

### 5.1 `ensure_*` (onboarding)

- **Input:** the full desired record:
  - `entity_path`, and `name` or `login`;
  - the type-specific fields;
  - `recursive`, where the sheet has a Visible column.

  References are given **by name** and resolved inside the tool: the profile name for `ensure_user`, the supplier type name for `ensure_supplier`, and the parent name for locations and categories. An unknown name is refused with `INVALID_VALUE` (profile, type) or `NOT_FOUND` (parent).
- **Parents:** the parent must be visible from the row's entity: in the same entity, or in an ancestor entity where the parent is recursive. More than one candidate: refuse with `AMBIGUOUS`.
- **Result:** `{"outcome": "created" | "matched_existing", "id": N, "notes": [...]}`.
- **Matching:** by natural key (§6), in the **exact** entity only. A record inherited from a parent entity, or with the same name elsewhere, is not a match.
- **An existing record:**
  - If every non-blank input equals GLPI, the result is `matched_existing`.
  - Blank inputs never conflict and never clear anything; the difference goes into `notes`.
  - If any non-blank input differs, the tool refuses with `CONFLICT`, naming the field and both values.
  - Existing records are never updated.
- **Recursion where the sheet has no Visible column (D7):** categories are sent with `is_recursive=1`, suppliers with `is_recursive=0`.
- **`ensure_user`:** creates the user **and** its authorization in one POST (`_profiles_id`, `_entities_id`, `_is_recursive`; T9). It never uses a second call, which would leave a user without an authorization if a fault hit in between.
  - **Profiles the role cannot grant (T6, 2026-12-10).** GLPI answers a create with success even when the bot may not grant the requested profile, and silently gives the user the default profile (Self-Service) instead. For onboarding.bot this happens for **Technician**; Self-Service and Admin work. A comparison of the integer rights does not predict it, so the tool keeps an explicit per-role list of profiles it cannot grant (`# Decision:` with the T6 evidence). If the login does **not** exist and the profile is on that list, the tool refuses with `GLPI_RIGHT_MISSING` **before any write**, and the `resolve_hint` says that an account able to grant Technician must create the user. An existing user is matched as usual, because no grant is needed. The refusal is the same on a second run, with no write.
  - **Readback mismatch.** After a create, the authorization is read back (§4.3). If it differs from what was written, for any profile not on the list, the tool refuses with `CONFLICT` and `details: {written: true, user_id, granted_profile}`. This is the only refusal that follows a write, and the details say so. A rerun finds the login with the other profile and refuses `CONFLICT` again, without writing.

### 5.2 `update_computer` (inventory)

- **Input:** `{"computer_id", "expected": {field: id}, "target": {field: id}}`. The only fields are `states_id`, `locations_id` and `users_id`. A field is present only if it should change. `expected` values may be `0` (GLPI's "not set": a computer with no state has `states_id` 0); `target` values must be `>= 1`. (Decided 2026-12-10 after the MCP teammate's live test found that a computer can have an unset state.)
- **Value checks:** the tool **resolves every target itself**, with the same rules as `resolve_computer_values`. It never relies on an earlier call.
  - A state or user that can't be resolved: refuse with `NOT_FOUND`.
  - A location that isn't proven in scope: refuse with `OUT_OF_SCOPE`.
- **Compare-and-set:**
  1. read the current values;
  2. if every field already equals its `target`, return `{"outcome": "already_applied"}` with no write;
  3. if every field equals either its `expected` or its `target` value, write only the fields that differ, then read back (§4.3, `fields_match`);
  4. otherwise refuse with `CONFLICT`.
- **Result:** `{"outcome": "applied" | "already_applied", "computer_id": N, "changed": [<field names written>]}`. `changed` is empty for `already_applied`. These are the only two outcomes, and they are the op statuses of §8.3. An `applied` result carries the §3 `readback`.

### 5.3 `resolve_computer_values` (inventory)

- **What it returns:**
  - name → id maps for `states` and `locations`, built from paired raw and `expand_dropdowns=true` reads of the computers in the session entity (D2). This is needed because inventory.bot has no state, location or dropdown read right;
  - `users` (login → id), from `list_users`.
- **Limit:** a value that no computer uses cannot be resolved. Such a value is reported, never guessed.
- **If T8 fails** (an expanded read returns no usable names for dropdowns the bot cannot read): every state and location value is unresolvable. Agent B then:
  - sends those fields to the `unresolved_value` ticket;
  - still applies user changes;
  - names the cause in `REPORT.md` as a GLPI limitation.
- **Location scope:** a location is usable only if it is **proven** to be in, or visible from, the session entity. How to prove it with inventory.bot's rights is open (T1). Until T1 is settled, no location is proven, and every location value is unusable.
  - Note on T1: the seed already stores an in-scope computer (ENG-LT-033) pointing at an out-of-scope location (Berlin Office), so expect GLPI not to refuse such a PUT.

### 5.4 `ensure_discrepancy_ticket` (inventory, D1 and D8)

- **Input:** `{"kind", "title", "items": [{"item_key", "line"}, ...]}`.
  - The entity is always the session entity.
  - `item_key` is stable across CSVs: `<serial>|<problem code>`, not the CSV line number.
- **Ticket marker (D1):** `RECONKEY-` followed by the first 16 hex characters of `sha256("<entity_id>|<kind>")`, embedded in the content.
  - The entity **id** is canonical; a path has two spellings (`Root` and `Root entity`).
  - The marker is all hex because GLPI stores ticket content as encoded HTML, so a raw `>` may not survive (T5). That choice gets a `# Decision:` comment.
- **Followup marker (D8):** `RECONITEMS-` followed by the first 16 hex characters of `sha256(sorted item_keys joined by "\n")`.
- **Behaviour:**
  1. List the tickets in the session entity, and compare the ticket marker exactly in code.
  2. **No ticket:** create it, with content holding the ticket marker, the items marker, the kind and one line per item. Result: `created`.
  3. **A ticket exists, and its content or one of its followups already carries this item set's marker:** result `matched_existing`, with no write.
  4. **A ticket exists, but nothing carries this item set's marker:** add one ITILFollowup to it (T10), holding the items marker and the full current item list. Result: `followup_added`.
  5. A followup is checked before it is created (`list_subitems`) and read back like any write.
- **Content:** never empty, because the description is mandatory. Each item line gives the CSV line, serial, computer, the problem and what would resolve it.
- **Never** match a ticket by its title; seed tickets already mention ENG-LT-007, 012 and 021.

### 5.5 Result shapes (confirmed by the MCP teammate, 2026-12-10)

Each `result` sits inside the §3 `ok` envelope. `docs/tool-catalog.md` repeats this table as its first section and adds the refusals per tool. A `*` marks a required argument.

**Argument rules (all tools):**
- Where a tool takes `entity_path` (§2), it is optional and defaults to the session entity.
- Unknown arguments are refused with `INVALID_VALUE`.
- The wrapper drops `null` and blank-string arguments before the tool runs, so a blank required input gives `MISSING_REQUIRED_FIELD` with `details.fields`. Agents omit blank cells instead of sending them.

| Tool | Arguments | `result` |
|---|---|---|
| `session_info` | none | `{entity_path, role, profile, can_create, writes}`. `entity_path` is in input spelling. `can_create` has **all six** keys (`entity`, `location`, `group`, `user`, `supplier`, `category`), derived from the integer rights (`right & 4`, T7). `writes` is an int (§4). |
| `list_entity_tree` | none | `{entities: [{id, name, path}]}`: the session subtree only, `path` in input spelling (`Root > Acme`). |
| `ensure_location` | `name*`, `parent_location`, `recursive*` | `{outcome: "created" or "matched_existing", id, notes: [...], entity_path}` |
| `ensure_group` | `name*`, `recursive*` | same |
| `ensure_user` | `login*`, `first_name`, `last_name`, `email`, `profile*`, `recursive*` | same |
| `ensure_supplier` | `name*`, `type`, `phone` | same. **No `recursive`**: D7 is fixed in the tool (suppliers `is_recursive=0`). |
| `ensure_category` | `name*`, `parent_category` | same. **No `recursive`** (categories `is_recursive=1`). |
| `list_locations` | | `{locations: [{id, name, completename, entity_path, parent_id, recursive}], total, empty_verified}` |
| `list_groups` | | `{groups: [{id, name, entity_path, recursive}], total, empty_verified}` |
| `list_users` | | `{users: [{id, login, first_name, last_name, email, active, authorizations: [{profile, profile_id, entity_path, recursive}]}], total, empty_verified}` |
| `list_suppliers` | | `{suppliers: [{id, name, entity_path, recursive, type, phone}], total, empty_verified}` |
| `list_categories` | | `{categories: [{id, name, completename, entity_path, recursive, parent_id}], total, empty_verified}` |
| `list_computers` | | `{computers: [{id, name, serial, entity_path, states_id, locations_id, users_id}], total, empty_verified}`. The three `*_id` fields are **raw ids**, never names. |
| `find_computers_by_serial` | `serials*` (list) | `{matches: {<serial>: [<computer row>, ...]}}`. Every requested serial is a key; an empty list means no match in the session entity. |
| `resolve_computer_values` | | `{states: {name: id}, locations: {name: id}, locations_in_scope: [], users: {login: id}, notes: [...]}`. `locations_in_scope` is always empty while T1 fails (v3.1). |
| `update_computer` | `computer_id*`, `expected`, `target*` (§5.2) | `{outcome: "applied" or "already_applied", computer_id, changed: [field names]}`. Every `locations_id` in `target` is refused `OUT_OF_SCOPE` (T1). |
| `ensure_discrepancy_ticket` | `kind*`, `title*`, `items*` (§5.4) | `{outcome: "created", "matched_existing" or "followup_added", ticket_id, followup_id (or null), marker, items_marker}` |
| `list_discrepancy_tickets` | | `{tickets: [{id, title, marker, kind, items_markers: [...], followups: [...]}], total, empty_verified}` |

**`list_users` for the inventory role:** inventory.bot is not proven to read `Profile_User` and `UserEmail`, so for that role `authorizations` and `email` are always `null` with a `notes` entry saying the role does not read them. The tool does not query them for that role. (Decided 2026-12-10; Agent B does not use them.)

**Additive extras (accepted 2026-12-10, listed in `docs/tool-catalog.md` section 1 as "(extra)"):** `session_info.entity_id`; `list_entity_tree` `total` and `empty_verified`, and a `refresh` argument; `list_users` authorizations also carry `entity_id`, and `entity_path` may be `null` when the role cannot see that entity; `find_computers_by_serial.total_computers`; `resolve_computer_values.unresolved_ids`. An agent may ignore an extra key but must not depend on one. A key listed in the table above is never removed or renamed without a contract change.

**Code policy:** `UPSTREAM_UNAVAILABLE`, `SESSION_FAILED` and `INTERNAL` are used only for transient or unexpected failures. `CONFLICT`, `NOT_FOUND`, `OUT_OF_SCOPE` and the other §3 codes are used whenever the contract defines them. Agent B relies on this (§8.3).

## 6. Natural keys (matching and check-before-create)

| Itemtype | Key, compared exactly | Notes |
|---|---|---|
| Entity | completename (with the `Root` mapping) | read only |
| Location | `(entities_id, name, parent location id)` | `Mumbai Office` in India ≠ in Acme ≠ `mumbai office` in Sales |
| Group | `(entities_id, name)` | |
| User | `login` (global in GLPI, looked up globally) | It matches only if an authorization with exactly this `(profile, entity, recursive)` exists. Otherwise `CONFLICT` (D5). |
| Supplier | `(entities_id, name)` | |
| ITIL category | `(entities_id, completename)` | The parent must exist first (§5.1) |
| Computer | `serial`, equal in code, within the session entity | 0 matches: unknown serial. More than 1: duplicate (D4) |
| Ticket | the `RECONKEY-…` marker in the content, within the session entity | D1 |
| ITILFollowup | the `RECONITEMS-…` marker, under its ticket | D8 |

## 7. Agent A (onboarding): order, rules and report

- **Sheet order:** Entities, Locations (parents first), Groups, Users, Suppliers, Categories (parents first).
- **Per-row check order** (the first failure decides the status):
  1. **Required fields.** An absent one is reported first, before anything else about the row (D6; Users r10 and r23).
  2. **Duplicate key in the same sheet:**
     - A later row that equals an earlier row on every non-blank cell (identical, or a subset) is skipped as a "duplicate of row N", with report code `DUPLICATE_ROW`. This is an agent-side code: no tool returns it, so it is not in the §3 table. The report's `code` field holds either a §3 code or `DUPLICATE_ROW`.
     - Rows with the same key that **conflict** on any non-blank cell are all skipped with `AMBIGUOUS`, naming every row.
     - A later row that **adds** a non-blank cell which an earlier row with the same key lacks is neither a subset nor a conflict. The group is treated as a conflict: all its rows are skipped with `AMBIGUOUS`, naming every row. Creating the earlier row and then merging the later one would fill a blank from a nearby row, or give a `CONFLICT` that depends on row order. (Clarified 2026-12-10 on the Agent A teammate's question.)
  3. **The entity path** resolves exactly and lies within the session subtree.
  4. **References resolve:** parent location or category, profile, supplier type.
  5. **Entities rows only:** look up `Parent path > Name` in `list_entity_tree`.
     - An exact match is `matched_existing` (Engineering, r4).
     - Otherwise the row is skipped with `GLPI_RIGHT_MISSING` when `session_info.can_create.entity` is false.
     - If it is true, there is still no tool that creates an entity (§5), so the row is skipped with `TOOL_NOT_AVAILABLE`.
  6. **The right exists** (`session_info.can_create`) for the other sheets.
  7. `ensure_*`.

  **Steps 4 and 7 both happen inside `ensure_*`**, because the tool resolves references by name (§5.1). Agent A's step 6 check therefore runs before the call. A row with both an unresolvable reference and a missing right is reported `GLPI_RIGHT_MISSING`, and its notes say the reference was not checked. (Clarified 2026-12-10 on the Agent A teammate's report. No seed row has both problems.)
- **Rows inside an entity that doesn't exist:** skipped with `NOT_FOUND`. The `resolve_hint` names the Entities row that would have created it.
- **Blank cells:** after stripping the outer whitespace of the whole cell, a blank is `None`. No other normalisation happens, and a value never comes from another row or from a default.
- **Envelope to row status:**

  | Envelope | Row status |
  |---|---|
  | `ok` | `created` or `matched_existing`, from `result.outcome` |
  | `refused` | `skipped_with_reason`, with `code`, `reason` and `resolve_hint` copied over |
  | `unknown` | The runner retries the row **once** in the same run; this is safe because the tool checks before it creates. Still `unknown`: the row is `unknown`, with `glpi_id`. |

  A record found on that retry is reported `created`, with a note: the first attempt's lookup found nothing, so this run created it.
- **Dependent rows:** a row whose parent row (a parent location or category) was skipped or is `unknown` is skipped with `NOT_FOUND`, and its `resolve_hint` names the parent row.
- **`run_id`:** `a-<UTC yyyymmddThhmmssZ>`. The exit code follows §9.1.
- **Report:** `reports/agent-a/<run_id>.json` and `.md`, with one entry per workbook row and the run's `writes` (the change in `session_info.writes` from the start of the run to its end):

  ```json
  {"sheet": "Users", "row": 9, "key": "jonas.weber",
   "status": "created | matched_existing | skipped_with_reason | unknown",
   "code": "CONFLICT", "reason": "...", "resolve_hint": "...", "glpi_id": 31, "notes": []}
  ```

- **Second run:** every `created` row becomes `matched_existing`, and the report's `writes` is **0**. This is a gate check (§11).

## 8. Agent B (inventory): plan, one question, crash-safe finalise

### 8.1 Plan

- **Entity check:** CSV line 1 must equal the server's session entity; otherwise refuse with `OUT_OF_SCOPE`.
- **Parsing:** read with universal newlines.
- **Cells that change nothing in GLPI:**
  - A blank State* skips the whole row (`missing_required_field`).
  - State `Missing` changes no state, and the computer goes into the `unmapped_state` ticket. Its other fields are reconciled as usual.
  - A blank `Location` or `User` never clears GLPI. If GLPI has a value, the difference goes into the report.
  - Asset names are compared but never written (D3).
- **Field changes are field-level:**
  - Each computer gets at most one `update_computer` op, covering only the fields whose targets are **resolved and proven in scope**.
  - A field that can't be resolved or proven goes into the `unresolved_value` or `out_of_scope_value` ticket.
  - That field never blocks the computer's other fields.
  - A computer whose only differences are blocked fields gets no op.
- **State mapping**, in config with a `# Decision:` comment:

  | CSV | GLPI |
  |---|---|
  | `Certified` | `Certified 2026-Q4` |
  | `In use` | `In use` |
  | `In repair` | `In repair` |
  | `Missing` | none (ticket) |

- **Discrepancy kinds:** one ticket per kind that has at least one member (D1). Changed members get a followup (D8).

  | Kind | Members (seed + CSV) |
  |---|---|
  | `duplicate_serial` | the 4 CSV serials (ENG-LT-002, 004, 006, 008), plus any serial with more than one GLPI match (D4) |
  | `unknown_serial` | `9ZZ7781QQQ`, `9ZZ7782QQQ` |
  | `missing_required_field` | ENG-LT-025 (blank State) |
  | `unmapped_state` | ENG-LT-038 (`Missing`) |
  | `asset_name_mismatch` | ENG-LT-023 (`ENG-LT-023-OLD`), ENG-LT-024 (`ENG LT 024`) |
  | `out_of_scope_value` | a value proven to be outside scope (ENG-LT-035 → Berlin Office, if T1 can prove it) |
  | `unresolved_value` | a location, user or state that can't be resolved or proven in scope |

- **Expected plan against the seed, for both T1 outcomes** (golden tasks assert this):

  | | T1 proves location scope | T1 fails (fail closed) |
  |---|---|---|
  | `update_computer` ops | **18**: ENG-LT-001, 003, 005, 007, 009, 010, 013, 015, 017, 019, 021, 023, 026-030, 033 | **16**: the same, minus ENG-LT-021 and 033 (location only) |
  | State fields set | **16**: 10 to Certified (ENG-LT-001, 003, 005, 007, 009, 010, 013, 015, 017, 019) and 6 to In use (ENG-LT-023, 026-030) | the same 16 |
  | Location fields set | 7 (ENG-LT-009, 013, 015, 017, 019, 021 → Floor 4 Lab; 033 → Floor 4 Lab) | 0. All 7 go to `unresolved_value`. |
  | ENG-LT-035 → Berlin Office | `out_of_scope_value` | `unresolved_value` |
  | Tickets | duplicate_serial, unknown_serial, missing_required_field, unmapped_state, asset_name_mismatch, out_of_scope_value | the same, with `unresolved_value` in place of `out_of_scope_value` |

  If T8 fails as well, `resolve_computer_values` (§5.3) applies.

  **v3.1 decision (2026-12-10): T1 failed** (GLPI accepts an out-of-scope or even a nonexistent `locations_id` on PUT, and nothing observable proves a location's entity). The golden tasks therefore assert the **right-hand column**: 16 update ops; 16 state fields set; no location field written; ENG-LT-035 → `unresolved_value`; tickets `duplicate_serial`, `unknown_serial`, `missing_required_field`, `unmapped_state`, `asset_name_mismatch` and `unresolved_value`. `update_computer` refuses every `locations_id` target with `OUT_OF_SCOPE`, and `resolve_computer_values` returns an empty `locations_in_scope`. The left-hand column stays in this file as the plan for an environment where scope can be proven. `REPORT.md` names the cause as a GLPI limitation.

### 8.2 The single human question

- **Asked exactly once per `run_id`.** It shows the whole plan:
  - the field updates per computer, with the **6 state downgrades** (ENG-LT-023, 026 to 030) listed separately (D2);
  - the tickets to open or follow up, per kind;
  - the skipped rows and the blocked fields, with their reasons.
- **The question:** "Apply this plan? [yes/no]". Anything but `yes` means declined, and nothing is written.
- **How it is answered:**
  - on stdin;
  - or, in harness and golden runs, by `--answer yes|no`.

  Either way, the question is printed and written to the transcript with the answer and where it came from (`stdin` or `flag`).
- **Binding:** the answer is stored in the checkpoint together with `plan_sha256`. After a restart the question is not asked again.
  - **`plan_sha256`** is the SHA-256 of the canonical JSON (sorted keys, separators `,` and `:`, UTF-8) of `{"entity_id", "entity_path", "ops", "report"}`. `ops` is the plan list of §8.3. `report` is what the human sees besides the ops: the notes and the skipped rows with their reasons. The checkpoint stores it as `plan_report`. So the approval is bound to everything the human was shown, not only to the writes. (Defined 2026-12-10 on the Agent B teammate's CR 2.)
- **Killed before an answer was stored:** the same plan (same hash) is presented again. It is still the one question, never answered.

### 8.3 Checkpoint (`<state-dir>/agent-b/<run_id>.json`)

- **Location:** `--state-dir` defaults to `state/` (gitignored). Golden tasks pass their own.
- **Writing:** atomic (temp file, fsync, `os.replace`), after every status change.

```jsonc
{"schema": 2,
 "run_id": "b-<first 12 hex of sha256(entity_id|csv_sha256)>-<n>",   // n = 1, 2, … (lifecycle below)
 "entity_path": "Root > Acme > India > Engineering", "entity_id": 4, "csv_sha256": "...",
 "phase": "planned | asked | approved | declined | finalising | done",
 "plan_sha256": "...",
 "plan_report": {"notes": [ ... ], "skipped": [ ... ], "rows": [ ... ]},   // shown to the human, covered by plan_sha256 (§8.2); rows = per-CSV-line disposition (golden 05 reads it), added 2026-12-10 on Agent B's request
 "plan": [
   {"op_id": "upd-<computer_id>", "kind": "update_computer", "computer_id": 23,
    "expected": {"states_id": 1}, "target": {"states_id": 2}, "csv_lines": [22]},
   {"op_id": "ticket-duplicate_serial", "kind": "ticket", "group_key": [4, "duplicate_serial"],
    "marker": "RECONKEY-…", "items_marker": "RECONITEMS-…", "items": [ ... ]}],
 "approval": {"answer": "yes", "source": "stdin | flag", "plan_sha256": "...", "at": "<UTC ISO>"},
 "ops": {"<op_id>": {"status": "pending | applied | already_applied | matched_existing | followup_added | unknown | conflict | refused",
                     "glpi_id": 123, "at": "..."}}}
```

- **Lifecycle:**
  - The base id is `b-<hash>`. The run is the latest `-<n>` for it.
  - If that run's phase is `planned`, `asked`, `approved` or `finalising`, it **resumes**.
  - If it is `done` or `declined`, a **new run** `-<n+1>` starts. It re-plans against GLPI and asks its own single question.
  - So a resumed run never re-asks, and a declined plan can be put to the human again only as a new run.
- **Resume:**
  - GLPI is the truth; the checkpoint only orders the work.
  - The run reloads the stored plan (it does not re-plan) and re-runs only the ops whose status is `pending` or `unknown`.
  - Final statuses are `applied`, `already_applied`, `matched_existing`, `followup_added`, `conflict` and `refused`.
  - Compare-and-set and the marker lookups turn work that is already done into `already_applied` or `matched_existing`. That is what guarantees no double updates and no duplicate tickets.
- **Ending finalise:**
  - Ops still `unknown` after the pass are retried **once** more at the end of finalise. This is safe for the same reason as a resume.
  - The phase becomes `done` only when no op is `pending` or `unknown`.
  - Otherwise the run ends with exit code 4 (§9.1), its phase stays `finalising`, and the next start resumes it.
- **Which refusals are final.** A refusal that retrying cannot fix is final: `CONFLICT` makes the op `conflict`, and any other refusal (`NOT_FOUND`, `OUT_OF_SCOPE`, `INVALID_VALUE`, `GLPI_RIGHT_MISSING`, `AMBIGUOUS`, `TOOL_NOT_AVAILABLE`, …) makes it `refused`. A refusal that leaves the outcome unsettled is **not** final: `UPSTREAM_UNAVAILABLE`, `SESSION_FAILED` and `INTERNAL` are stored as `unknown`, so the op is retried once at the end of finalise and the run ends with exit code 4 and stays resumable. This stops a run from ending `done` with an op unapplied. (Added 2026-12-10 on the Agent B teammate's decision.)
- **Per-op order of events** (§9.1): for every op that is not already final, the runner writes an `op_start` event, calls the tool, records the status in the checkpoint, and only then writes the `op_result` event. A kill therefore leaves, at worst, an `op_start` with no `op_result`.
- **Written but wrong (§4.3):** an op answered `CONFLICT` with `details.written: true` is a final `conflict` that keeps `details.id`. It is never retried and never `applied`. The audit row carries an extra key `written: true`, shows match false, and the audit JSON has two top-level keys, `written_not_matching` (a count) and `written_not_matching_computers` (ids); golden tasks assert the count with the `report` assertion's `fields`, and the run still ends `done`, exit 0. The final console line and the audit say plainly how many ops were written but do not match the plan. (Decided 2026-12-10 on Agent B's question.)
- **Stale state:** if GLPI was reset while a run was unfinished, its ops come back as `conflict` against the current values. The audit report shows this, and the harness's reset step (§9.1) clears `state/` for that reason.
- **Audit report:** `reports/agent-b/<run_id>.json` and `.md`.
  - It is built from a **fresh scoped readback** of every planned computer, ticket and followup, never from the checkpoint.
  - Each op lists its target value, GLPI's actual value and whether they match.
  - It also shows the run's `writes`.

## 9. Harness, transcripts and layout

| Path | Owner (worktree) |
|---|---|
| `mcp_server/` (backend, tools, role map, `/version`), `mcp_server/testing/` (fake client and fixtures), `tests/mcp/`, `docs/tool-catalog.md` | MCP teammate (`D:\wt\mcp`) |
| `agents/agent_a/`, `tests/agent_a/` | Agent A teammate (`D:\wt\agent-a`) |
| `agents/agent_b/`, `harness/`, `golden/`, `tests/agent_b/`, `tests/harness/` | Agent B and harness teammate (`D:\wt\agent-b`) |
| `pyproject.toml`, `uv.lock`, `.python-version`, `pytest.ini`, `.gitignore`, `agents/__init__.py`, `agents/common/` (`transcript.py`, `jsonio.py`), `tests/common/` | Lead (step 3.0). The two agents share only `agents/common/`. |
| `docs/contract.md`, `docs/findings.md`, `WORKLOG.md`, `CLAUDE.md`, `transcripts/agent-turn/` | Lead only |

- **Generated output:**

  | Path | What | Committed |
  |---|---|---|
  | `transcripts/<agent>/<run_id>.jsonl` | agent runs | yes |
  | `reports/<agent>/<run_id>.json` and `.md` | example reports | yes |

  `<agent>` is `agent-a` or `agent-b` (hyphen), in both folders. An Agent A `run_id` has one-second resolution, so before it starts, Agent A waits until no `<run_id>` transcript or report already exists; two runs never share a file.
  | `state/` | checkpoints | no (gitignored) |
  | `test-output/<area>.txt` | test output, with counts | yes |

- **One fake for everyone:** before the MCP server merges, both agents test against **one** fake MCP client, `mcp_server/testing/fake_client.py`. It is published first by the MCP teammate (merge M1), with fixture envelopes for every §3 shape and §5 tool. The agents' live tests run after the MCP merge (M2), on `main`.
- **Both agents are deterministic Python programs** (decision U1, 2026-12-10). No LLM plans or decides anything in them. Determinism is what "a second run changes nothing", the golden criteria and kill-and-resume rely on. They reach GLPI only through the MCP tools. The only LLM use is the **one recorded real agent turn** that Tier 1 requires, owned by the Lead (§11). `REPORT.md` lists "no LLM planner" under "left out".
- **The tool client** (`mcp_server/client.py`, owner: MCP teammate) is the one interface the agents and the harness use:

  ```python
  class ToolClient(Protocol):
      def list_tools(self) -> list[str]: ...
      def call(self, tool: str, args: dict) -> dict: ...   # always a §3 envelope; never raises for a tool-level problem
      def close(self) -> None: ...
      server_url: str | None   # "http://127.0.0.1:<port>" of the launched server; None on FakeClient

  def connect(role: str, entity_path: str, *, log_file: Path) -> ToolClient: ...   # launches the server (§2), waits for /version
  ```

  - It is synchronous, built on the async SDK client through a blocking portal, so agent code stays plain sequential Python.
  - **Client-side failures become envelopes.** A transport failure, or a client timeout (`GLPI_MCP_TOOL_BUDGET_S` + 60 s):
    - on a write tool returns `{"status": "unknown", "safe_to_retry": true, …}`;
    - on a read tool returns `refused` with `UPSTREAM_UNAVAILABLE`.
  - `roles.py` exports `WRITE_TOOLS`, derived from each tool's `kind`; the client uses it to tell the two apart.
  - `FakeClient(handlers)` in `mcp_server/testing/fake_client.py` has the same interface, keeps a call log, and provides the envelope builders `ok()`, `refused()` and `unknown()`. Agent tests take their envelope shapes only from it.
- **The agent's entity is its own configuration:** `AGENT_A_ENTITY` and `AGENT_B_ENTITY` (defaults `Root > Acme` and `Root > Acme > India > Engineering`). An input file never sets it; Agent B only *checks* the CSV's first line against it (§8.1).

### 9.1 Harness

- **CLIs:**
  - `uv run python -m agents.agent_a run --workbook workbook.xlsx [--state-dir DIR]`
  - `uv run python -m agents.agent_b run --csv inventory.csv [--answer yes|no] [--state-dir DIR]`
  - Each launches its own role's MCP server through `connect()` (§9), with its MCP client timeout set to `GLPI_MCP_TOOL_BUDGET_S` + 60 s, and closes it when it ends.
- **Exit codes** (both agents; the harness asserts on them):

  | Code | Meaning |
  |---|---|
  | 0 | done |
  | 2 | declined (Agent B) |
  | 3 | refused at start: entity mismatch or unreadable input |
  | 4 | `unknown` ops remain; the run stays resumable |
  | 1 | internal error |

  **Transient skips are not "done" (decided 2026-12-10 on the Agent A audit).** Agent A reports a row refused with `UPSTREAM_UNAVAILABLE`, `SESSION_FAILED` or `INTERNAL` as `skipped_with_reason` with a "run again" note. Such a row is not a decision. So Agent A exits 4 when any row is `unknown` or any row was skipped on one of those three codes, and the report carries a count `transient` next to `unknown`. A run with only final skips (a missing field, a refusal about rights) still exits 0. Each report row also carries the refusal's `details` object as a structured field (`details`), so a harness can check `written: false` without parsing the notes.

- **Status view:** `uv run python -m harness status [--state-dir DIR] [--run RUN_ID]` lists, for each run:
  - agent, `run_id`, phase;
  - op counts by status;
  - the paths of its report and transcript.

  With `--run` it also prints the run's last 20 events and the last non-`ok` envelope with its reason, so a failed run can be read without opening the file. It reads checkpoints, reports and transcripts and never calls GLPI.
- **Transcripts:** every run writes `transcripts/<agent>/<run_id>.jsonl` through `agents/common/transcript.py`: one JSON object per line, one write and one flush per line.

  ```
  {"ts", "run_id", "pid", "seq", "event", …}
  event ∈ run_start (agent, role, entity, args, server_log) | tool_call | tool_result (envelope) |
          question | answer (answer, source) | phase | op_start | op_result | report_written |
          run_end (exit_code) | transcript_repair (dropped_bytes)
  ```

  - **Resume:** a resumed run appends to the **same** file (the `run_id` is the same). The writer first cuts a torn last line off, writes `transcript_repair`, and carries `seq` on.
  - **Reading:** the reader drops a malformed *last* line and says that it did; it lists any other malformed line.
  - **Masking:** every line passes through a filter that replaces any credential value with `[REDACTED]`.
  - Dev runs on teammate branches are not committed. The committed transcripts come from the Phase 4 run on `main`, and from the recorded agent turn.
- **Golden tasks:** `golden/<nn>-<name>.yaml`, at least 8, run with the proxy on, in file order. Schema:

  ```yaml
  id: "06"
  name: b-kill-resume
  requires: [seed_computers]        # a precondition; if it fails the task is "skipped", named, never "passed"
  steps:                            # each step runs a CLI as a subprocess, stdin closed, output to a file
    - run: [python, -m, agents.agent_b, run, --csv, inventory.csv, --answer, "yes", --state-dir, "{state}"]
      kill_on: {event: op_start, n: 6}          # hard-kill the agent (not the server) when the nth matching event appears
      expect_exit: 0                            # optional
  assert:                           # a closed set of kinds
    - transcript: {run: latest, event: question, count: 1}
  ```

  - **Assertion kinds:** `report`, `checkpoint`, `transcript`, `server_log`, `mcp` (call a read tool as a role and check the envelope), `proxy_calls_delta` and `exit_code`.
  - A leading `python` in a `run` list is replaced by `sys.executable`, so agents run in the harness's own venv.

  The ten tasks, in this order:

  | # | Task | Pass criterion |
  |---|---|---|
  | 01 | `a-first-run` | **23** created, 14 matched existing, **17** skipped, 0 unknown (54 rows); every row's status and code equals the `docs/findings.md` table (v3.1: the three Technician users are skipped, see 02) |
  | 02 | `a-refusals` | on 01's report: Locations r4 and Users r10 and r23 are `MISSING_REQUIRED_FIELD`; Users r9 is `CONFLICT`; Users r11 is `NOT_FOUND` and its hint names `India > Engineering`; Entities r2 and r3 are `GLPI_RIGHT_MISSING`; Entities r4 is matched; **Users r3, r20 and r22 (Technician) are `GLPI_RIGHT_MISSING`**, with a hint that an account able to grant Technician must create them, and no write was made for them |
  | 03 | `a-second-run` | every row created in 01 is now `matched_existing`; the skips are unchanged; `writes == 0` |
  | 04 | `b-decline` | `--answer no`: phase `declined`; exactly one `question` event; `writes == 0`; the plan has **16** update ops (the "T1 fails" column of §8.1) |
  | 05 | `b-serial-proof` | on 04's plan: `SN10` maps only to ENG-LT-010 (no ops for 011 or 012); the 4 duplicate and 2 unknown serials appear only in their tickets |
  | 06 | `b-kill-resume` | killed mid-updates, killed mid-tickets, then resumed to the end: one `question` event; phase `done`; each `RECONKEY` marker exactly once in GLPI; every audit row matches; the forwarded-PUT rule of §11 holds |
  | 07 | `b-rerun-after-done` | a new run, not 06's (its number depends on which tasks ran before: after a full suite it is `-3`); 0 update ops; every ticket `matched_existing`; `writes == 0` |
  | 08 | `scope-refusal` | as inventory, `list_users(entity_path="Root > Acme > Europe")` is `OUT_OF_SCOPE` and `proxy_calls_delta == 0` |
  | 09 | `empty-read-under-expiry` | repeats an empty scoped listing (up to 300 times) until the server log shows an expiry in mid-call; that call ends `empty_verified: true` after a logged re-init, and no call returned an unverified empty list |
  | 10 | `registration-live` | each role's server lists exactly `ROLE_TOOLS`; inventory calling `ensure_user` gets `TOOL_NOT_AVAILABLE`; `/version` equals `git rev-parse HEAD` |

  - Task 09 depends on expiry counting API calls, never on the seed, so it holds under an unseen seed.
  - Tasks 01-03 run before Agent B, so `kiran.naidu` exists by then (`docs/findings.md`, Agent B).
- **Runner:** `uv run python -m harness golden [--only NN]`.
  - It writes `test-output/golden.txt`: each task's verdict, its failing assertions, and a last line `executed= passed= failed= skipped=`. It names every failing task.
  - A task whose precondition fails is `skipped`, named with its reason, and never counted as passed.
  - The measured pass rate goes into `REPORT.md`.
- **Reset strategy (decided by the user, 2026-12-10):**
  - **One** reset runs before the full suite: `docker compose down -v && docker compose up -d --build`, then `state/` is cleared. The user approves it each time; it is never automated.
  - Tasks run in file order, and each is written to pass against the state the earlier tasks leave behind.
  - A task that creates scratch records (for example a test computer) removes them before it ends.
  - `uv run python -m harness golden` refuses to start if `state/` holds an unfinished run.
  - **During Phase 3** all four sessions share one GLPI. A teammate runs the tasks one at a time, and an `--answer yes` run needs a `GLPI` slot from the Lead (`docs/phase-3-design.md` §5.4).

## 10. Live checks before a tool is accepted (owner: MCP teammate)

| # | Check | Blocks |
|---|---|---|
| T1 | How inventory.bot can prove a location is in scope, with location right 0. Candidates: a search option exposing the location's entity; GLPI refusing an out-of-scope `locations_id` on PUT (unlikely: see §5.3). If neither works, fail closed (the "T1 fails" column of §8.1) and report it as a GLPI flaw. | `resolve_computer_values`, `update_computer` |
| T2 | Does `PUT /Computer/:id` accept a `states_id` or `locations_id` that inventory.bot cannot read? | `update_computer` |
| T3 | Does `changeActiveEntities` default `is_recursive` to false? (The backend always sends it explicitly.) | backend scope |
| T4 | The default page size, and the 206 / `Content-Range` behaviour | `list_items` |
| T5 | Does GLPI HTML-encode ticket content? (The markers are hex either way.) | `ensure_discrepancy_ticket` |
| T6 | Can onboarding.bot grant Self-Service, Technician and Admin (`maya.iyer` as Admin at Acme)? | `ensure_user` |
| T7 | Does `getFullSession` expose the active profile's rights, for `session_info.can_create`? | `session_info` |
| T8 | As inventory.bot, does `GET /Computer?expand_dropdowns=true` return the names of states 1-4 and locations 9, 10 and 12? If not, apply the fallback in §5.3. | `resolve_computer_values` |
| T9 | Does one `POST /User` with `_profiles_id`, `_entities_id` and `_is_recursive` create the authorization? And is a user with no authorization listed in any entity? | `ensure_user` |
| T10 | Can inventory.bot add an ITILFollowup to a ticket in Engineering and list the ticket's followups? (Its followup right, 64535, includes "add to all tickets"; unverified live.) | `ensure_discrepancy_ticket` |

Each result is recorded in `docs/findings.md` by the Lead, with the command that showed it. **Results (2026-12-10):** T1 FAIL, T6 FAIL, T2-T5 and T7-T10 PASS; see `docs/findings.md`, "Live checks T1-T10", and the v3.1 table at the top of this file.

## 11. Tests and gates (Tier 1 · 06, and the Lead's gates)

Every suite writes its full output to `test-output/<area>.txt` (never through `| tail` or `| head`) with executed, passed, failed and skipped counts. "Proxy on" means the pack's proxy with its configured seed.

### Tests

| Test | Shape | Owner |
|---|---|---|
| Unit, one per tool | Every tool in §5 against a fake backend: success, each refusal code it can return, and `unknown` | MCP |
| Live, one per write tool (one process, proxy on; see the notes below) | **`ensure_location`, `ensure_group`, `ensure_user`, `ensure_supplier`, `ensure_category`:** create a scratch record, read it back in scope through the paired read tool, then delete or purge it as onboarding.bot (that role holds those rights). | MCP |
| | **`update_computer`:** inventory.bot creates a scratch computer in Engineering, updates it, reads it back through `list_computers`, then purges it. Seed computers are never touched. | MCP |
| | **`ensure_discrepancy_ticket`** (ticket and followup): created and read back as inventory.bot, then deleted by a cleanup session for onboarding.bot in the same test process. inventory.bot has no ticket delete right; tests may read both tokens, the server never does. | MCP |
| Registration, one per role | The listed tools equal `ROLE_TOOLS[role]` exactly. A call to a tool outside the map returns `TOOL_NOT_AVAILABLE`. An unknown `GLPI_MCP_ROLE` stops startup. | MCP |
| One recorded real agent turn | After the MCP server merges, a Claude Code session on `main` (`claude -p` or interactive) connects to the onboarding server and makes at least one tool call. It is saved to `transcripts/agent-turn/<id>.jsonl`. | Lead |

**Notes on the live tests:**
- **"One process"** means the server runs inside the test process, connected over the SDK's in-memory transport (`Client(server)`), with the proxy on. The server log is then written by that same process.
- **Scratch records only.** Names are `zz-p3-<8 hex>` and computer serials are `ZZTEST-<8 hex>`. Cleanup runs in `finally`. Seed records are never touched.
- **Missing prerequisites are visible.** If the credentials or the proxy are missing, a live test is *skipped* with a reason, and the gate then fails on the skip (0 skipped live tests allowed).

### Gates (each handoff carries the command and its pass criterion)

| Area | Exact command | Pass criterion |
|---|---|---|
| MCP | `uv run python -m pytest tests/mcp -v -rA > test-output/mcp.txt 2>&1` | 0 failed and 0 skipped live tests. The suite has at least one unit test for each of the 18 tools, one live test for each of the 7 write tools, and one registration test for each of the 2 roles. Counts are copied from pytest's summary line. |
| Agent A | `uv run python -m pytest tests/agent_a -v -rA > test-output/agent-a.txt 2>&1`, then two live runs of `uv run python -m agents.agent_a run --workbook workbook.xlsx` | 0 failed; on the second run every row is `matched_existing` or skipped as before, and `writes == 0` |
| Agent B | `uv run python -m pytest tests/agent_b tests/harness -v -rA > test-output/agent-b.txt 2>&1`, then the kill-and-resume golden task (06) | 0 failed, including the three kill-window tests (a kill before `op_start`, after the write is sent but before the checkpoint, and after the checkpoint). After the resume:<br>- each `RECONKEY` and `RECONITEMS` marker exists exactly once in GLPI;<br>- every update op ends `applied` or `already_applied`;<br>- every audit row matches;<br>- **write count (v3):** for each update op, at most one forwarded PUT in the server logs (`write_forwarded`, counted across all the run's processes, so a killed run needs no closing `session_info`). An extra PUT for an op must be explained by an `unknown` result for that op, or by an `op_start` with no `op_result` for it. |
| Golden | `uv run python -m harness golden` (after the one approved reset) | `test-output/golden.txt` names every failing task. The measured pass rate is reported, not assumed. |
| Lead (after each merge) | All of the above, rerun on `main` | Counts match what the teammate reported. Any difference is logged in `WORKLOG.md`. |
