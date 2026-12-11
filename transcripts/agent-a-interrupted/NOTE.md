# Interrupted Agent A run a-20261210T183812Z (GLPI slot 2, golden 01, first attempt)

Command: `uv run python -m harness golden --only 01 --out-file test-output/golden-01.txt`, run as a background command.
Claude Code killed it a few seconds in because the system was critically low on memory. Nothing in the run failed on its own.

The transcript has 8 events (a-20261210T183812Z.jsonl):
1. run_start (agent-a, role onboarding, entity Root > Acme)
2. tool_call session_info
3. tool_result session_info: ok, writes 0
4. tool_call list_entity_tree
5. tool_result list_entity_tree: ok, 6 entities
6. tool_call ensure_location Mumbai Office (India)
7. tool_result: ok, matched_existing, id 4
8. tool_call ensure_location Pune Lab (Engineering): no tool_result, no run_end

The server log (onboarding-20261210T183802Z-32384.jsonl) has no `write_forwarded` event and no POST /Location; its last line is the changeActiveEntities call before Pune Lab.
The Lead's read-only check afterwards (locations 12 with max id 12, groups 8, suppliers 6, categories 10, users 32, writes 0; Pune Lab only as id 2 in Root > Acme) showed that the run wrote nothing.
No report was written. The files were moved here, not deleted, so that the rerun's "first run" is the real first run.
