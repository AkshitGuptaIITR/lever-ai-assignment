"""The onboarding tools: ensure_location/group/user/supplier/category and their paired list_* tools."""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from mcp_server.backend.base import Applied, BackendError, NotApplied, Unknown
from mcp_server.envelope import Envelope, ok, refused, unknown
from mcp_server.tools.common import (
    LOOKUPS_AFTER_UNKNOWN,
    EnsurePlan,
    Readback,
    entity_path_of,
    find_listed,
    flag,
    judged,
    list_result,
    norm,
    refusal_from_outcome,
    resolve_entity,
    run_ensure,
    same,
    session_scope,
    visible_from,
)
from mcp_server.tools.spec import ToolContext, ToolSpec, _object_schema

# Decision: profiles a role cannot grant, per role. Live check T6 (test-output/live-checks.txt):
# onboarding.bot asking for Technician gets HTTP success and GLPI SILENTLY gives the user the
# default profile (Self-Service). A separate POST /Profile_User for it is refused, and a comparison
# of the integer rights does not predict it. So the list is explicit data, and the readback below
# stays as the safety net for any profile that is not on it.
UNGRANTABLE_PROFILES: dict[str, frozenset[str]] = {"onboarding": frozenset({"Technician"})}

_ENTITY = {"type": "string", "description": "Entity path such as 'Root > Acme > India'. Defaults to the session entity; a path outside the session subtree is refused."}
_SUBTREE = {"type": "boolean", "description": "List the whole subtree instead of the entity listing the GLPI UI shows."}


async def _find_parent(ctx: ToolContext, itemtype: str, entity: Any, name: str, label: str) -> dict[str, Any]:
    """A parent given by name must be visible from the row's entity: its own, or a recursive ancestor's."""
    rows = (await ctx.backend.list_items(itemtype, (entity.id, False))).items
    cands = [r for r in visible_from(ctx, entity, rows) if r.get("name") == name or r.get("completename") == name]
    if not cands:
        raise BackendError("NOT_FOUND", f"parent {label} '{name}' is not visible from this entity", "create the parent first (it must be in this entity, or recursive in an ancestor)")
    if len(cands) > 1:
        raise BackendError("AMBIGUOUS", f"{len(cands)} parent {label}s named '{name}' are visible from this entity", "name the parent by its full path", {"ids": [int(r['id']) for r in cands]})
    return cands[0]


# --- location ----------------------------------------------------------------------------------


async def ensure_location(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    entity = await resolve_entity(ctx, args)
    name, rec = args["name"], bool(args["recursive"])
    parent_id = 0
    if args.get("parent_location"):
        parent_id = int((await _find_parent(ctx, "Location", entity, args["parent_location"], "location"))["id"])
    plan = EnsurePlan(
        "Location",
        f"location '{name}'",
        entity,
        key_matches=lambda r: r.get("name") == name and same(r.get("locations_id"), parent_id),
        near_matches=lambda r: norm(r.get("name")) == norm(name) and same(r.get("locations_id"), parent_id),
        payload={"name": name, "entities_id": entity.id, "is_recursive": int(rec), "locations_id": parent_id},
        expect={"name": name, "is_recursive": int(rec), "locations_id": parent_id},
        compare=[("recursive", rec, lambda r: flag(r.get("is_recursive")))],
        recursive=rec,
    )
    return await run_ensure(ctx, plan)


# --- group -------------------------------------------------------------------------------------


async def ensure_group(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    entity = await resolve_entity(ctx, args)
    name, rec = args["name"], bool(args["recursive"])
    plan = EnsurePlan(
        "Group",
        f"group '{name}'",
        entity,
        key_matches=lambda r: r.get("name") == name,
        near_matches=lambda r: norm(r.get("name")) == norm(name),
        payload={"name": name, "entities_id": entity.id, "is_recursive": int(rec)},
        expect={"name": name, "is_recursive": int(rec)},
        compare=[("recursive", rec, lambda r: flag(r.get("is_recursive")))],
        recursive=rec,
    )
    return await run_ensure(ctx, plan)


# --- supplier ----------------------------------------------------------------------------------


async def ensure_supplier(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    entity = await resolve_entity(ctx, args)
    name = args["name"]
    type_id: int | None = None
    if args.get("type"):
        types = (await ctx.backend.list_items("SupplierType", session_scope(ctx))).items
        match = [t for t in types if t.get("name") == args["type"]]
        if not match:
            return refused("INVALID_VALUE", f"unknown supplier type '{args['type']}'", f"use one of: {sorted(str(t.get('name')) for t in types)}", {"field": "type"})
        type_id = int(match[0]["id"])
    phone = args.get("phone")
    # Decision (D7): the workbook has no Visible column for suppliers; copy the seed's convention, not recursive.
    payload: dict[str, Any] = {"name": name, "entities_id": entity.id, "is_recursive": 0}
    expect: dict[str, Any] = {"name": name, "is_recursive": 0}
    compare: list[Any] = []
    blanks: list[Any] = []
    if type_id is not None:
        payload["suppliertypes_id"] = type_id
        expect["suppliertypes_id"] = type_id
        compare.append(("type", type_id, lambda r: r.get("suppliertypes_id")))
    else:
        blanks.append(("type", lambda r: r.get("suppliertypes_id")))
    if phone:
        payload["phonenumber"] = phone  # GLPI's field name for a supplier's phone
        expect["phonenumber"] = phone
        compare.append(("phone", phone, lambda r: r.get("phonenumber")))
    else:
        blanks.append(("phone", lambda r: r.get("phonenumber")))
    plan = EnsurePlan(
        "Supplier",
        f"supplier '{name}'",
        entity,
        key_matches=lambda r: r.get("name") == name,
        near_matches=lambda r: norm(r.get("name")) == norm(name),
        payload=payload,
        expect=expect,
        compare=compare,
        blanks=blanks,
    )
    return await run_ensure(ctx, plan)


# --- category ----------------------------------------------------------------------------------


async def ensure_category(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    entity = await resolve_entity(ctx, args)
    name = args["name"]
    parent_id, complete = 0, name
    if args.get("parent_category"):
        parent = await _find_parent(ctx, "ITILCategory", entity, args["parent_category"], "category")
        parent_id = int(parent["id"])
        complete = f"{parent.get('completename') or parent.get('name')} > {name}"
    plan = EnsurePlan(
        "ITILCategory",
        f"category '{complete}'",
        entity,
        # Decision: the key is the completename, because 'Laptop' under Hardware and under Software are different records.
        key_matches=lambda r: r.get("completename") == complete,
        near_matches=lambda r: norm(r.get("completename")) == norm(complete),
        # Decision (D7): categories copy the seed's convention, recursive.
        payload={"name": name, "entities_id": entity.id, "is_recursive": 1, "itilcategories_id": parent_id},
        expect={"name": name, "is_recursive": 1, "itilcategories_id": parent_id},
        recursive=True,
    )
    return await run_ensure(ctx, plan)


# --- user --------------------------------------------------------------------------------------


async def _profiles(ctx: ToolContext) -> dict[str, int]:
    rows = (await ctx.backend.list_items("Profile", session_scope(ctx))).items
    return {str(r["name"]): int(r["id"]) for r in rows}


def _auth_dict(ctx: ToolContext, a: dict[str, Any], names: dict[int, str]) -> dict[str, Any]:
    pid = a.get("profiles_id")
    # An entity outside the session subtree is never named: both entity fields become null for it.
    inside = ctx.entities.in_session_subtree(a.get("entities_id"))
    return {
        "profile": names.get(int(pid)) if pid is not None else None,
        "profile_id": int(pid) if pid is not None else None,
        "entity_id": int(a["entities_id"]) if inside else None,
        "entity_path": entity_path_of(ctx, a.get("entities_id")) if inside else None,
        "recursive": flag(a.get("is_recursive")),
    }


async def _auth_rows(ctx: ToolContext, user_id: int) -> list[dict[str, Any]]:
    return (await ctx.backend.list_subitems("User", user_id, "Profile_User", session_scope(ctx))).items


def _has_auth(auths: list[dict[str, Any]], profile_id: int, entity_id: int, rec: bool) -> bool:
    return any(same(a.get("profiles_id"), profile_id) and same(a.get("entities_id"), entity_id) and flag(a.get("is_recursive")) == rec for a in auths)


async def _user_by_login(ctx: ToolContext, login: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rows = (await ctx.backend.list_items("User", session_scope(ctx))).items
    live = [u for u in rows if not flag(u.get("is_deleted"))]
    return [u for u in live if u.get("name") == login], [u for u in live if norm(u.get("name")) == norm(login) and u.get("name") != login]


async def ensure_user(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    entity = await resolve_entity(ctx, args)
    login, profile, rec = args["login"], args["profile"], bool(args["recursive"])
    profiles = await _profiles(ctx)
    if profile not in profiles:
        return refused("INVALID_VALUE", f"unknown profile '{profile}'", f"use one of: {sorted(profiles)}", {"field": "profile"})
    profile_id = profiles[profile]
    names = {v: k for k, v in profiles.items()}
    first, last, email = args.get("first_name"), args.get("last_name"), args.get("email")

    found, near = await _user_by_login(ctx, login)
    if len(found) > 1:
        return refused("AMBIGUOUS", f"{len(found)} users have the login '{login}'", "remove the duplicates in GLPI", {"ids": [int(u["id"]) for u in found]})
    if not found and near:
        return refused("AMBIGUOUS", f"login '{login}' is not taken, but a near match differs only in case or whitespace: {[u['name'] for u in near]}", "say whether the existing user is the one meant", {"ids": [int(u["id"]) for u in near]})

    if found:
        user = found[0]
        auths = await _auth_rows(ctx, int(user["id"]))
        if not _has_auth(auths, profile_id, entity.id, rec):
            have = [_auth_dict(ctx, a, names) for a in auths]
            return refused(
                "CONFLICT",
                f"user '{login}' exists with a different authorization: {have} (wanted {profile} at {ctx.entities.path_of(entity.id)}, recursive={rec})",
                "change the authorization in GLPI by hand, or correct the input; existing users are never updated",
                {"user_id": int(user["id"]), "existing": have, "written": False},
            )
        notes: list[str] = []
        checks = [("first_name", first, user.get("firstname")), ("last_name", last, user.get("realname"))]
        if email:
            mails = (await ctx.backend.list_subitems("User", int(user["id"]), "UserEmail", session_scope(ctx))).items
            checks.append(("email", email, next((m.get("email") for m in mails if flag(m.get("is_default"))), mails[0].get("email") if mails else None)))
        for label, wanted, have in checks:
            if wanted and not same(wanted, have):
                return refused("CONFLICT", f"existing user '{login}' differs: {label} is {have!r} in GLPI and {wanted!r} in the input", "correct the input, or change the user in GLPI by hand", {"field": label, "existing": have, "input": wanted, "user_id": int(user["id"]), "written": False})
        for label, wanted, have in checks:
            if not wanted and have:
                notes.append(f"blank {label} in the input; GLPI keeps {have!r}")
        return ok({"outcome": "matched_existing", "id": int(user["id"]), "notes": notes, "entity_path": ctx.entities.path_of(entity.id)})

    # The user does not exist. Refuse a profile this role cannot grant BEFORE any write (T6).
    if profile in UNGRANTABLE_PROFILES.get(ctx.config.role, frozenset()):
        return refused(
            "GLPI_RIGHT_MISSING",
            f"{ctx.config.role} cannot grant the profile '{profile}': GLPI would silently give the user Self-Service instead",
            f"an account that can grant {profile} must create this user",
            {"profile": profile, "written": False},
        )

    payload: dict[str, Any] = {
        "name": login,
        "entities_id": entity.id,
        "_profiles_id": profile_id,
        "_entities_id": entity.id,
        "_is_recursive": int(rec),
        "is_active": 1,
    }
    if first:
        payload["firstname"] = first
    if last:
        payload["realname"] = last
    if email:
        payload["_useremails"] = [email]
    outcome = await ctx.backend.create("User", payload, (entity.id, False))
    lost_answer = False
    if isinstance(outcome, NotApplied):
        return refusal_from_outcome(outcome, what=f"user '{login}'")
    if isinstance(outcome, Unknown):
        lost_answer = True
        outcome = None
        for _ in range(LOOKUPS_AFTER_UNKNOWN):
            again, _near = await _user_by_login(ctx, login)
            if len(again) > 1:
                return refused("AMBIGUOUS", f"{len(again)} users have the login '{login}' after a lost write answer", "remove the duplicates in GLPI")
            if again:
                outcome = Applied(int(again[0]["id"]))
                break
        if outcome is None:
            return unknown(f"the create of user '{login}' got no answer and no user with that login was found yet", None)
    user_id = outcome.id
    if user_id is None:
        return unknown(f"GLPI accepted the create of user '{login}' but gave no id", None)

    # Readback (contract 4.3, User rule): listed in the authorization's entity, and Profile_User shows
    # exactly the (profile, entity, recursive) that was written, and the values written are there.
    ctx.budget.glpi_id = user_id
    listed_row = await find_listed(ctx, "User", entity, user_id)
    if listed_row is None:
        return unknown(f"user '{login}' was written (id {user_id}) but is not in the entity's scoped listing yet", user_id)
    try:
        auths = await _auth_rows(ctx, user_id)
        mails = (await ctx.backend.list_subitems("User", user_id, "UserEmail", session_scope(ctx))).items if email else []
    except BackendError:
        return unknown(f"user '{login}' was written (id {user_id}) but its authorization could not be read back", user_id)
    if not _has_auth(auths, profile_id, entity.id, rec):
        got = [_auth_dict(ctx, a, names) for a in auths]
        # The safety net for a profile that is not on UNGRANTABLE_PROFILES: a readback mismatch (contract 4.3).
        return refused(
            "CONFLICT",
            f"GLPI created user '{login}' but not with the authorization asked for ({profile}); it holds {got}",
            f"an account that can grant {profile} must set it",
            {"written": True, "id": user_id, "user_id": user_id, "listed": True, "fields_match": False, "child_checked": None,
             "granted_profile": (got[0]["profile"] if got else None), "requested_profile": profile},
        )
    fields_ok = (
        (not first or same(listed_row.get("firstname"), first))
        and (not last or same(listed_row.get("realname"), last))
        and (not email or any(norm(m.get("email")) == norm(email) for m in mails))  # the email written is the email read
    )
    child: bool | None = None
    if rec and ctx.entities.children_of(entity.id):
        try:
            child_rows = (await ctx.backend.list_items("User", (ctx.entities.children_of(entity.id)[0].id, False))).items
            child = any(same(u.get("id"), user_id) for u in child_rows)
        except BackendError:
            child = False
    rb = Readback(ctx.entities.path_of(entity.id), user_id, True, bool(fields_ok), child)
    notes = ["the first attempt's answer was lost; the user was found by lookup and is reported created"] if lost_answer else []
    return judged({"outcome": "created", "id": user_id, "notes": notes, "entity_path": rb.entity_path}, rb, user_id, f"user '{login}'")


# --- the paired list tools -------------------------------------------------------------------------


def _base(ctx: ToolContext, r: dict[str, Any]) -> dict[str, Any]:
    return {"id": int(r["id"]), "name": r.get("name"), "entity_path": entity_path_of(ctx, r.get("entities_id")), "recursive": flag(r.get("is_recursive"))}


def _make_list(itemtype: str, key: str, mapper: Callable[[ToolContext, dict[str, Any]], dict[str, Any]]):
    async def handler(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
        entity = await resolve_entity(ctx, args)
        result = await ctx.backend.list_items(itemtype, (entity.id, bool(args.get("subtree"))))
        rows = [mapper(ctx, r) for r in result.items if not flag(r.get("is_deleted"))]
        return list_result(key, rows, result.empty_verified)

    return handler


list_locations = _make_list(
    "Location",
    "locations",
    lambda ctx, r: {**_base(ctx, r), "completename": r.get("completename"), "parent_id": int(r.get("locations_id") or 0)},
)
list_groups = _make_list("Group", "groups", lambda ctx, r: _base(ctx, r))
list_categories = _make_list(
    "ITILCategory",
    "categories",
    lambda ctx, r: {**_base(ctx, r), "completename": r.get("completename"), "parent_id": int(r.get("itilcategories_id") or 0)},
)


async def list_suppliers(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    entity = await resolve_entity(ctx, args)
    result = await ctx.backend.list_items("Supplier", (entity.id, bool(args.get("subtree"))))
    types = {int(t["id"]): t.get("name") for t in (await ctx.backend.list_items("SupplierType", session_scope(ctx))).items} if result.items else {}
    rows = [
        {**_base(ctx, r), "type": types.get(int(r.get("suppliertypes_id") or 0)), "phone": r.get("phonenumber") or None}
        for r in result.items
        if not flag(r.get("is_deleted"))
    ]
    return list_result("suppliers", rows, result.empty_verified)


# Decision (contract 5.5 note): inventory.bot sees only part of Profile_User (13 of 17 rows for the same users,
# measured read-only on 2026-12-10), so for that role a partial list would look like a fact. It is reported as
# null with a note, and Profile_User, UserEmail and Profile are not queried at all.
_INVENTORY_USER_NOTE = "this role does not read authorizations or emails; authorizations and email are null, not empty"


async def list_users(ctx: ToolContext, args: dict[str, Any]) -> Envelope:
    entity = await resolve_entity(ctx, args)
    result = await ctx.backend.list_items("User", (entity.id, bool(args.get("subtree"))))
    users = [u for u in result.items if not flag(u.get("is_deleted"))]
    if ctx.config.role == "inventory":
        rows = [
            {"id": int(u["id"]), "login": u.get("name"), "first_name": u.get("firstname"), "last_name": u.get("realname"),
             "email": None, "active": flag(u.get("is_active")), "authorizations": None}
            for u in users
        ]
        env = list_result("users", rows, result.empty_verified)
        env["result"]["notes"] = [_INVENTORY_USER_NOTE]
        return env
    auth_by_user: dict[int, list[dict[str, Any]]] = {}
    mail_by_user: dict[int, str] = {}
    names: dict[int, str] = {}
    if users:
        # One paged listing each, not one request per user: fewer API calls mean fewer faults and expiries.
        names = {v: k for k, v in (await _profiles(ctx)).items()}
        for a in (await ctx.backend.list_items("Profile_User", session_scope(ctx))).items:
            auth_by_user.setdefault(int(a["users_id"]), []).append(a)
        for m in (await ctx.backend.list_items("UserEmail", session_scope(ctx))).items:
            if flag(m.get("is_default")) or int(m["users_id"]) not in mail_by_user:
                mail_by_user[int(m["users_id"])] = m.get("email")
    rows = [
        {
            "id": int(u["id"]),
            "login": u.get("name"),
            "first_name": u.get("firstname"),
            "last_name": u.get("realname"),
            "email": mail_by_user.get(int(u["id"])),
            "active": flag(u.get("is_active")),
            "authorizations": [_auth_dict(ctx, a, names) for a in auth_by_user.get(int(u["id"]), [])],
        }
        for u in users
    ]
    return list_result("users", rows, result.empty_verified)


# --- specs ---------------------------------------------------------------------------------------

_REC = {"type": "boolean", "description": "Visible to child entities (the workbook's Visible column). Required."}

SPECS = [
    ToolSpec("ensure_location", "write",
        "Create the location if it is not there, or report the existing one. Matches by (entity, name, parent) in the exact entity only; an inherited or same-named record elsewhere is not a match. Existing records are never updated: a differing value is a CONFLICT.",
        _object_schema({"entity_path": _ENTITY, "name": {"type": "string"}, "parent_location": {"type": "string", "description": "Parent location by name; must be in this entity or recursive in an ancestor."}, "recursive": _REC},
                       ["name", "recursive"]), ensure_location),
    ToolSpec("ensure_group", "write",
        "Create the group if it is not there, or report the existing one (matched by entity and name).",
        _object_schema({"entity_path": _ENTITY, "name": {"type": "string"}, "recursive": _REC}, ["name", "recursive"]), ensure_group),
    ToolSpec("ensure_user", "write",
        "Create the user and its authorization in one write, or report the existing user. A login that exists with another profile, entity or visibility is a CONFLICT. A profile this role cannot grant (Technician for onboarding.bot) is refused before anything is written.",
        _object_schema({"entity_path": _ENTITY, "login": {"type": "string"}, "first_name": {"type": "string"}, "last_name": {"type": "string"}, "email": {"type": "string"},
                        "profile": {"type": "string", "description": "Profile name, exactly as GLPI spells it (Self-Service, Technician, Admin...)."}, "recursive": _REC},
                       ["login", "profile", "recursive"]), ensure_user),
    ToolSpec("ensure_supplier", "write",
        "Create the supplier if it is not there, or report the existing one (matched by entity and name). Suppliers are never recursive. A blank phone never clears GLPI's value.",
        _object_schema({"entity_path": _ENTITY, "name": {"type": "string"}, "type": {"type": "string", "description": "Supplier type name, exactly as GLPI spells it."}, "phone": {"type": "string"}}, ["name"]), ensure_supplier),
    ToolSpec("ensure_category", "write",
        "Create the ITIL category if it is not there, or report the existing one (matched by entity and full name 'Parent > Name'). Categories are recursive.",
        _object_schema({"entity_path": _ENTITY, "name": {"type": "string"}, "parent_category": {"type": "string", "description": "Parent category by name; it must exist first."}}, ["name"]), ensure_category),
    ToolSpec("list_locations", "read", "Locations as the GLPI UI lists them for an entity (its own plus recursive ones from ancestors).",
        _object_schema({"entity_path": _ENTITY, "subtree": _SUBTREE}), list_locations),
    ToolSpec("list_groups", "read", "Groups as the GLPI UI lists them for an entity.", _object_schema({"entity_path": _ENTITY, "subtree": _SUBTREE}), list_groups),
    ToolSpec("list_users", "read", "Users listed for an entity, with their authorizations and email. An empty list is verified (live session, right scope) before it is called empty.",
        _object_schema({"entity_path": _ENTITY, "subtree": _SUBTREE}), list_users),
    ToolSpec("list_suppliers", "read", "Suppliers as the GLPI UI lists them for an entity.", _object_schema({"entity_path": _ENTITY, "subtree": _SUBTREE}), list_suppliers),
    ToolSpec("list_categories", "read", "ITIL categories as the GLPI UI lists them for an entity.", _object_schema({"entity_path": _ENTITY, "subtree": _SUBTREE}), list_categories),
]
