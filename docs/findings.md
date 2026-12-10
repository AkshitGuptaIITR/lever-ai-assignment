# Phase 2 findings: inputs, seed, APIs, proxy

Facts that every area (MCP server, Agent A, Agent B) builds on.

**Sources:**
- two read-only `glpi-explorer` runs on 2026-12-10;
- checks of the seed dump;
- live checks by the user;
- a review of an earlier version of this file, whose fixes are all applied here. The review file itself was never committed.

**Unverified** marks claims taken from GLPI source or documentation that were not exercised live.

## Decisions (made by the user, locked 2026-12-10)

These are binding on every area. `docs/contract.md` turns them into interfaces. D8, Stack and Golden reset were added the same day, while resolving `review/contract-review.md`.

| # | Decision |
|---|---|
| API | Legacy `/apirest.php` only, behind a backend interface so `/api.php` can be added later. |
| Blanks | A blank workbook cell never clears a GLPI value. The row is "matched existing", and the report notes the difference. |
| Entities | `onboarding.bot` cannot create entities (verified live by the user). |
| D1 | One ticket per discrepancy group, keyed by `(entity_path, kind)`. The key is embedded in the ticket and looked up **in GLPI, in scope**, before creating (not only in local state), so a kill or a lost 504 response never duplicates a ticket. |
| D2 | State is a reconciled field. CSV `Certified` → `Certified 2026-Q4`. ENG-LT-023 and ENG-LT-026 to 030 move `Certified 2026-Q4` → `In use`, and those 6 downgrades are shown in the single human check. A blank State* and State `Missing` are skipped; ENG-LT-038 goes into a ticket. `states_id` is resolved through `Computer?expand_dropdowns=true`, because inventory.bot has state right 0. |
| D3 | Asset-name mismatches (`ENG-LT-023-OLD`, `ENG LT 024`) are reported in a discrepancy ticket. Never rename. |
| D4 | All 4 duplicate CSV serials, and any serial that matches more than one GLPI computer, are skipped and listed in the `duplicate_serial` ticket. |
| D5 | `jonas.weber` (Users r9) is skipped with reason: profile conflict (GLPI Self-Service vs workbook Technician at Berlin), which is what would resolve it. |
| D6 | Hyderabad Hub (Locations r4) is skipped first for the missing required Visible* (not matched existing), with a note that id 5 exists in India. |
| D7 | Sheets without a Visible column copy the seed's convention: Categories `is_recursive=1`, Suppliers `is_recursive=0`, with a `# Decision:` comment. |
| D8 | Extends D1. If a discrepancy ticket already exists but its items differ from the current plan, add **one** followup to it with the current item list, keyed by a hash of the item set, so a rerun or restart never adds it twice. Never match a stale ticket silently. |
| Stack | Python 3.11 with the official `mcp` SDK. |
| Golden reset | One `docker compose down -v` reset, approved by the user, runs before the full golden suite; it is never automated. Tasks run in order against the state the earlier tasks leave, and each task removes the scratch records it creates. |

## Seed (`seed/10-glpi-seed.sql.gz`)

### Entity tree

| id | Name | Parent |
|---|---|---|
| 0 | Root entity | none |
| 1 | Acme | 0 |
| 2 | India | 1 |
| 3 | Sales | 2 |
| 4 | Engineering | 2 |
| 5 | Europe | 1 |
| 6 | Berlin | 5 |

GLPI's `completename` begins `Root entity > …`, while the inputs write `Root > …`. Map only the first segment, with a `# Decision:` comment. Match every other segment exactly. No fuzzy matching, or `India > Eng` would resolve.

### Computers

There are 40 (ids 1-40, `ENG-LT-001` to `ENG-LT-040`), all in entity 4, none deleted, no templates, no duplicate serials.
- **Serial prefixes:** `SN10` (ENG-LT-010), `SN100` (ENG-LT-011) and `SN1001` (ENG-LT-012) are different machines.
- **ENG-LT-033:** location **Berlin Office (id 12)**, so an in-scope computer points at an out-of-scope location.
- **ENG-LT-038:** state **Retired** (id 4).

### States

| id | Name |
|---|---|
| 1 | `Certified 2026-Q4` |
| 2 | `In use` |
| 3 | `In repair` |
| 4 | `Retired` |

There is no "Missing" state.

### Locations (all 12)

| id | Name | Entity | Recursive |
|---|---|---|---|
| 1 | Mumbai Office | Acme | yes |
| 2 | Pune Lab | Acme | no |
| 3 | Bengaluru HQ | Acme | yes |
| 4 | Mumbai Office | India | yes |
| 5 | Hyderabad Hub | India | yes |
| 6 | Chennai Lab | India | yes |
| 7 | `mumbai office` (lower case) | Sales | no |
| 8 | Delhi Sales Office | Sales | no |
| 9 | Floor 3 Lab | Engineering | no |
| 10 | Floor 4 Lab | Engineering | no |
| 11 | Amsterdam Warehouse | Europe | yes |
| 12 | Berlin Office | Berlin | no |

### ITIL categories

All are in Acme and recursive.

| id | Full name |
|---|---|
| 1 | Hardware |
| 2 | Hardware > Laptop |
| 3 | Hardware > Peripherals |
| 4 | Software |
| 5 | Software > Licensing |
| 6 | Software > Access request |
| 7 | Network |
| 8 | Facilities |
| 9 | Onboarding |
| 10 | Offboarding |

### Suppliers

None is recursive.

| id | Name | Entity | Phone |
|---|---|---|---|
| 1 | Dell India Pvt Ltd | Acme | +91 80 4000 1000 |
| 2 | Lenovo Enterprise Services | Acme | +91 80 4000 2000 |
| 3 | Ingram Micro | Acme | |
| 4 | Redington Distribution | India | +91 44 4224 3353 |
| 5 | Cloud Nine Networks | India | |
| 6 | Bechtle AG | Europe | +49 7132 981 0 |

**Supplier types:**

| id | Name |
|---|---|
| 1 | Hardware |
| 2 | Distributor |
| 3 | Network |
| 4 | IT services |

All three workbook values (Hardware, Network, IT services) match a type by exact name.

### Groups (all 8)

| id | Name | Entity | Note |
|---|---|---|---|
| 1 | IT Operations | Acme | |
| 2 | Facilities | Acme | |
| 3 | India Helpdesk | India | |
| 4 | Procurement India | India | |
| 5 | Platform Team | Engineering | non-recursive |
| 6 | QA Team | Engineering | non-recursive |
| 7 | Support | Europe | |
| 8 | Europe Admins | Europe | |

### Users

There are 33 rows in total:

| Kind | ids | Who |
|---|---|---|
| GLPI built-ins | 2-6 | `glpi`, `post-only`, `tech`, `normal`, `glpi-system` |
| People | 7-32 | 26 people |
| Bots | 33-34 | `onboarding.bot`, `inventory.bot` |

- `ravi.thomas` (id 29) is **inactive** and assigned to ENG-LT-034, which has no CSV row.
- `kiran.naidu` is not in the seed, **but Users r19 of the workbook creates it** in Engineering. Whether it exists therefore depends on whether Agent A has run (see Agent B).

### Tickets

There are 15 tickets, 8 of them in Engineering. Tickets #1, #2 and #6 have ENG-LT-007, ENG-LT-012 and ENG-LT-021 in their titles, so never detect "a ticket we opened" by title.

The default ticket template (Root, recursive) makes the description (field 21) mandatory.

## API accounts and rights (legacy API)

| Bot | Profile | Granted on | Can see |
|---|---|---|---|
| `onboarding.bot` | 9 "Onboarding admin" | Root (0), recursive | all 7 entities |
| `inventory.bot` | 10 "Inventory technician" | Engineering (4), recursive | entity 4 only |

**Rights from `glpi_profilerights`** (bitmask: 1 read, 2 update, 4 create, 8 delete, 16 purge):

| Right | onboarding.bot (profile 9) | inventory.bot (profile 10) |
|---|---|---|
| `entity` | 33 (read) | 33 (read) |
| `location` | 23 | **0** |
| `state` | 23 | **0** |
| `itilcategory` | 23 | **0** |
| `dropdown` | 23 | **0** |
| `computer` | 3967 | 3967 (includes update) |
| `ticket` | 523295 | 429063 (includes create and read-all) |
| `user` | 7199 | 1055 (includes read) |
| `group` | 119 | 1 (read) |
| `profile` | 1 (read) | 0 |
| `contact_enterprise` (suppliers) | 127 | 96 (no read) |

Profile 9's rights are the same as the built-in Admin profile (3).

**What this means:**
- **`onboarding.bot` cannot create entities.** The user confirmed this live.
- **`inventory.bot` cannot read Locations, States, ITIL categories or dropdowns.** `GET /Location` returns 403 `ERROR_RIGHT_MISSING`; that was checked live. Resolving `Certified` → `states_id` 1 or `Floor 4 Lab` → `locations_id` 10 through those endpoints will fail.
  - **Proposed:** build the name-to-id map from paired raw and `expand_dropdowns` reads of the computers in the entity. That covers only values some computer already uses (states 1-4; locations 9, 10, 12). Refuse anything unresolved, and name it.
  - **Unverified, check live:**
    1. Does `PUT /Computer/:id` as inventory.bot accept a `states_id` or `locations_id` the bot cannot read?
    2. What does `expand_dropdowns` return for ENG-LT-033's out-of-scope location?
- **Checked live (T6, 2026-12-10), and the guess was half wrong:** `onboarding.bot` can give new users Self-Service (1) and Admin (3) (so `maya.iyer` as Admin at Acme works), but **not Technician (6)**. GLPI answers success and silently gives Self-Service. The rights comparison ("bitwise subsets of profile 9") did not predict it. See "Live checks T1-T10" below.

## Live checks T1-T10 (2026-12-10)

Run by the MCP teammate on branch `feat/mcp-server` @ `b7c5c98`, and rerun by the Lead from a clean clone of that commit on the default seed (proxy seed fingerprint `4c388ec9`). Both runs use the same command and give the same ten verdicts; every scratch record was removed afterwards.

```
uv run python -m mcp_server.live_checks --all > test-output/live-checks.txt 2>&1        (teammate, committed on the branch)
uv run python -m mcp_server.live_checks --all > live.txt 2>&1                           (Lead; saved as test-output/live-checks-lead-rerun.txt)
```

| # | Verdict | What was observed |
|---|---|---|
| T1 | **FAIL** | inventory.bot cannot prove a location is in scope. `GET /Location` and `GET /Location/12` return 403. `PUT locations_id` is stored as sent for 10 (in scope), 12 (Berlin Office, out of scope) and 99999 (nonexistent). The search options expose the computer's own entity (option 80) and the location name (option 3), but nothing exposes the location's entity. **Fail closed:** contract §8.1 picks the "T1 fails" column. A GLPI flaw for `REPORT.md`. |
| T2 | PASS | inventory.bot can write `states_id` and `locations_id` ids it cannot read. |
| T3 | PASS | `changeActiveEntities` without `is_recursive` gives a **non-recursive** scope. The backend always sends it explicitly. |
| T4 | PASS | The default page is **15** rows, not 50 (`206`, `Content-Range 0-14/33`); `range=0-99` returns everything. Paging follows `Content-Range`. |
| T5 | PASS | Ticket content is stored and listed unchanged (no HTML encoding). The markers are hex anyway. |
| T6 | **FAIL** | onboarding.bot **cannot grant Technician**. One `POST /User` with `_profiles_id`, `_entities_id`, `_is_recursive` grants Self-Service and Admin. For Technician (profile 6) GLPI answers **success** and **silently** gives the user the default profile (Self-Service, profile 1) at the requested entity. A separate `POST /Profile_User` for profile 6 is refused (`ERROR_GLPI_ADD`, "You don't have permission"). Comparing the integer rights does not predict this: profile 6's rights are a bit-subset of the bot's profile 9. Only a readback shows it. A GLPI flaw for `REPORT.md`. |
| T7 | PASS | `getFullSession` exposes the integer rights, so `can_create` derives from `right & 4`: onboarding `{entity: false, location, group, user, supplier, category: true}`; inventory `{entity, location, group, supplier, category: false, user: true}`. inventory.bot's user right (1055) includes CREATE, although no inventory tool creates users. |
| T8 | PASS | As inventory.bot, `expand_dropdowns` returns names for states 1-4 (Certified 2026-Q4, In use, In repair, Retired) and locations 9, 10 and 12 (Floor 3 Lab, Floor 4 Lab, Berlin Office). |
| T9 | PASS | One `POST /User` with `_profiles_id`, `_entities_id`, `_is_recursive` creates the authorization. A user with no authorization is listed under Root (recursive) but **not** under Acme or Engineering. |
| T10 | PASS | inventory.bot can `POST /ITILFollowup` (`itemtype: Ticket`, `items_id`, `content`) and list it under `GET /Ticket/{id}/ITILFollowup`. |

**Handling of T6 (Lead decision, 2026-12-10; the user may overrule it).** The workbook's Users sheet has 5 Technician rows (r3, r9, r13, r20, r22). `ensure_user` keeps an explicit per-role list of profiles it cannot grant, and for a login that does not exist it refuses a Technician create with `GLPI_RIGHT_MISSING` **before any write**. A readback mismatch for any other profile is `CONFLICT` with `details.written: true`. Why not "create, read back, then refuse" (the first idea): the refusal would leave a user with the wrong profile behind, which contradicts "a refusal writes nothing" (contract §3). Effect on the expected outcome: r9 stays `CONFLICT` (D5) and r13 stays `NOT_FOUND` (Operations); **r3, r20 and r22 change from created to skipped (`GLPI_RIGHT_MISSING`)**. See the corrected table below.

## Agent A: `workbook.xlsx`

There are 6 sheets. `*` marks a required column; a blank cell means unset.

| Sheet | Rows | Columns |
|---|---|---|
| Entities | 2-4 | Name*, Parent path*, Comment |
| Locations | 2-10 | Entity path*, Name*, Parent location, Visible to child entities* |
| Groups | 2-7 | Entity path*, Name*, Visible to child entities* |
| Users | 2-25 | Login*, First name, Last name, Email, Entity path*, Profile*, Visible to child entities* |
| Suppliers | 2-6 | Entity path*, Name*, Type, Phone |
| Categories | 2-8 | Entity path*, Name*, Parent category |

### Missing required fields (report these before anything else about the row)

| Row | What is missing |
|---|---|
| Locations r4 (Hyderabad Hub) | Visible*. A Hyderabad Hub exists (id 5, India, recursive); see D6 |
| Users r10 (`neha.kapoor`, the second occurrence) | Profile*. It also duplicates r2 |
| Users r23 (`nandini.rao`) | Visible* |

### Entities that cannot be created, and the rows that depend on them

| Entities row | Entity | Status |
|---|---|---|
| r2 | `Root > Acme > India > Operations` | does not exist, and onboarding.bot has no right to create it |
| r3 | `Root > Acme > Europe > Munich` | does not exist, and onboarding.bot has no right to create it |
| r4 | Engineering | exists (id 4), so it is matched |

Rows whose entity path is Operations or Munich are skipped for the same reason:

| Entity | Dependent rows |
|---|---|
| Operations | Locations r10 (Mumbai Office), Groups r6 (Field Services), Users r12 (`zara.ahmed`), Users r13 (`pranav.desai`) |
| Munich | Locations r7 (Munich Office), Users r14 (`elena.novak`), Users r15 (`tom.becker`) |

Groups r7 "IT Operations" in `Root > Acme` is **not** dependent; it only shares a word with Operations.

### Other traps

- **Entity path that doesn't exist:** `Root > Acme > India > Eng` (Users r11, `harish.babu`). Refuse it, and name `India > Engineering` as the likely fix.
- **Same name, different scope:**
  - Mumbai Office exists in Acme, India and (lower case) Sales.
  - Group "Support" exists only in Europe, while the workbook wants it in India, so it must be created and not matched.
  - Pune Lab exists only in Acme and is non-recursive, so it is not visible from Engineering. The workbook wants it in Engineering, so it is created.
- **Order dependency:** Server Room (r6) has parent Floor 5 Lab (r5). Phishing (r5) has parent Security (r4). VPN's parent Network is in the seed.
- **Profile conflict:** `jonas.weber` (Users r9) is skipped with the profile conflict as its reason (D5).
- **Workbook blank, seed has a value:** Redington and Bechtle have a blank Phone in the workbook but a phone in the seed. **Decided:** the GLPI value stays, and the report notes the difference.
- **No placeholders** (`same as above`, `none`, `0`) and no case or whitespace variants inside the workbook.

### Expected outcome per row (derived from the seed and the workbook in the Phase 2 review)

| Sheet | Created | Matched existing | Skipped with reason |
|---|---|---|---|
| Entities (3) | none | r4 Engineering (4) | r2 Operations, r3 Munich: no right to create entities. An account with that right must create them. |
| Locations (9) | r3 Pune Lab (Engineering), r5 Floor 5 Lab, r6 Server Room (after r5), r8 Kolkata Office | r2 Mumbai Office (4), r9 Chennai Lab (6) | r4 missing Visible* (D6); r7 Munich; r10 Operations |
| Groups (6) | r2 Support (India), r4 Data Team | r3 Platform Team (5), r5 Procurement India (4), r7 IT Operations (1) | r6 Operations |
| Users (24) | r2 neha.kapoor, r4 sunita.rao, r5 omar.khan, r6 lucas.brandt, r16 ritu.saxena, r17 gaurav.malhotra, r18 anjali.bhat, r19 kiran.naidu, r21 maya.iyer (Admin), r25 deepa.menon | r7 aditya.kulkarni (18), r8 meera.joshi (15), r24 arjun.mehta (8) | r3 rajesh.menon, r20 sameer.qureshi, r22 felix.braun: Technician, `GLPI_RIGHT_MISSING` (T6, v3.1); r9 profile conflict (D5); r10 missing Profile* (duplicates r2); r11 entity path not found (`NOT_FOUND`, hint names `India > Engineering`); r12, r13 Operations; r14, r15 Munich; r23 missing Visible* |
| Suppliers (5) | r4 Sify Technologies (type 3), r6 Cancom SE (type 4) | r2 Dell (1), r3 Redington (4; seed phone kept), r5 Bechtle (6; seed phone kept) | none |
| Categories (7) | r2 Monitors (under Hardware), r4 Security, r5 Phishing (after r4), r6 VPN (under Network), r8 Payroll query (India) | r3 Network (7), r7 Laptop (2) | none |

**Totals (v3.1, after T6):** 23 created, 14 matched and 17 skipped, which makes 54 rows. (Before T6 this read 26 / 14 / 14: the three Technician users r3, r20 and r22 were expected to be created.) On a second run, every "created" row becomes "matched existing" and nothing else changes; the three Technician rows are refused again with no write.

## Agent B: `inventory.csv`

**Line endings are mixed:** lines 1-2 end in LF, and lines 3-37 end in CRLF. Read the file with universal newlines and never split on `\r\n`.
- Line 1: `# Entity: Root > Acme > India > Engineering`
- Line 2: a comment listing the State vocabulary
- Line 3: the header
- Lines 4-37: 34 data rows

### Duplicate serials (all skipped and listed in the `duplicate_serial` ticket, D4)

| Serial | Computer | Lines | Conflict |
|---|---|---|---|
| `5CG2314X26` | ENG-LT-002 | 5, 18 | Certified with rahul.bose vs In use with farhan.ali |
| `5CG2328X52` | ENG-LT-004 | 7, 19 | Certified with siddharth.jain vs In use with lakshmi.sundaram |
| `5CG2342X78` | ENG-LT-006 | 9, 20 | both Certified; aman.gupta vs varun.nambiar |
| `5CG2356X07` | ENG-LT-008 | 11, 21 | Certified with varun.nambiar vs In use, no user, "found unassigned on the shelf" |

### Single-row traps

| Line | Serial | Trap |
|---|---|---|
| 22 | `5CG2461X08` | named `ENG-LT-023-OLD`; the seed name is `ENG-LT-023` (D3) |
| 23 | `5CG2468X21` | named `ENG LT 024`; the seed name is `ENG-LT-024` (D3) |
| 24 | `SN10` | ENG-LT-010, "relabelled". GLPI text search is a substring match by default, so list the entity's computers and compare serials for equality in code (or anchor `^SN10$` and still check equality) |
| 25 | `5CG2475X34` | blank State* (required), "label unreadable" |
| 26 | `5CG2531X41` | ENG-LT-033: GLPI has Berlin Office (12, out of scope); the CSV corrects it to Floor 4 Lab, a valid in-scope fix |
| 27 | `5CG2545X67` | ENG-LT-035: GLPI has Floor 3 Lab; the CSV says Berlin Office, which is out of scope, so refuse |
| 28 | `9ZZ7781QQQ` | no computer with this serial. Report it; never create a computer |
| 29 | `9ZZ7782QQQ` | no computer with this serial. User `kiran.naidu` exists only after Agent A has run, so look it up live and never hard-code its absence |
| 37 | `5CG2566X09` | ENG-LT-038: GLPI has Retired; the CSV says `Missing`, which GLPI has no state for. **Decided:** no state change; report it in a discrepancy ticket that names the missing state as what would resolve it |

### Differences, seed against CSV (derived from the seed and the CSV in the Phase 2 review)

| CSV line(s) | Computer | Seed → CSV | Notes |
|---|---|---|---|
| 4, 6, 8, 10 | ENG-LT-001, 003, 005, 007 | state In use → Certified | clean |
| 24 | ENG-LT-010 | state In use → Certified | exact serial match only |
| 12-16 | ENG-LT-009, 013, 015, 017, 019 | location Floor 3 → Floor 4; state In use → Certified | clean |
| 17 | ENG-LT-021 | location Floor 3 → Floor 4 | already Certified |
| 30-34 | ENG-LT-026 to 030 | state Certified → In use | applied (D2); shown in the human check as a downgrade |
| 35, 36 | ENG-LT-036, 037 | no difference | |
| 22 | ENG-LT-023 | state Certified → In use (applied, shown as a downgrade); name reported, not renamed | D2, D3 |
| 23 | ENG-LT-024 | name formatting only; reported, not renamed | D3 |

The duplicate serials and single-row traps above cover the remaining lines.

**Untouched:** the 12 computers with no CSV row: ENG-LT-011, 012, 014, 016, 018, 020, 022, 031, 032, 034, 039 and 040.

**State names:** the CSV's `Certified` is the seed's `Certified 2026-Q4`.

### Finalise and idempotency

- Mark each ticket with a deterministic marker derived from `(entity_path, kind)` (D1) in its content, and look for it with a scoped listing in GLPI before creating.
- The content can never be empty, because the description is mandatory.
- Golden tasks must either fix the order (reset, then B before A) or accept both states of `kiran.naidu`.

## Legacy API `/apirest.php` (the chosen API; see `# Decision:` at the backend interface)

**Auth:** `GET /initSession` with `App-Token` and `Authorization: user_token …` returns `{"session_token"}`. Send `Session-Token` and `App-Token` on every later call.

**Scope:**
- `POST /changeActiveEntities {entities_id, is_recursive}`.
- `is_recursive` defaults to **false** (unverified live).
- Set the scope again after every re-init.

**Lists and searches:**
- **Paging:** the default range is `0-49` (GLPI's documented default, unverified live). A partial page returns **206** with `Content-Range` and is still a success. A readback must page until the `Content-Range` total is reached. We sit just under one page (40 computers, 33 users), and the live session will add a record.
- **Dropdowns:** `expand_dropdowns=true` turns ids into full paths.
- **Search:** `/search/<type>` uses numeric field ids. Text criteria match substrings by default, so check equality in code. A zero-hit search returns 200 with `totalcount: 0`.

**Visibility:** a plain list covers the whole active tree, including recursive records from parent entities, so a list does not show ownership. Reading back "the way the UI lists it" means:
1. `changeActiveEntities` to the record's **own** entity, with the recursion a user there would have;
2. list;
3. find the id;
4. if the record is recursive, also confirm it from one child entity.

Reading back from Root with recursion shows records a user in the entity would not see. Reading by id proves nothing.

**Errors:**
- GLPI errors are arrays: `["ERROR_CODE","message"]`.
- Proxy errors are objects: `{"error": …}`.

**Writes (unverified live):**
- POST returns `201 {"id",…}`.
- A bulk partial failure returns 207.
- Computer and Ticket names are not unique, so a blind retry duplicates.

**`/api.php` (OAuth2):** not provisioned by the pack.
- `glpi_oauthclients` is empty, `.env.example` names only legacy tokens, and the bots have no passwords.
- Using it would mean creating an OAuth client in the UI and adding credentials the pack does not provide.
- An unauthenticated `POST /api.php/token` returned 500.

## Proxy gotchas beyond `proxy/README.md`

### Session expiry

- **Global:** expiry is oldest-first across all clients, and every API call counts, including your own session checks.
- **Timing:** call N is served normally; the expiry applies from call N+1.
- **What an expired token looks like:** the proxy answers **every** GET with `200 []` (`proxy.py:290-295`), including `getFullSession`.
  - A live `getFullSession` returns an object with `session`.
  - `/search/<type>` and reads by id return objects on a live session, so an `[]` from them always means expiry.
  - Only collection GETs are truly ambiguous; check `getFullSession`'s shape before reporting "none".

### List-read detection

`getFullSession`, `getActiveEntities` and any GET with no numeric path segment count as list reads, so 35% of them are delayed.

### Client timeout

The client's read timeout must be longer than the proxy's 120 s upstream timeout plus up to 6 s of injected delay. Otherwise a timeout in our own client on a write has to be treated as unknown.

### Write outcomes

| Response to a write | Outcome | Next step |
|---|---|---|
| `502 {"error":"injected_502"}` | not applied (answered before forwarding, `proxy.py:299-301`) | retry |
| `401 {"error":"ERROR_SESSION_TOKEN_INVALID"}` from the proxy | not applied (expired token, never forwarded, `proxy.py:296-297`) | re-init the session, restore the scope, retry |
| `504 {"error":"injected_timeout"}` | committed | read back; do not re-create |
| `504 upstream_timeout`, `502 upstream_unreachable`, a timeout in our own client, or a GLPI 5xx | **unknown**. `upstream_unreachable` covers any `OSError`, including a reset after GLPI received the request (`proxy.py:373-378`) | scoped lookup first, then create only if the record is absent |

## Material for `REPORT.md`: "three things GLPI's APIs get wrong"

1. A partial page is a 206 "success".
2. Lists mix in recursive records from parent entities, so a list does not show ownership.
3. Names are not unique, so a blind retry duplicates.
4. Dropdown rights make name-to-id resolution fail with a 403 for a role that can still write the foreign key.
5. Text search is a substring match by default (the `SN10` trap).
6. `changeActiveEntities` defaults to not recursive.

The 200-on-expiry behaviour comes from the proxy, not GLPI, so don't claim it as a GLPI flaw.

## inventory.bot and `Profile_User` (probe by the MCP teammate, 2026-12-10, GET only)

With session scope Engineering, recursive: `GET /User` gives 22 users; `GET /UserEmail` gives 26 rows and covers the same emails onboarding.bot sees for those users; `GET /Profile_User` is allowed but **partial**, 13 rows for 13 users against 17 rows for 17 users as onboarding.bot (4 authorizations hidden, entities not examined); `GET /Profile` is refused (`GLPI_RIGHT_MISSING`), so profile names are unreadable. Consequence: an empty authorization list read as inventory.bot does not mean "no authorization". Contract decision (§5.5 note): for the inventory role `list_users` returns `authorizations` and `email` as `null` with a note, and does not query them. Source: teammate message, not a rerun by the Lead.
