# Tool catalog (Tier 1, GLPI MCP server)

Owner: MCP teammate. Source of truth for the shapes: `docs/contract.md` §5.5 (binding). This file repeats them, adds the refusals per tool, and names the GLPI flaw each tool compensates for. Where the code adds a key beyond §5.5, section 1 marks it **(extra)**. Extra keys are additive, and an agent that ignores them keeps working.

Tools come from `mcp_server/tools/*.py` (`SPECS`); the role map is `mcp_server/roles.py` (`ROLE_TOOLS`, fail closed: a tool missing from a role's map is not listed, and calling it returns `TOOL_NOT_AVAILABLE`). Every tool returns one of the three envelopes of §3, and nothing raises across the MCP boundary.

## 1. Result shapes (mirrors contract §5.5)

`*` = required. The wrapper drops `null` and blank-string arguments before the tool runs, validates the rest against the tool's schema (unknown argument → `INVALID_VALUE`), and reports a blank required input as `MISSING_REQUIRED_FIELD` with `details.fields`. Where a tool takes `entity_path` it is optional and defaults to the session entity; a path outside the session subtree is refused `OUT_OF_SCOPE` before any GLPI call.

Envelopes: `ok {status, result, readback?}` · `refused {code, reason, resolve_hint, details}` · `unknown {reason, glpi_id, safe_to_retry}`.

| Tool | Role | Arguments | `result` |
|---|---|---|---|
| `session_info` | both | none | `{entity_path, role, profile, can_create, writes}` + `entity_id` **(extra)**. `can_create` always has all six keys (`entity, location, group, user, supplier, category`; `right & 4`, T7). |
| `list_entity_tree` | both | `entity_path`, `refresh` **(extra)** | `{entities: [{id, name, path}]}` + `total` **(extra)**. Session subtree only, `path` in input spelling. A path outside the subtree is refused before `refresh` reloads anything. |
| `ensure_location` | onboarding | `entity_path`, `name*`, `parent_location`, `recursive*` | `{outcome: created \| matched_existing, id, notes, entity_path}` |
| `ensure_group` | onboarding | `entity_path`, `name*`, `recursive*` | same |
| `ensure_user` | onboarding | `entity_path`, `login*`, `first_name`, `last_name`, `email`, `profile*`, `recursive*` | same |
| `ensure_supplier` | onboarding | `entity_path`, `name*`, `type`, `phone` | same (no `recursive`: D7, suppliers are `is_recursive=0`) |
| `ensure_category` | onboarding | `entity_path`, `name*`, `parent_category` | same (no `recursive`: D7, categories are `is_recursive=1`) |
| `list_locations` | onboarding | `entity_path`, `subtree` **(extra)** | `{locations: [{id, name, completename, entity_path, parent_id, recursive}], total, empty_verified}` |
| `list_groups` | onboarding | `entity_path`, `subtree` **(extra)** | `{groups: [{id, name, entity_path, recursive}], total, empty_verified}` |
| `list_users` | both | `entity_path`, `subtree` **(extra)** | `{users: [{id, login, first_name, last_name, email, active, authorizations: [{profile, profile_id, entity_path, recursive}]}], total, empty_verified}`. Authorizations also carry `entity_id`, and `entity_id` and `entity_path` are `null` for an entity outside the session subtree **(extra)**. **For `inventory`, `email` and `authorizations` are always `null`**, with `notes: [...]` **(extra)** saying the role does not read them; `Profile_User`, `UserEmail` and `Profile` are not queried for that role. |
| `list_suppliers` | onboarding | `entity_path`, `subtree` **(extra)** | `{suppliers: [{id, name, entity_path, recursive, type, phone}], total, empty_verified}` |
| `list_categories` | onboarding | `entity_path`, `subtree` **(extra)** | `{categories: [{id, name, completename, entity_path, recursive, parent_id}], total, empty_verified}` |
| `list_computers` | inventory | none (session entity) | `{computers: [{id, name, serial, entity_path, states_id, locations_id, users_id}], total, empty_verified}`; raw ids |
| `find_computers_by_serial` | inventory | `serials*` (list of strings) | `{matches: {<serial>: [<computer row>]}}` + `total_computers` **(extra)**. Every requested serial is a key; `[]` = none. |
| `resolve_computer_values` | inventory | none | `{states: {name: id}, locations: {name: id}, locations_in_scope: [], users: {login: id}, notes}` + `unresolved_ids` **(extra)**. `locations_in_scope` is always `[]` (T1). |
| `update_computer` | inventory | `computer_id*`, `expected`, `target*` (fields `states_id`, `locations_id`, `users_id`) | `{outcome: applied \| already_applied, computer_id, changed: [field]}` |
| `ensure_discrepancy_ticket` | inventory | `kind*`, `title*`, `items*` `[{item_key*, line*}]` | `{outcome: created \| matched_existing \| followup_added, ticket_id, followup_id \| null, marker, items_marker}` |
| `list_discrepancy_tickets` | inventory | none | `{tickets: [{id, title, marker, kind, items_markers, followups: [{id, items_marker}]}], total, empty_verified}` |

`kind` is one of `duplicate_serial, unknown_serial, missing_required_field, unmapped_state, asset_name_mismatch, out_of_scope_value, unresolved_value`.

`readback` (on a write that changed something): `{entity_path, id, listed, fields_match, child_checked}`. It comes from listing the itemtype with the active entity set to the record's **own** entity, non-recursive, which is how the UI lists it; a read by id proves nothing about visibility. `child_checked` is `true`/`false` for a recursive record in an entity that has children (it is looked for from the first child entity), else `null`.

**A readback is never `ok` unless every requirement holds (contract §4.3).** `ok` carries a readback with `listed`, `fields_match` true and `child_checked` not false. If the id is listed but one of them is false, the answer is `refused` `CONFLICT` with `details {written: true, id, listed, fields_match, child_checked}` (the record exists: do not create it again). If the id is not listed at all after 3 attempts, or the listing itself fails after the write, the answer is `unknown` and carries the id in `glpi_id`.

**A rejected write is never `INTERNAL` (contract §4.3).** A GLPI message about a permission or right (T6: `ERROR_GLPI_ADD` "You don't have permission") is `GLPI_RIGHT_MISSING`. Any other definitive rejection (e.g. a `PUT` answered `{id: false}`) is `CONFLICT` with `details.written: false`. `INTERNAL` is only for unexpected failures with no GLPI answer behind them.

## 2. Rules that hold for every tool

- **Scope.** The session is started with its entity (`GLPI_MCP_ENTITY`). The tenant never comes from the prompt. A path is checked by string work only (no GLPI call) against the session subtree; a miss reloads the entity tree once, then refuses `NOT_FOUND` and names near candidates in `resolve_hint` (never used on the caller's behalf).
- **Check before create.** Every write first lists the natural key inside the exact entity; a found record is `matched_existing` (a differing value is `CONFLICT`, never an update); several matches or a case/whitespace near-match is `AMBIGUOUS`.
- **Lost write answers.** A `504 injected_timeout` on a write means GLPI committed it. The backend never retries a lost write; the tool looks the record up (up to 3 times). Found once → reported as applied (with a note); found more than once → `AMBIGUOUS`; not found → `unknown` with `safe_to_retry: true` (the retry checks first).
- **After a forwarded write, only `CONFLICT written: true` or `unknown`.** If a write left the process and anything later fails (readback error, tool budget), the answer is `unknown` and carries the id once it is known. The one refusal that follows a write is the failed-readback `CONFLICT` with `details.written: true`, for every write tool.
- **Credentials.** A server holds only the app token and its own role's API token. The launcher passes the child no other secret from its environment, and the log masks only those two values.
- **Empty reads.** `empty_verified: true` only after `getFullSession` (read after the empty answer) shows a live session with the right active entity. An expired session or a wrong scope is retried, never reported as "none".
- **Budget.** Every call has a 300 s budget (`GLPI_MCP_TOOL_BUDGET_S`). A budget that runs out before any write was sent is `UPSTREAM_UNAVAILABLE`; after one was sent it is `unknown`.
- **Process.** `GET /version` returns the git commit. One lock per process, so tool calls never interleave.

## 3. Tools

Refusal codes shown are the ones the tool can return itself; the wrapper's `MISSING_REQUIRED_FIELD`, `INVALID_VALUE` (schema), `TOOL_NOT_AVAILABLE` and `INTERNAL` apply to every tool and are not repeated. `UPSTREAM_UNAVAILABLE` / `SESSION_FAILED` appear only for transient failures.

### session_info (read, both roles)
Reports this session's entity, role, GLPI profile name, `can_create` and the write count.
- Refusals: `SESSION_FAILED` (the session is not alive after the backend's own re-init), `UPSTREAM_UNAVAILABLE`.
- **GLPI flaw compensated:** GLPI has no "what may I create" call and the REST API answers a missing right with a 403 only at write time. The tool derives `can_create` from the integer rights in `getFullSession`, so an agent can refuse a row before it tries it.

### list_entity_tree (read, both roles, tree-scoped)
The entities below `entity_path` (default: the session entity), in input spelling (`Root > Acme > India`).
- Refusals: `OUT_OF_SCOPE`, `NOT_FOUND`.
- **Flaw:** GLPI spells the root `Root entity` while inputs say `Root`; only the first segment is mapped, the rest must match exactly. `inventory.bot` cannot make "all entities" active, so the tree is read from its default scope instead.

### ensure_location / ensure_group / ensure_supplier / ensure_category (write, onboarding)
Create the record in `entity_path` if it is not there, else report it.

| Tool | Natural key | Specifics |
|---|---|---|
| `ensure_location` | (entity, name, parent) | `parent_location` must be visible from the entity (its own, or recursive in an ancestor). |
| `ensure_group` | (entity, name) | |
| `ensure_supplier` | (entity, name) | `type` resolved by name (`SupplierType`); `phone` → GLPI field `phonenumber`. A blank phone/type never clears GLPI's value; a note says what GLPI keeps. |
| `ensure_category` | (entity, completename) | The key is `Parent > Name`, so `Laptop` under two parents are two records. |

- Refusals: `OUT_OF_SCOPE`, `NOT_FOUND` (path, or parent not visible), `AMBIGUOUS` (duplicates, near match, several parents), `CONFLICT` (existing record differs, `details.field/existing/input`; or the failed readback above, `details.written: true`), `INVALID_VALUE` (unknown supplier type, with the valid names in `resolve_hint`), `GLPI_RIGHT_MISSING`, `UPSTREAM_UNAVAILABLE`.
- Readback: the entity's own listing; `fields_match` compares name, recursion flag and parent; `child_checked` for recursive records.
- Unit tests: `tests/mcp/unit/test_tools_onboarding.py`. Live: `test_write_tools_live.py::test_ensure_{location,group,supplier,category}_live`.
- **Flaws compensated:**
  - GLPI names are not unique, so a blind retry (or the lost-answer case) creates duplicates; the check-before-create plus lookup after a lost answer prevents that.
  - A list read by default returns the entity's **and inherited** recursive rows; a name that exists only in a parent entity is not a match here.
  - GLPI's text search is a substring match; names are compared for equality in code.
  - `changeActiveEntities` is non-recursive unless told otherwise (T3), so `is_recursive` is always sent.
  - A 206 partial page counted as success loses rows: listings follow `Content-Range` to the total (default page is 15, T4).

### ensure_user (write, onboarding)
Creates the user and its authorization in one `POST /User` (`_profiles_id`, `_entities_id`, `_is_recursive`), or reports the existing user.
- Natural key: the login (global in GLPI). A match requires an authorization with exactly (profile, entity, recursive); otherwise `CONFLICT` with `details.written: false` (existing users are never modified).
- Refusals: `OUT_OF_SCOPE`, `NOT_FOUND`, `INVALID_VALUE` (unknown profile name), `AMBIGUOUS` (near-match login, duplicates), `CONFLICT`, `GLPI_RIGHT_MISSING` (profile not grantable by this role, **before any write**; `details.written: false`; `resolve_hint`: "an account that can grant Technician must create this user"), `UPSTREAM_UNAVAILABLE`.
- Safety net: after the write, the authorization, the names and the email written are read back. A profile that differs from the request returns `CONFLICT` with `details {written: true, id, user_id, granted_profile, requested_profile, listed, fields_match, child_checked}`; a wrong stored name or email is the same `CONFLICT` with `fields_match: false`; a user not in the entity listing is `unknown` with the id.
- The ungrantable list is `UNGRANTABLE_PROFILES` in `tools/onboarding.py` (`onboarding`: `Technician`), from live check T6 (`test-output/live-checks.txt`).
- Tests: `test_tools_onboarding.py` (Technician makes zero write calls; the second run is identical with `writes == 0`; Self-Service and Admin create; safety net). Live: `test_ensure_user_live_self_service_and_technician_refusal`.
- **Flaws compensated:**
  - **Silent profile substitution (T6):** asking for Technician returns HTTP success and GLPI gives Self-Service. A rights comparison does not predict it, so there is an explicit list plus a readback.
  - One `POST /User` carries the authorization (T9), so there is no half-created user between two calls.
  - A user with no authorization is not listed under a narrow scope (T9), so the login is looked up under the session's recursive scope and not under the target entity.

### list_locations / list_groups / list_users / list_suppliers / list_categories (read, onboarding; `list_users` also inventory per contract)
The entity listing as the UI shows it (the entity's own rows plus recursive rows inherited from ancestors); `subtree: true` lists below it too.
- Refusals: `OUT_OF_SCOPE`, `NOT_FOUND`, `UPSTREAM_UNAVAILABLE`, `SESSION_FAILED`, `GLPI_RIGHT_MISSING` only where the role has no read right at all.
- `list_users` (onboarding): authorizations and emails come from one paged `Profile_User` and one `UserEmail` listing, not one request per user.
- `list_users` (inventory): `authorizations` and `email` are `null` and `notes` says why; those listings are not queried. Measured read-only on 2026-12-10: `inventory.bot` reads 13 of the 17 `Profile_User` rows that `onboarding.bot` sees for the same users, and cannot read `Profile`, so a partial list would look like a fact.
- **Flaws compensated:** a 200 `[]` after session expiry looks like "no rows" (verified empty, above); a 206 partial page; deleted rows are filtered; the same name in a parent entity is shown with its own `entity_path`.

### list_computers (read, inventory)
Computers in the session entity: not deleted, not templates, raw ids for state/location/user.
- Refusals: `UPSTREAM_UNAVAILABLE`, `SESSION_FAILED`.
- **Flaw:** the UI shows dropdown names but the update needs ids, and a read by id does not prove visibility; the listing is the proof.

### find_computers_by_serial (read, inventory)
Lists the entity's computers once and compares serials for **equality** in code.
- Refusals: `INVALID_VALUE` (empty list, non-string), `MISSING_REQUIRED_FIELD`.
- **Flaw:** GLPI's `contains` search matches substrings (`SN10` also finds `SN100`). A serial can match several records; the caller gets every one and must prove which, or skip.

### resolve_computer_values (read, inventory)
Name → id maps for states, locations and users, built from paired raw and `expand_dropdowns` reads of the entity's own computers, plus the user listing.
- Refusals: `UPSTREAM_UNAVAILABLE`, `SESSION_FAILED`.
- **Flaws:**
  - `inventory.bot` has no read right on `State` and `Location` (a 403 from the dropdown listing), yet the foreign key can be written (T2, T8). Names are therefore learned from values already in use; ids with no readable name are returned in `unresolved_ids`.
  - Two ids that share a name are never resolved to either: the name is left out of the map and a `notes` entry names the ids.
  - **`locations_in_scope` is always `[]` (T1):** GLPI stores any `locations_id` on a PUT (including a location of another entity or a nonexistent id), and the bot cannot prove one is in scope. Fail closed.

### update_computer (write, inventory)
Compare-and-set of `states_id`, `locations_id`, `users_id` on one computer of the session entity.
- Rules: only fields that differ are sent; `already_applied` when every target already holds; `CONFLICT` when a field is neither the expected nor the target value. **`expected` is required for every field whose current value differs from the target**: without it the current value is "neither", so the call is a `CONFLICT` and nothing is written. `expected` may hold `0` (unset); a target may not, and an empty `target` is `INVALID_VALUE`.
- Refusals: `NOT_FOUND` (computer not in the entity listing, state not resolvable, user not visible), `OUT_OF_SCOPE` (**every** `locations_id` target), `CONFLICT` (value moved, PUT answered false, or the failed readback), `GLPI_RIGHT_MISSING`, `UPSTREAM_UNAVAILABLE`.
- Lost answer: the computer is re-read up to 3 times; equal to the target → `applied`; otherwise `unknown` with `glpi_id` = the computer id (a retry is safe because it is compare-and-set).
- Readback: the entity listing; `fields_match` over the written fields.
- Tests: `test_tools_inventory.py`. Live: `test_update_computer_live` (a scratch computer; no seed computer is changed).
- **Flaws compensated:** the PUT accepts any foreign key (T1, T2) and returns success on a lost update; double-applying is prevented by comparing before writing.

### ensure_discrepancy_ticket (write, inventory)
One ticket per (session entity, kind), found by a marker in its content, never by title.
- Markers: `RECONKEY-<16 hex of sha256("<entity_id>|<kind>")>` (the ticket) and `RECONITEMS-<16 hex of sha256(sorted item_keys joined by "\n")>` (the item set). Hex only, so GLPI's HTML handling cannot alter them (T5).
- Behaviour: no ticket with the key → create it (content holds both markers, the kind, one line per item). Ticket exists and its content or a followup holds the same items marker → `matched_existing`. Otherwise → one `ITILFollowup` with the full current list (`followup_added`, D8).
- Refusals: `INVALID_VALUE` (kind, duplicate `item_key`, empty items), `AMBIGUOUS` (several tickets with the marker), `GLPI_RIGHT_MISSING`, `UPSTREAM_UNAVAILABLE`.
- Readback: the entity's ticket listing (`fields_match` on title and marker for a new ticket); a followup is read from `GET /Ticket/{id}/ITILFollowup`.
- Tests: `test_tools_inventory.py` (seed tickets that mention serials are never matched; lost answers for ticket and followup). Live: `test_ensure_discrepancy_ticket_live` (skips only if all seven kinds already have a ticket in Engineering). `inventory.bot` cannot delete tickets, so the live test purges through `onboarding.bot`.
- **Flaws compensated:** ticket titles are free text and the seed already mentions `ENG-LT-007/012/021`; a lost 504 on the create would otherwise make a second ticket on retry; new items go in a followup (D8) so the first ticket is never rewritten.

### list_discrepancy_tickets (read, inventory)
Tickets in the session entity that carry a `RECONKEY-` marker, with kind (`null` if the marker matches none of the seven kinds), item markers and followups. The seed's own tickets are never listed.
- `empty_verified`: true if the entity listing was empty and verified. A listing that returned rows (none of them ours) counts as its own proof.
- Refusals: `UPSTREAM_UNAVAILABLE`, `SESSION_FAILED`.

## 4. GLPI flaws, one table (where each is handled)

| Flaw | Evidence | Handled in |
|---|---|---|
| `200 []` on an expired session | proxy README | verified empty reads (`legacy_rest._confirm_empty`), re-init |
| 206 partial pages (default 15) | T4 | paging by `Content-Range` |
| `changeActiveEntities` is non-recursive by default | T3 | `is_recursive` always sent; scope per call |
| Lost write answer = committed | proxy README | `Unknown`, lookup before any retry |
| Non-unique names | seed | natural keys per entity, near-match `AMBIGUOUS` |
| Substring search | GLPI search | equality in code |
| Recursive rows inherited into lists | GLPI | `entity_path` per row; own-entity match for ensure |
| Silent profile substitution | T6 | explicit ungrantable list + readback |
| PUT stores any `locations_id` | T1, T2 | location targets refused, `locations_in_scope: []` |
| Dropdown right missing yet FK writable | T2, T8 | names from values in use, `unresolved_ids` |
| Titles are free text (the seed mentions serials); content is stored unchanged | T5 | hex markers in content, never the title |
| Followup route for a role without ticket edit | T10 | `POST /ITILFollowup` |

## 5. Refusal codes per tool (what the code does today)

Every tool can also return, from the wrapper and the backend, whatever its inputs and GLPI cause: `MISSING_REQUIRED_FIELD` (blank or missing required input, `details.fields`), `INVALID_VALUE` (schema: type, enum, unknown argument), `TOOL_NOT_AVAILABLE` (not in the role's map), `UPSTREAM_UNAVAILABLE` (4 read attempts used up, session expired again after 2 re-inits, or the 300 s budget ran out before a write was sent), `SESSION_FAILED` (initSession failed), `GLPI_RIGHT_MISSING` (a read or write GLPI answers with `ERROR_RIGHT_MISSING`), and `INTERNAL` (an unexpected exception, or a GLPI read error with a code the backend does not know). Those are **not** repeated below. The table lists the codes a tool raises itself or through its helpers, with the situation. `unknown` is listed where the tool can return it. A write tool never returns a refusal other than `CONFLICT written: true` after a forwarded write (section 2).

| Tool | Code | When |
|---|---|---|
| `session_info` | `SESSION_FAILED` | `getFullSession` shows the session is not alive after the backend's re-init. |
| `list_entity_tree` | `OUT_OF_SCOPE` | `entity_path` is not below the session entity (no GLPI call). |
| | `NOT_FOUND` | the path is in scope but no such entity, even after one tree refresh; `resolve_hint` names near candidates. |
| `ensure_location` | `OUT_OF_SCOPE`, `NOT_FOUND` | as `list_entity_tree`, for `entity_path`. |
| | `NOT_FOUND` | `parent_location` is not visible from the entity (its own, or recursive in an ancestor). |
| | `AMBIGUOUS` | several records match (name and parent); a name differing only in case or whitespace; several visible parents; after a lost answer, several matches. |
| | `CONFLICT` | the existing record differs (`details.field/existing/input`); GLPI says it already exists; a definitive GLPI rejection (`written: false`); the failed readback (`written: true`). |
| | `unknown` | a lost answer with no match after 3 lookups (`safe_to_retry`); an id not in the scoped listing; a failing readback listing. |
| `ensure_group` | same as `ensure_location`, without the parent codes | |
| `ensure_supplier` | same as `ensure_group` | |
| | `INVALID_VALUE` | `type` is not a supplier type GLPI knows; `resolve_hint` lists the valid names. |
| `ensure_category` | same as `ensure_location` | `parent_category` plays the part of `parent_location`; the key is the full name `Parent > Name`. |
| `ensure_user` | `OUT_OF_SCOPE`, `NOT_FOUND` | as `list_entity_tree`, for `entity_path`. |
| | `INVALID_VALUE` | `profile` is not a profile name GLPI knows. |
| | `AMBIGUOUS` | several users with the login; a login differing only in case or whitespace; after a lost answer, several. |
| | `GLPI_RIGHT_MISSING` | the user does not exist and the profile is on the role's ungrantable list (`Technician` for onboarding): refused **before** any write, `details.written: false`. |
| | `CONFLICT` | the login exists with another (profile, entity, recursive), or another name or email (`written: false`); a definitive GLPI rejection (`written: false`); the failed readback or a substituted profile (`written: true`, `granted_profile`, `requested_profile`). |
| | `unknown` | as `ensure_location`; also when the authorization or email cannot be read back. |
| `list_locations`, `list_groups`, `list_suppliers`, `list_categories`, `list_users` | `OUT_OF_SCOPE`, `NOT_FOUND` | as `list_entity_tree`, for `entity_path`. Nothing else is raised by the tool itself; an empty list is returned only after verification, otherwise `UPSTREAM_UNAVAILABLE`. |
| `list_computers` | none of its own | session entity only, no argument. |
| `find_computers_by_serial` | none of its own | only the wrapper's `MISSING_REQUIRED_FIELD` / `INVALID_VALUE`. |
| `resolve_computer_values` | none of its own | |
| `update_computer` | `NOT_FOUND` | the computer is not in the session entity's listing; `states_id` is not one any computer there uses (two ids sharing a name count as not resolvable); `users_id` is not visible in the entity. |
| | `OUT_OF_SCOPE` | any `locations_id` in `target` (T1). |
| | `CONFLICT` | a field is neither the expected nor the target value (also when `expected` is missing for a differing field); a definitive GLPI rejection, including a `PUT` answered false (`written: false`); the failed readback (`written: true`). |
| | `unknown` | a lost answer whose fields do not hold the target after 3 re-reads (`glpi_id` = the computer); the computer is not in the scoped listing after the write. |
| `ensure_discrepancy_ticket` | `INVALID_VALUE` | `kind` not one of the 7; a repeated `item_key`; (schema) empty `items`. |
| | `AMBIGUOUS` | several tickets carry the `RECONKEY` marker, also after a lost answer. |
| | `CONFLICT` | a definitive GLPI rejection (`written: false`); the failed readback of the ticket or its followup (`written: true`). |
| | `unknown` | a lost create or followup answer with nothing found after 3 lookups; the ticket or followup is not listed after the write. |
| `list_discrepancy_tickets` | none of its own | |

Most rows have a test in `tests/mcp/unit/` (`test_tools_onboarding.py`, `test_tools_inventory.py`, `test_readback_and_rejections.py`). Not every combination is tested (for example a lost answer with several matches for every ensure tool); the table states what the code does, taken from reading it, not from a test per cell.
