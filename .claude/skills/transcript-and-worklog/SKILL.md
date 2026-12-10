---
name: transcript-and-worklog
description: Maintain WORKLOG.md (agent map, ownership, inter-agent messages, split failures, redactions) and safely collect raw Claude Code .jsonl transcripts from ~/.claude/projects/ into claude-code-transcripts/. Use when spawning/removing worktrees, updating WORKLOG.md, or preparing submission artifacts.
allowed-tools: Read, Grep, Glob, Write, Edit, Bash
---

# Transcript & Worklog Discipline

Your Claude Code `.jsonl` transcripts and `WORKLOG.md` are primary grading evidence and are cross-checked against git history.

## 1. `WORKLOG.md` Must Record
Keep `WORKLOG.md` updated as work progresses:
- **Agent map:** Each agent/teammate role, worktree path, git branch, and files/area owned.
- **Communication:** Key agent-to-agent messages (handoffs, schema changes, bug reports between teammates) and subagent fan-outs.
- **Where the split failed:** Honest record of interface mismatches, merge friction, or tasks that had to be serialized/reworked.
- **Redactions log:** Exact file and description for every `[REDACTED]` secret replacement in transcripts.

## 2. Worktree & Transcript Safety
- Claude Code stores raw session logs in `~/.claude/projects/<encoded-project-path>/<session-id>.jsonl` (and `<session-id>/subagents/`).
- Every git worktree directory creates its own `<encoded-project-path>` folder.
- **Before removing any git worktree**, verify its `~/.claude/projects/<encoded-path>` folder exists and note the folder name in `WORKLOG.md`.
- **Never** delete folders inside `~/.claude/projects/`.

## 3. Packaging `claude-code-transcripts/`
When preparing the submission:
1. Copy **unchanged** every directory from `~/.claude/projects/` used for this assignment:
   - Main checkout folder
   - Every worktree folder (**including removed worktrees**)
   - Any other directory used (`claude -p` runs, false starts, abandoned sessions)
   - Keep `<session-id>/subagents/` intact inside each folder.
2. **Raw `.jsonl` only:** Do not reformat, filter, summarize, or drop failed/abandoned sessions.
3. **Secret scan:** Grep all copied `.jsonl` files (and the repo) for `.env` credentials/tokens. If a secret value leaked, replace **only** the secret value with `[REDACTED]` and list that file/occurrence in `WORKLOG.md`.
4. **Separate Tier 2 logs:** Agent A / Agent B runtime transcripts (including the killed-and-resumed Agent B run) belong in `transcripts/`, not `claude-code-transcripts/`.
