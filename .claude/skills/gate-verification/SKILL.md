---
name: gate-verification
description: Enforce Lead gate discipline, handoffs with exact commands and pass criteria, untruncated test verification (no | tail), and committed test-output counts. Use before reporting any task done, handing off between worktrees/agents, or merging into main.
allowed-tools: Read, Grep, Glob, Bash
---

# Gate Verification & Handoff Protocol

Never claim a test passes or a task is ready without observed, untruncated proof.

## 1. Handoffs Carry the Check
When handing off work to another agent or reporting back to the Lead, always include:
1. **Files touched** (explicit paths; staged by path only, never `git add -A`).
2. **Exact verification command** (copy-paste runnable).
3. **Pass criterion** (exact expected counts/assertions).

## 2. Every Claim Verified (No `| tail`)
- **Never** run or verify a test suite through `| tail` or `| head`.
- A test run counts **only** if its output prints the executed count (plus `passed`, `failed`, and `skipped` counts).
- Save committed test output logs under `test-output/`.

## 3. Lead Holds the Gates
Before merging any worktree branch into `main` or trusting a subagent/teammate report:
1. Inspect the diff (`git diff main...<branch>`).
2. Merge or check out cleanly and **re-run the full verification suite yourself**.
3. Confirm required checks all have fresh post-edit output:
   - Unit tests per tool
   - Live single-process `create`, scoped `readback`, and `delete` per write tool (with **proxy on**)
   - Registration test per role (fail-closed listing)
   - At least one recorded real agent turn
   - Agent A double-run idempotency check (`workbook.xlsx`)
   - Agent B mid-finalise kill and restart check (`inventory.csv`, saved in `transcripts/`)
   - At least 8 golden tasks with machine-checkable pass criteria (**proxy on**), reporting measured pass rate and naming any failing tasks.

## 4. Pause at Destructive Gates
- Do **not** pause for routine reads, edits, or tests.
- **Do** pause and ask the user before destructive actions (`docker compose down -v`, deleting branches/worktrees, `git reset --hard`, `rm -rf`).
