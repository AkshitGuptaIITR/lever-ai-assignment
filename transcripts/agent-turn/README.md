# Recorded real agent turn (step 3.4, gate G4)

One headless Claude Code turn that called the onboarding MCP server over HTTP. Nothing was written to GLPI (two reads).

- Server: `GLPI_MCP_ROLE=onboarding GLPI_MCP_ENTITY="Root > Acme" GLPI_MCP_PORT=8765 uv run python -m mcp_server`, with `GLPI_ENV_FILE` set. Commit `1fbd9f17a1dd3493ab58407858dcf69e30c8235e` (the server's own `/version` answered that, `dirty: false`).
- Command: `claude -p "Report this session's entity, then list its locations." --mcp-config transcripts/agent-turn/mcp.json --strict-mcp-config --allowedTools "mcp__glpi__session_info,mcp__glpi__list_locations" --output-format stream-json --verbose > transcripts/agent-turn/turn-01.jsonl` (Claude Code 2.1.341, model `claude-sonnet-5-5`).
- `turn-01.jsonl`: the stream, 11 lines. `mcp_servers`: `glpi` connected. Tool calls: `ToolSearch` (to load the two schemas), `mcp__glpi__session_info` and `mcp__glpi__list_locations`, both answered `status: ok`. The result line says `success`, 4 turns.
- `turn-01.server.log`: the server's own log for the same turn (10 lines). It shows the two tool events with `status: ok` and the proxy's injected delays (a 4109 ms `changeActiveEntities`, a 2407 ms `/Location`).
- Secret scan: 0 of the 6 known secret values appear in either file (counted in-process; values never printed).
- The headless run's own session file is `~/.claude/projects/d--Software-Development-assignment-pack/decd2a26-0abd-4736-a684-824ec89c6602.jsonl`; `WORKLOG.md` lists it for the Phase 5 packaging.
