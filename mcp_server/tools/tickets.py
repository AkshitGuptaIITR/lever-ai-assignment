"""ensure_discrepancy_ticket and list_discrepancy_tickets (contract 5.4, decisions D1 and D8)."""

from __future__ import annotations

import hashlib
from typing import Any

from mcp_server.backend.base import Applied, BackendError, NotApplied, Unknown
from mcp_server.envelope import Envelope, ok, refused, unknown
from mcp_server.tools.common import (
    LOOKUPS_AFTER_UNKNOWN,
    Readback,
    find_listed,
    flag,
    judged,
    list_result,
    markers,
    refusal_from_outcome,
    same,
)
from mcp_server.tools.spec import ToolContext, ToolSpec, _object_schema

KINDS = (
    "duplicate_serial",
    "unknown_serial",
    "missing_required_field",
    "unmapped_state",
    "asset_name_mismatch",
    "out_of_scope_value",
    "unresolved_value",
)


def ticket_marker(entity_id: int, kind: str) -> str:
    # Decision (D1): the entity ID is canonical (a path has two spellings, Root and Root entity), and the
    # marker is all hex so GLPI's HTML handling of '>' or '&' can never change it (live check T5).
    return "RECONKEY-" + hashlib.sha256(f"{entity_id}|{kind}".encode()).hexdigest()[:16]


def items_marker(item_keys: list[str]) -> str:
    return "RECONITEMS-" + hashlib.sha256("\n".join(sorted(item_keys)).encode()).hexdigest()[:16]


def _content(marker: str, imarker: str, kind: str, items: list[dict[str, str]]) -> str:
    # The description is mandatory in GLPI, so it is never empty. Plain lines; the markers are for lookup in code.
    lines = [marker, imarker, f"kind: {kind}", f"{len(items)} item(s):"]
    lines += [f"- {i['item_key']}: {i['line']}" for i in items]
    return "\n".join(lines)


async def _tickets_checked(ctx: ToolContext) -> tuple[list[dict[str, Any]], bool]:
    """The entity's tickets, and whether an empty answer would be trustworthy.

    A listing that returned rows is its own proof of a live session and the right scope, even if none of
    them is ours; an empty listing needs the backend's verification.
    """
    result = await ctx.backend.list_items("Ticket", (ctx.session_entity_id, False))
    rows = [t for t in result.items if same(t.get("entities_id"), ctx.session_entity_id) and not flag(t.get("is_deleted"))]
    return rows, bool(result.items) or result.empty_verified


async def _tickets(ctx: ToolContext) -> list[dict[str, Any]]:
    return (await _tickets_checked(ctx))[0]


async def _followups(ctx: ToolContext, ticket_id: int) -> list[dict[str, Any]]:
    return (await ctx.backend.list_subitems("Ticket", ticket_id, "ITILFollowup", (ctx.session_entity_id, False))).items


def _with_marker(tickets: list[dict[str, Any]], marker: str) -> list[dict[str, Any]]:
    # Never match by title: seed tickets already mention ENG-LT-007, 012 and 021. The marker is compared in code.
    return [t for t in tickets if marker in markers("key", t.get("content"))]


async def ensure_discrepancy_ticket(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    kind, title, items = args["kind"], args["title"], args["items"]
    keys = [i["item_key"] for i in items]
    if len(set(keys)) != len(keys):
        return refused("INVALID_VALUE", "item_key values must be unique within one call", "merge the repeated items", {"field": "items"})
    marker, imarker = ticket_marker(ctx.session_entity_id, kind), items_marker(keys)
    entity_path = ctx.entities.path_of(ctx.session_entity_id)
    node = ctx.entities.by_id(ctx.session_entity_id)

    found = _with_marker(await _tickets(ctx), marker)
    if len(found) > 1:
        return refused("AMBIGUOUS", f"{len(found)} tickets carry the marker for '{kind}'", "close or merge the duplicates in GLPI", {"ids": [int(t["id"]) for t in found]})

    base = {"marker": marker, "items_marker": imarker}
    if not found:
        outcome = await ctx.backend.create("Ticket", {"name": title, "content": _content(marker, imarker, kind, items), "entities_id": ctx.session_entity_id}, (ctx.session_entity_id, False))
        if isinstance(outcome, NotApplied):
            return refusal_from_outcome(outcome, what=f"the '{kind}' ticket")
        if isinstance(outcome, Unknown):
            outcome = None
            for _ in range(LOOKUPS_AFTER_UNKNOWN):
                again = _with_marker(await _tickets(ctx), marker)
                if len(again) > 1:
                    return refused("AMBIGUOUS", f"{len(again)} tickets carry the marker for '{kind}' after a lost write answer", "close or merge the duplicates in GLPI", {"ids": [int(t['id']) for t in again]})
                if again:
                    outcome = Applied(int(again[0]["id"]))
                    break
            if outcome is None:
                return unknown(f"the create of the '{kind}' ticket got no answer and no ticket with its marker was found yet", None)
        ticket_id = outcome.id
        if ticket_id is None:
            return unknown(f"GLPI accepted the '{kind}' ticket but gave no id", None)
        row = await find_listed(ctx, "Ticket", node, ticket_id)
        rb = None
        if row is not None:
            rb = Readback(entity_path, ticket_id, same(row.get("entities_id"), ctx.session_entity_id),
                          same(row.get("name"), title) and marker in markers("key", row.get("content")), None)
        return judged({"outcome": "created", "ticket_id": ticket_id, "followup_id": None, **base}, rb, ticket_id, f"the '{kind}' ticket")

    ticket = found[0]
    ticket_id = int(ticket["id"])
    followups = await _followups(ctx, ticket_id)
    if imarker in markers("items", ticket.get("content")) or any(imarker in markers("items", f.get("content")) for f in followups):
        return ok({"outcome": "matched_existing", "ticket_id": ticket_id, "followup_id": None, **base})

    # The ticket exists but nothing carries this item set's marker: D8, one followup with the full current list.
    text = _content(marker, imarker, kind, items)
    outcome = await ctx.backend.create("ITILFollowup", {"itemtype": "Ticket", "items_id": ticket_id, "content": text}, (ctx.session_entity_id, False))
    if isinstance(outcome, NotApplied):
        return refusal_from_outcome(outcome, what=f"a followup on ticket {ticket_id}")
    if isinstance(outcome, Unknown):
        outcome = None
        for _ in range(LOOKUPS_AFTER_UNKNOWN):
            again = [f for f in await _followups(ctx, ticket_id) if imarker in markers("items", f.get("content"))]
            if again:
                outcome = Applied(int(again[0]["id"]))
                break
        if outcome is None:
            return unknown(f"the followup on ticket {ticket_id} got no answer and none with its marker was found yet", ticket_id)
    followup_id = outcome.id
    ctx.budget.glpi_id = ticket_id
    fresh: list[dict[str, Any]] = []
    for _ in range(3):
        try:
            fresh = [f for f in await _followups(ctx, ticket_id) if imarker in markers("items", f.get("content"))]
        except BackendError:
            continue
        if fresh:
            break
    if not fresh:
        return unknown(f"the followup on ticket {ticket_id} was written but is not listed under it yet", ticket_id)
    row = await find_listed(ctx, "Ticket", node, ticket_id)
    rb = None
    if row is not None:
        # fields_match: the followup under the ticket is the one this call wrote (when its id is known).
        rb = Readback(entity_path, ticket_id, same(row.get("entities_id"), ctx.session_entity_id),
                      followup_id is None or any(same(f.get("id"), followup_id) for f in fresh), None)
    shown = int(fresh[0]["id"]) if followup_id is None else followup_id
    return judged({"outcome": "followup_added", "ticket_id": ticket_id, "followup_id": shown, **base}, rb, ticket_id, f"the followup on ticket {ticket_id}")


async def list_discrepancy_tickets(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    all_tickets, verified = await _tickets_checked(ctx)
    tickets = [t for t in all_tickets if markers("key", t.get("content"))]
    kind_of = {ticket_marker(ctx.session_entity_id, k): k for k in KINDS}
    rows = []
    for t in tickets:
        key = markers("key", t.get("content"))[0]
        followups = [{"id": int(f["id"]), "items_marker": (markers("items", f.get("content")) or [None])[0]} for f in await _followups(ctx, int(t["id"]))]
        rows.append(
            {
                "id": int(t["id"]),
                "title": t.get("name"),
                "marker": key,
                "kind": kind_of.get(key),
                "items_markers": markers("items", t.get("content")) + [f["items_marker"] for f in followups if f["items_marker"]],
                "followups": followups,
            }
        )
    # Only tickets that carry a RECONKEY marker: the seed's own tickets are not ours.
    return list_result("tickets", rows, verified)


SPECS = [
    ToolSpec("ensure_discrepancy_ticket", "write",
        "One ticket per discrepancy kind in the session entity, found by its RECONKEY marker (never by title). Creates it, reports it unchanged when an identical item set was already recorded, or adds ONE followup holding the current item list when the items differ.",
        _object_schema({"kind": {"enum": list(KINDS)}, "title": {"type": "string"},
                        "items": {"type": "array", "minItems": 1, "items": {"type": "object", "properties": {"item_key": {"type": "string", "minLength": 1, "description": "Stable across CSVs: '<serial>|<problem code>'."}, "line": {"type": "string", "minLength": 1}}, "required": ["item_key", "line"], "additionalProperties": False}}},
                       ["kind", "title", "items"]), ensure_discrepancy_ticket),
    ToolSpec("list_discrepancy_tickets", "read",
        "The discrepancy tickets in the session entity (those carrying a RECONKEY marker) with their kind, item-set markers and followups.",
        _object_schema(), list_discrepancy_tickets),
]
