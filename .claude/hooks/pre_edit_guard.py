import json
import os
import sys


def normalize_rel(file_path: str, project_dir: str) -> str:
    norm_file = os.path.normpath(file_path).replace("\\", "/")
    norm_proj = os.path.normpath(project_dir).replace("\\", "/").rstrip("/")
    if norm_proj and norm_file.lower().startswith(norm_proj.lower() + "/"):
        return norm_file[len(norm_proj) + 1 :]
    return norm_file.lstrip("./")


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

    tool_input = payload.get("tool_input") or {}
    file_path = tool_input.get("file_path") or ""
    if not file_path:
        return 0

    project_dir = payload.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR", "")
    rel = normalize_rel(file_path, project_dir).lower()

    if rel == ".env" or rel.endswith("/.env"):
        emit("deny", "Never edit .env via Claude Code; keep secrets out of session transcripts.")
        return 0

    if rel == "proxy/config.yml":
        emit(
            "ask",
            "proxy/config.yml controls the fault proxy seed. Only change the seed with explicit user approval; never alter fault rates.",
        )
        return 0

    protected_prefixes = ("proxy/", "seed/", "init/")
    protected_exact = ("docker-compose.yml", "assignment.pdf")
    if rel.startswith(protected_prefixes) or rel in protected_exact:
        emit(
            "deny",
            f"'{rel}' is part of the pinned assignment pack. Do not modify or bypass GLPI, seed data, or the fault proxy.",
        )
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
