---
name: glpi-mcp-invariants
description: Enforce Tier 1 GLPI MCP server invariants (scoped listing readbacks, subtree scope refusal, 200-empty/502/504 fault semantics, fail-closed RBAC, structured refusals, secret hygiene, and # Decision comments). Use whenever designing, coding, or reviewing GLPI API clients, MCP tools, or agent tool integrations.
allowed-tools: Read, Grep, Glob
---

# GLPI MCP Invariants

Hard correctness and safety rules for the GLPI MCP server and API layer.

## 1. Tool Shape & Surface
- Shape tools by **tasks**, not 1:1 REST endpoints.
- Cover at least all record types Tier 2 needs, with at least one **tree-scoped** record type.
- Every write tool must have a matching read tool.
- Expose a `/version` endpoint returning the current git commit.
- Document every tool in `docs/tool-catalog.md`.
- Add `# Decision:` comments directly beside non-obvious choices (such as why a tool uses `/api.php` OAuth2 vs `/apirest.php` App/Session tokens).

## 2. Readback Discipline (UI Is Ground Truth)
- Every write (create/update/state change) must be followed by a **listing readback scoped to the entity**, matching how the GLPI UI lists records.
- Never rely on a read-by-ID alone—a read-by-ID returning `200` does **not** prove a user in that entity can see the record in the UI.

## 3. Explicit Entity Scope
- Initialize the MCP session with its entity; tools default to that entity.
- Refuse any operation targeting an entity outside the session entity's **subtree**.
- Never let the tenant/entity ride on the LLM prompt as an unvalidated override.

## 4. Fault & Absence Semantics (Proxy On)
All traffic goes through `http://localhost:8080` (never bypass or modify `proxy/` or GLPI):
- **Empty read (`200` empty body or empty list):** Never return `"none"` / `"not found"` until you have ruled out:
  1. An **expired API session** (re-open session and retry),
  2. A **wrong entity scope** (refuse or correct), and
  3. A **product/API error**.
- **Lost write response (`504` / timeout after GLPI committed):** Treat the outcome as **`unknown`**, never `failed`. Before retrying a create or non-idempotent write, **check GLPI first** (via scoped listing) so you do not create duplicates.
- **`502` & injected delays:** Handle with bounded retries for safe/checked operations and structured error reporting if exhausted.

## 5. Fail-Closed RBAC, Refusals & Secrets
- Maintain a **fail-closed access map** with at least two roles matching `.env.example` (`onboarding.bot` and `inventory.bot`).
- A tool absent from a role's access map **must not be listed** or callable by that role.
- Return **structured refusals** (machine-readable reason + what would resolve it if applicable)—never raw exceptions or stack traces.
- **Secrets never appear** in logs, `argv`, tool results, test outputs, or git commits.
