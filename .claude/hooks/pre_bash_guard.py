import json
import re
import sys


def emit(decision: str, reason: str) -> None:
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": decision,
                    "permissionDecisionReason": reason,
                }
            }
        )
    )


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0

    cmd = (payload.get("tool_input") or {}).get("command") or ""
    if not cmd.strip():
        return 0

    # 1. Block verifying tests through | tail or | head (Section 04.05)
    test_cmd_re = re.compile(
        r"\b(pytest|py\.test|python\s+-m\s+unittest|npm\s+test|pnpm\s+test|yarn\s+test|vitest|jest|go\s+test|cargo\s+test)\b",
        re.IGNORECASE,
    )
    if test_cmd_re.search(cmd) and re.search(r"\|\s*(tail|head)\b", cmd):
        emit(
            "deny",
            "Section 04.05 violation: Never verify a test suite through `| tail` or `| head`. Run the full command and capture executed/passed/failed/skipped counts.",
        )
        return 0

    # 2. Block blind git add -A / git add . (Section 04.01: stage by path)
    if re.search(r"\bgit\s+add\s+(-A|--all|\.)\b", cmd):
        emit(
            "deny",
            "Section 04.01 violation: Stage changes explicitly by file path (`git add <path>`), never `git add -A` or `git add .`.",
        )
        return 0

    # 3. Block printing .env or secrets into transcripts
    if re.search(r"(^|[;&|\s])(cat|type|head|tail|more|less|Get-Content|gc)\s+[^\n]*\.env\b", cmd, re.IGNORECASE):
        emit(
            "deny",
            "Blocked reading .env via Bash so credential values never enter Claude Code transcripts.",
        )
        return 0

    # 4. Pause before destructive operations (Section 04.07)
    destructive_patterns = [
        (r"\bdocker\s+compose\s+down\s+[^\n]*(-v|--volumes)\b", "Destructive: `docker compose down -v` wipes the GLPI database volume."),
        (r"\brm\s+-[^\n]*r[^\n]*f|\brm\s+-[^\n]*f[^\n]*r", "Destructive recursive force delete (`rm -rf`). Confirm target before proceeding."),
        (r"\bRemove-Item\b[^\n]*-Recurse", "Destructive recursive delete (`Remove-Item -Recurse`). Confirm target before proceeding."),
        (r"\bgit\s+reset\s+--hard\b", "Destructive `git reset --hard` discards uncommitted work."),
        (r"\bgit\s+push\s+[^\n]*(--force|-f)\b", "Destructive force push."),
        (r"\bgit\s+worktree\s+remove\b", "Removing a git worktree: ensure its ~/.claude/projects/ transcript folder is recorded in WORKLOG.md first."),
        (r"\bgit\s+branch\s+-D\b", "Force-deleting a git branch."),
    ]
    for pattern, reason in destructive_patterns:
        if re.search(pattern, cmd, re.IGNORECASE):
            emit("ask", reason)
            return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
