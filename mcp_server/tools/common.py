"""Every invariant, written once, so no tool can skip one (design section 3.3).

  scope refusal before any GLPI call        -> resolve_entity (backend.entities)
  check before create, near-match refusal   -> run_ensure
  lost write answers resolved by lookup     -> run_ensure / the tools' own resolve loops
  readback as the UI lists it               -> readback
  list results with a verified empty        -> list_result
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

from mcp_server.backend.base import Applied, BackendError, EntityNode, NotApplied, Unknown
from mcp_server.envelope import Envelope, ok, refused, unknown
from mcp_server.tools.spec import ToolContext

LOOKUPS_AFTER_UNKNOWN = 3  # contract section 4.2


def norm(text: Any) -> str:
    """Case and whitespace folded: only for spotting a near match, never for matching."""
    return " ".join(str(text or "").split()).casefold()


def flag(value: Any) -> bool:
    try:
        return bool(int(value or 0))
    except (TypeError, ValueError):
        return False


def same(a: Any, b: Any) -> bool:
    """GLPI rows hold ids as ints or numeric strings; compare them as the same value."""
    if a is None or b is None:
        return a is b
    sa, sb = str(a).strip(), str(b).strip()
    return sa == sb


def session_scope(ctx: ToolContext) -> tuple[int, bool]:
    return (int(ctx.session_entity_id), True)


async def resolve_entity(ctx: ToolContext, args: dict[str, Any]) -> EntityNode:
    """The tenant is the session's, never the prompt's: a path outside the subtree is refused first."""
    return await ctx.entities.resolve(args.get("entity_path") or ctx.config.entity_path)


def entity_path_of(ctx: ToolContext, entity_id: Any) -> str | None:
    try:
        return ctx.entities.path_of(int(entity_id))
    except (TypeError, ValueError):
        return None


def visible_from(ctx: ToolContext, entity: EntityNode, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows a user in `entity` can pick: its own, plus recursive ones owned by an ancestor."""
    ancestors = set(ctx.entities.ancestor_ids(entity))
    return [
        r
        for r in rows
        if same(r.get("entities_id"), entity.id) or (flag(r.get("is_recursive")) and int(r.get("entities_id", -1)) in ancestors)
    ]


_RIGHT_WORDS = ("permission", "right_missing", "rights", "not allowed")


def refusal_from_outcome(outcome: NotApplied, *, what: str) -> Envelope:
    """A write that was not applied, as a structured refusal (contract 4.3 "Rejected writes").

    A write GLPI definitively refused is never INTERNAL: a message about a permission or right is
    GLPI_RIGHT_MISSING, any other rejection is CONFLICT with details.written false. INTERNAL is for
    failures with no GLPI answer behind them.
    """
    if outcome.code in ("UPSTREAM_UNAVAILABLE", "SESSION_FAILED"):
        # Transient: the write was provably never forwarded.
        return refused(outcome.code, outcome.reason, "retry the call; if it keeps failing, check that the proxy and GLPI are up")
    if outcome.code in ("OUT_OF_SCOPE", "NOT_FOUND"):
        return refused(outcome.code, outcome.reason, "", {"written": False})
    text = f"{outcome.glpi_code} {outcome.reason}".lower()
    # Decision: T6 showed ERROR_GLPI_ADD with "You don't have permission" for a right problem, so the
    # message is read, not only the GLPI code.
    if outcome.code == "GLPI_RIGHT_MISSING" or any(w in text for w in _RIGHT_WORDS):
        return refused("GLPI_RIGHT_MISSING", outcome.reason, "an account whose profile holds this right must do it", {"written": False})
    if "already" in text and ("used" in text or "exist" in text):
        return refused("CONFLICT", f"GLPI says {what} already exists: {outcome.reason}", "look the record up; it was created by someone else", {"written": False})
    if outcome.glpi_code or (outcome.code == "INTERNAL" and "GLPI" in outcome.reason):
        return refused(
            "CONFLICT",
            f"GLPI rejected the write for {what}: {outcome.reason}",
            "GLPI refused this change; correct the input or the record in GLPI",
            {"written": False, "glpi_code": outcome.glpi_code or None},
        )
    return refused("INTERNAL", f"the write for {what} failed unexpectedly: {outcome.reason}", "see the server log")


@dataclass
class Readback:
    entity_path: str | None
    id: int
    listed: bool
    fields_match: bool
    child_checked: bool | None

    @property
    def ok(self) -> bool:
        # Contract 4.3: every requirement that applies must hold; child_checked None means "not applicable".
        return self.listed and self.fields_match and self.child_checked is not False

    def as_dict(self) -> dict[str, Any]:
        return {
            "entity_path": self.entity_path,
            "id": self.id,
            "listed": self.listed,
            "fields_match": self.fields_match,
            "child_checked": self.child_checked,
        }


async def find_listed(ctx: ToolContext, itemtype: str, entity: EntityNode, item_id: int, *, attempts: int = 3) -> dict[str, Any] | None:
    """The row with this id in the entity's own scoped listing, or None after `attempts` tries.

    A listing that fails is a missed attempt, not an error: the write already happened, so the caller
    answers `unknown` with the id rather than a refusal (contract 4.3).
    """
    ctx.budget.glpi_id = int(item_id)
    for _ in range(attempts):
        try:
            rows = (await ctx.backend.list_items(itemtype, (entity.id, False))).items
        except BackendError:
            continue
        row = next((r for r in rows if same(r.get("id"), item_id)), None)
        if row is not None:
            return row
    return None


async def readback(
    ctx: ToolContext,
    itemtype: str,
    entity: EntityNode,
    item_id: int,
    expected: dict[str, Any],
    *,
    recursive: bool = False,
    attempts: int = 3,
) -> Readback | None:
    """Contract 4.3: list with the active entity set to the record's OWN entity, non-recursive.

    None when the record never shows up (the caller then answers `unknown` with the id, never a read by id).
    """
    row = await find_listed(ctx, itemtype, entity, item_id, attempts=attempts)
    if row is None:
        return None
    listed = same(row.get("entities_id"), entity.id)
    match = all(same(row.get(k), v) for k, v in expected.items())
    child: bool | None = None
    if recursive:
        kids = ctx.entities.children_of(entity.id)
        if kids:
            try:
                child_rows = (await ctx.backend.list_items(itemtype, (kids[0].id, False))).items
                child = any(same(r.get("id"), item_id) for r in child_rows)
            except BackendError:
                child = False  # could not confirm from the child entity: not confirmed
    return Readback(ctx.entities.path_of(entity.id), int(item_id), listed, match, child)


def judged(result: dict[str, Any], rb: Readback | None, item_id: int | None, what: str) -> Envelope:
    """The one place a readback becomes an answer (contract 4.3, decided on the M2 audit).

    Not listed at all -> unknown WITH the id; listed but a requirement failed -> CONFLICT written true
    (the record exists, so a retry must not create it again); otherwise ok with the readback.
    """
    if rb is None:
        return unknown(f"{what} was written (id {item_id}) but is not in the entity's scoped listing yet", item_id)
    if not rb.ok:
        return refused(
            "CONFLICT",
            f"{what} was written (id {item_id}) but the entity listing does not show it as written "
            f"(entity ok: {rb.listed}, values ok: {rb.fields_match}, child ok: {rb.child_checked})",
            "do not create it again; correct or remove it in GLPI, and report the mismatch",
            {"written": True, "id": item_id, "listed": rb.listed, "fields_match": rb.fields_match, "child_checked": rb.child_checked},
        )
    return ok(result, readback=rb.as_dict())


# ---------------------------------------------------------------------------------------------
# ensure_*: the one engine for location, group, supplier and category
# ---------------------------------------------------------------------------------------------


@dataclass
class EnsurePlan:
    itemtype: str
    label: str  # "location 'Floor 5 Lab'"
    entity: EntityNode
    key_matches: Callable[[dict[str, Any]], bool]  # the natural key, exact
    near_matches: Callable[[dict[str, Any]], bool]  # same key up to case/whitespace
    payload: dict[str, Any]
    expect: dict[str, Any]  # raw fields the listed row must hold after a create
    compare: list[tuple[str, Any, Callable[[dict[str, Any]], Any]]] = field(default_factory=list)
    blanks: list[tuple[str, Callable[[dict[str, Any]], Any]]] = field(default_factory=list)
    recursive: bool = False  # whether the readback also checks from a child entity


def _exact_rows(entity: EntityNode, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # A record inherited from a parent entity, or with the same name elsewhere, is not a match.
    return [r for r in rows if same(r.get("entities_id"), entity.id) and not flag(r.get("is_deleted"))]


async def _lookup(ctx: ToolContext, plan: EnsurePlan) -> list[dict[str, Any]]:
    rows = (await ctx.backend.list_items(plan.itemtype, (plan.entity.id, False))).items
    return _exact_rows(plan.entity, rows)


def _matched(ctx: ToolContext, plan: EnsurePlan, row: dict[str, Any]) -> Envelope:
    notes: list[str] = []
    for label, wanted, getter in plan.compare:
        have = getter(row)
        if not same(wanted, have):
            return refused(
                "CONFLICT",
                f"existing {plan.label} differs: {label} is {have!r} in GLPI and {wanted!r} in the input",
                "correct the input, or change the record in GLPI by hand; existing records are never updated",
                {"field": label, "existing": have, "input": wanted, "id": row.get("id")},
            )
    for label, getter in plan.blanks:
        have = getter(row)
        if have not in (None, "", 0, "0"):
            notes.append(f"blank {label} in the input; GLPI keeps {have!r}")
    return ok({"outcome": "matched_existing", "id": int(row["id"]), "notes": notes, "entity_path": ctx.entities.path_of(plan.entity.id)})


async def run_ensure(ctx: ToolContext, plan: EnsurePlan) -> Envelope:
    exact = await _lookup(ctx, plan)
    found = [r for r in exact if plan.key_matches(r)]
    if len(found) > 1:
        return refused(
            "AMBIGUOUS",
            f"{len(found)} records match {plan.label} in this entity",
            "remove the duplicates in GLPI, or name which one is meant",
            {"ids": [int(r["id"]) for r in found]},
        )
    if found:
        return _matched(ctx, plan, found[0])
    near = [r for r in exact if plan.near_matches(r) and not plan.key_matches(r)]
    if near:
        return refused(
            "AMBIGUOUS",
            f"{plan.label} is not in this entity, but a near match differs only in case or whitespace: {[r.get('name') for r in near]}",
            "say whether the existing record is the one meant, or rename one of them",
            {"ids": [int(r["id"]) for r in near]},
        )

    outcome = await ctx.backend.create(plan.itemtype, plan.payload, (plan.entity.id, False))
    lost_answer = False
    if isinstance(outcome, NotApplied):
        return refusal_from_outcome(outcome, what=plan.label)
    if isinstance(outcome, Unknown):
        lost_answer = True
        outcome = None
        for _ in range(LOOKUPS_AFTER_UNKNOWN):
            again = [r for r in await _lookup(ctx, plan) if plan.key_matches(r)]
            if len(again) > 1:
                return refused("AMBIGUOUS", f"{len(again)} records match {plan.label} after a lost write answer", "remove the duplicates in GLPI", {"ids": [int(r["id"]) for r in again]})
            if again:
                outcome = Applied(int(again[0]["id"]))
                break
        if outcome is None:
            return unknown(f"the create of {plan.label} got no answer and no matching record was found yet", None)
    new_id = outcome.id
    if new_id is None:
        return unknown(f"GLPI accepted the create of {plan.label} but gave no id", None)
    rb = await readback(ctx, plan.itemtype, plan.entity, new_id, plan.expect, recursive=plan.recursive)
    notes = ["the first attempt's answer was lost; the record was found by lookup and is reported created"] if lost_answer else []
    return judged({"outcome": "created", "id": new_id, "notes": notes, "entity_path": ctx.entities.path_of(plan.entity.id)}, rb, new_id, plan.label)


# ---------------------------------------------------------------------------------------------
# list results
# ---------------------------------------------------------------------------------------------

_MARKER_RE = {
    "key": re.compile(r"RECONKEY-[0-9a-f]{16}"),
    "items": re.compile(r"RECONITEMS-[0-9a-f]{16}"),
}


def markers(kind: str, text: Any) -> list[str]:
    return _MARKER_RE[kind].findall(str(text or ""))


def list_result(key: str, rows: list[dict[str, Any]], empty_verified: bool) -> Envelope:
    return ok({key: rows, "total": len(rows), "empty_verified": bool(empty_verified and not rows)})


async def list_scoped(ctx: ToolContext, itemtype: str, entity: EntityNode, subtree: bool, **kw: Any):
    return await ctx.backend.list_items(itemtype, (entity.id, bool(subtree)), **kw)
