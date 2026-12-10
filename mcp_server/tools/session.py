"""session_info and list_entity_tree (both roles)."""

from __future__ import annotations

from typing import Any

from mcp_server.backend.entities import check_in_scope, node_path
from mcp_server.envelope import Envelope, ok
from mcp_server.tools.common import resolve_entity
from mcp_server.tools.spec import ToolContext, ToolSpec, _object_schema

# Decision: GLPI's right name behind each can_create key (live check T7). Suppliers are
# `contact_enterprise`, ITIL categories `itilcategory`. CREATE is bit 4 of the integer right.
RIGHT_OF = {
    "entity": "entity",
    "location": "location",
    "group": "group",
    "user": "user",
    "supplier": "contact_enterprise",
    "category": "itilcategory",
}
CREATE = 4


def can_create(rights: dict[str, int]) -> dict[str, bool]:
    """Always all six keys, so a caller never has to read a missing key as false."""
    return {key: bool(rights.get(right, 0) & CREATE) for key, right in RIGHT_OF.items()}


async def session_info(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    info = await ctx.backend.whoami()
    if not info.alive:
        # whoami reads getFullSession, so an expired session shows here as not alive; the backend
        # has already re-inited once for it, so this is a real failure and not "no rights".
        from mcp_server.envelope import refused

        return refused("SESSION_FAILED", "the GLPI session is not alive", "retry the call")
    return ok(
        {
            "entity_path": ctx.entities.path_of(ctx.session_entity_id) or ctx.config.entity_path,
            "entity_id": ctx.session_entity_id,
            "role": ctx.config.role,
            "profile": info.profile_name,
            "can_create": can_create(info.rights),
            "writes": info.writes,
        }
    )


async def list_entity_tree(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    # The scope check is pure string work and comes first, so a refused path never causes a refresh call.
    check_in_scope(args.get("entity_path") or ctx.config.entity_path, ctx.entities.session_path)
    if args.get("refresh"):
        await ctx.entities.load(refresh=True)
    root = await resolve_entity(ctx, args)
    base = node_path(root)
    nodes = [n for n in ctx.entities.subtree() if node_path(n) == base or node_path(n).startswith(base + " > ")]
    entities = [{"id": n.id, "name": n.name, "path": node_path(n)} for n in nodes]
    return ok({"entities": entities, "total": len(entities)})


SPECS = [
    ToolSpec(
        "session_info",
        "read",
        "This session's entity and role, what its GLPI profile may create (can_create: entity, location, group, user, supplier, category) and how many write requests this process has sent.",
        _object_schema(),
        session_info,
    ),
    ToolSpec(
        "list_entity_tree",
        "read",
        "The entities below an entity (default: the session entity) as paths in the input spelling ('Root > Acme > India'). Tree-scoped: it never shows an entity outside the session subtree.",
        _object_schema(
            {
                "entity_path": {"type": "string", "description": "Defaults to the session entity."},
                "refresh": {"type": "boolean", "description": "Reload the entity tree from GLPI first."},
            }
        ),
        list_entity_tree,
    ),
]
