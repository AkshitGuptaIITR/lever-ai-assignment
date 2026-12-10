"""A small stand-in for GLPI behind the fault proxy, for httpx.MockTransport (backend unit tests).

It models only what the backend relies on: sessions that can expire (the proxy's answers: a GET
gets `200 []`, any other method gets the proxy's 401 object), the active scope, 200/206 paging with
Content-Range, item reads (404 as a GLPI error array), POST/PUT/DELETE, and scripted faults.
It is not a GLPI emulator: no entity visibility, no rights.
"""

from __future__ import annotations

import json as jsonlib
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

import httpx

Responder = Callable[[httpx.Request], httpx.Response]


def jr(status: int, body: Any, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, json=body, headers=headers)


INJECTED_502 = lambda: jr(502, {"error": "injected_502"})  # noqa: E731
INJECTED_TIMEOUT = lambda: jr(504, {"error": "injected_timeout"})  # noqa: E731
PROXY_401 = lambda: jr(401, {"error": "ERROR_SESSION_TOKEN_INVALID"})  # noqa: E731


@dataclass
class _Script:
    method: str
    path: str  # matched as a suffix of the path after /apirest.php
    responses: list[Any]  # each: httpx.Response, a callable, or ("commit", response)


@dataclass
class MockGlpi:
    data: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    seed_fingerprint: str = "deadbeef"
    live: dict[str, bool] = field(default_factory=dict)
    scope_of: dict[str, tuple[Any, bool]] = field(default_factory=dict)
    calls: list[tuple[str, str, int]] = field(default_factory=list)  # (method, path, status)
    scripts: list[_Script] = field(default_factory=list)
    expand_names: dict[str, dict[int, str]] = field(default_factory=dict)  # field -> id -> name; missing ids stay unreadable (T8)
    # "<METHOD> <Itemtype>" -> fn(row, mock), run right after a stored write. A test uses it to make GLPI list a row
    # with a wrong value or in the wrong entity, which is what a failed readback has to catch.
    mutate_after: dict[str, Any] = field(default_factory=dict)
    rights: dict[str, int] | None = None  # integer rights in getFullSession's active profile
    full_session_dead: bool = False  # getFullSession answers 200 [] (an expired session)
    proxy_health: bool = True  # False: the URL is not the fault proxy
    substitute_profile: dict[int, int] = field(default_factory=dict)  # requested profile id -> the one GLPI silently gives (T6)
    _n: int = 0
    _next_id: int = 1000

    # -- test controls ---------------------------------------------------------------------

    def script(self, method: str, path: str, *responses: Any) -> None:
        """The next requests for METHOD path get these responses, in order, then normal service."""
        self.scripts.append(_Script(method, path, list(responses)))

    def script_dropped_write(self, method: str, path: str) -> None:
        """The proxy's dropped_write: GLPI commits, the client gets 504 injected_timeout."""
        self.script(method, path, ("commit", INJECTED_TIMEOUT()))

    def expire_all(self) -> None:
        for token in self.live:
            self.live[token] = False

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def count(self, method: str, path_suffix: str) -> int:
        return sum(1 for m, p, _ in self.calls if m == method and p.endswith(path_suffix))

    # -- entity visibility (just enough for "as the UI lists it") ---------------------------

    def _parent_of(self) -> dict[int, int]:
        return {e["id"]: e.get("entities_id", -1) for e in self.data.get("Entity", [])}

    def _visible(self, row: dict[str, Any], scope: tuple[Any, bool] | None, itemtype: str = "") -> bool:
        if scope is None or scope[0] == "all":
            return True
        entity, recursive = scope
        parent = self._parent_of()

        def ancestors(e: int) -> list[int]:
            out = []
            while parent.get(e, -1) >= 0:
                e = parent[e]
                out.append(e)
            return out

        if itemtype == "User":
            # A user is visible through its authorizations (live check T9), not through its own entities_id;
            # one with no authorization shows only under the root, recursive.
            auths = [a for a in self.data.get("Profile_User", []) if a.get("users_id") == row.get("id")]
            if not auths:
                return entity == 0 and recursive
            for a in auths:
                where = a.get("entities_id")
                if where == entity or (a.get("is_recursive") and where in ancestors(entity)) or (recursive and entity in ancestors(where)):
                    return True
            return False
        if "entities_id" not in row or not isinstance(row["entities_id"], int):
            return True

        owner = row["entities_id"]
        if owner == entity:
            return True
        if recursive and entity in ancestors(owner):
            return True  # the owner lies below the active entity
        return bool(row.get("is_recursive")) and owner in ancestors(entity)  # inherited from an ancestor

    # -- the fake itself -------------------------------------------------------------------

    def _handle(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        path = url.path
        if path == "/_proxy/health" and not self.proxy_health:
            return jr(404, {"error": "not the proxy"})
        if path == "/_proxy/health":
            return jr(200, {"ok": True, "seed_fingerprint": self.seed_fingerprint, "api_calls": len(self.calls)})
        api = path.removeprefix("/apirest.php")
        method = request.method
        commit_first = False
        for script in self.scripts:
            if script.method == method and api.endswith(script.path) and script.responses:
                item = script.responses.pop(0)
                if isinstance(item, tuple) and item[0] == "commit":
                    commit_first, item = True, item[1]
                response = item(request) if callable(item) else item
                if commit_first:
                    self._serve(request, api, method)  # GLPI commits; the answer is discarded
                self.calls.append((method, api, response.status_code))
                return response
        response = self._serve(request, api, method)
        self.calls.append((method, api, response.status_code))
        return response

    def _serve(self, request: httpx.Request, api: str, method: str) -> httpx.Response:
        query = parse_qs(urlsplit(str(request.url)).query)
        if api == "/initSession":
            self._n += 1
            token = f"tok-{self._n:04d}"
            self.live[token] = True
            return jr(200, {"session_token": token})
        token = request.headers.get("Session-Token", "")
        if api == "/killSession":
            self.live[token] = False
            return jr(200, [])
        if not self.live.get(token, False):
            return jr(200, []) if method == "GET" else PROXY_401()
        body = jsonlib.loads(request.content) if request.content else {}
        if api == "/changeActiveEntities":
            self.scope_of[token] = (body.get("entities_id"), bool(body.get("is_recursive")))
            return jr(200, True)
        if api == "/getFullSession" and self.full_session_dead:
            return jr(200, [])  # what the proxy's expiry looks like on a GET
        if api == "/getFullSession":
            entity, rec = self.scope_of.get(token, (0, False))
            return jr(
                200,
                {"session": {"glpiactive_entity": entity, "glpiactive_entity_recursive": rec,
                             "glpiactiveprofile": {"name": "Mock profile", **(self.rights or {"location": 23, "state": 0})}}},
            )
        parts = [p for p in api.split("/") if p]
        itemtype = parts[0] if parts else ""
        rows = self.data.setdefault(itemtype, [])
        if method == "GET" and len(parts) == 1:
            rows = [r for r in rows if self._visible(r, self.scope_of.get(token), itemtype)]
            start, end = 0, 49
            if "range" in query:
                a, _, b = query["range"][0].partition("-")
                start, end = int(a), int(b)
            if query.get("expand_dropdowns") == ["true"]:
                rows = [{**r, **{f: self.expand_names[f].get(r.get(f), r.get(f)) for f in self.expand_names if f in r}} for r in rows]
            page = rows[start : end + 1]
            total = len(rows)
            last = start + len(page) - 1
            status = 200 if (start == 0 and end + 1 >= total) else 206
            headers = {"Content-Range": f"{start}-{max(last, start)}/{total}"}
            return jr(status, page, headers)
        if method == "GET" and len(parts) == 2 and parts[1].isdigit():
            for row in rows:
                if row["id"] == int(parts[1]):
                    return jr(200, row)
            return jr(404, ["ERROR_ITEM_NOT_FOUND", "Item not found"])
        if method == "GET" and len(parts) == 3:
            sub = parts[2]
            if sub in ("Profile_User", "UserEmail"):
                found = [r for r in self.data.get(sub, []) if r.get("users_id") == int(parts[1])]
            elif sub == "ITILFollowup":
                found = [r for r in self.data.get(sub, []) if r.get("items_id") == int(parts[1]) and r.get("itemtype") == itemtype]
            else:
                found = self.data.get(f"{itemtype}/{parts[1]}/{sub}", [])
            return jr(200, found)
        if method == "POST" and len(parts) == 1:
            self._next_id += 1
            given = body.get("input", {})
            row = {"id": self._next_id, **{k: v for k, v in given.items() if not k.startswith("_")}}
            rows.append(row)
            if itemtype == "User" and "_profiles_id" in given:
                wanted = given["_profiles_id"]
                self._next_id += 1
                self.data.setdefault("Profile_User", []).append(
                    {"id": self._next_id, "users_id": row["id"], "profiles_id": self.substitute_profile.get(wanted, wanted),
                     "entities_id": given.get("_entities_id"), "is_recursive": given.get("_is_recursive", 0)})
            if itemtype == "User" and given.get("_useremails"):
                self._next_id += 1
                self.data.setdefault("UserEmail", []).append({"id": self._next_id, "users_id": row["id"], "is_default": 1, "email": given["_useremails"][0]})
            if f"POST {itemtype}" in self.mutate_after:
                self.mutate_after[f"POST {itemtype}"](row, self)
            return jr(201, {"id": row["id"], "message": "Item successfully added"})
        if method == "PUT" and len(parts) == 2:
            for row in rows:
                if row["id"] == int(parts[1]):
                    row.update(body.get("input", {}))
                    if f"PUT {itemtype}" in self.mutate_after:
                        self.mutate_after[f"PUT {itemtype}"](row, self)
                    return jr(200, [{parts[1]: True, "message": ""}])
            return jr(404, ["ERROR_ITEM_NOT_FOUND", "Item not found"])
        if method == "DELETE" and len(parts) == 2:
            before = len(rows)
            self.data[itemtype] = [r for r in rows if r["id"] != int(parts[1])]
            return jr(200, [{parts[1]: len(self.data[itemtype]) < before}])
        return jr(404, ["ERROR_RESOURCE_NOT_FOUND", "Resource not found"])
