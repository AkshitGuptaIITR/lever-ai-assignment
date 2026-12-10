import json
import os
import py_compile
import sys


def load_env_secrets(project_dir: str) -> list[str]:
    env_path = os.path.join(project_dir, ".env")
    if not os.path.isfile(env_path):
        return []
    secrets: list[str] = []
    try:
        with open(env_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip("'\"")
                # Skip non-secret defaults like GLPI_UI_ADMIN_LOGIN=glpi or PROXY_PORT=8080
                if key in ("GLPI_UI_ADMIN_LOGIN", "PROXY_PORT"):
                    continue
                if len(val) >= 6:
                    secrets.append(val)
    except OSError:
        return []
    return secrets


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0

    file_path = (payload.get("tool_input") or {}).get("file_path") or ""
    if not file_path or not os.path.isfile(file_path):
        return 0

    project_dir = payload.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR", "")

    # 1. Check for accidental secret leakage from .env into the edited file
    secrets = load_env_secrets(project_dir)
    if secrets:
        try:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            for secret in secrets:
                if secret in content:
                    sys.stderr.write(
                        f"SECRET LEAK DETECTED: A credential value from .env was written to {file_path}. Remove it immediately.\n"
                    )
                    return 2
        except OSError:
            pass

    # 2. Fast syntax check on Python files
    if file_path.lower().endswith(".py"):
        try:
            py_compile.compile(file_path, doraise=True)
        except py_compile.PyCompileError as exc:
            sys.stderr.write(f"Python syntax error in {file_path}: {exc.msg}\n")
            return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
