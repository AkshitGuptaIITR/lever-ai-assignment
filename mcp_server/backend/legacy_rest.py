"""LegacyRestBackend: every `/apirest.php` quirk lives here (contract sections 2-4).

Session and re-init, the scope cache, 206 paging, the empty-read check, retries, and the
classification of write outcomes. Tools never see a URL, a header or a GLPI error array.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import httpx

from mcp_server.backend.base import (
    Applied,
    BackendError,
    EntityNode,
    ListResult,
    NotApplied,
    Scope,
    SessionInfo,
    Unknown,
    WriteOutcome,
)
from mcp_server.backend.entities import SEP
from mcp_server.backend.http import GlpiHttp, Kind, Resp
from mcp_server.budget import CURRENT_BUDGET
from mcp_server.config import Config, Credentials
from mcp_server.logsetup import JsonlLog

# Contract section 4.1: reads and scope calls try up to 4 times, backing off 0.5, 1 and 2 s.
BACKOFF_S = (0.5, 1.0, 2.0)
MAX_ATTEMPTS = 4
MAX_WRITE_RETRIES = 3  # a write never forwarded is retried up to 3 times
MAX_REINITS = 2  # per call
# Decision: GLPI's default page is 15 rows (live check T4: 206, Content-Range 0-14/33), so an explicit
# range is always sent. The page size is a constructor argument, and paging follows the
# Content-Range total, never an assumed size.
DEFAULT_PAGE_SIZE = 50
_MAX_PAGES = 1000  # a runaway guard, never reached on a sane listing
_MAX_REASON = 300

ALL_ENTITIES: Scope = ("all", True)


def _recursive_flag(session: dict[str, Any]) -> Any:
    # Decision (audit 8): one place for the key spelling, used by the scope check and by whoami.
    # The live test test_whoami_reports_the_real_session_keys pins these names to the real getFullSession.
    for key in ("glpiactive_entity_recursive", "glpi_active_entity_recursive"):
        if key in session:
            return session[key]
    return None

Sleep = Callable[[float], Awaitable[None]]


@dataclass
class _Call:
    """State shared by every request one backend call makes (the re-init budget)."""

    reinits: int = 0


def _one_line(text: Any) -> str:
    return " ".join(str(text).split())[:_MAX_REASON]


def _error(resp: Resp) -> BackendError:
    """A GLPI error array as a refusal. The message is GLPI's own one-liner, never a body dump."""
    detail = _one_line(f"GLPI answered {resp.glpi_code}: {resp.glpi_message}" if resp.glpi_message else f"GLPI answered {resp.glpi_code or resp.describe()}")
    if resp.glpi_code == "ERROR_RIGHT_MISSING":
        return BackendError("GLPI_RIGHT_MISSING", detail, "use an account whose profile holds this right")
    if resp.glpi_code == "ERROR_ITEM_NOT_FOUND":
        return BackendError("NOT_FOUND", detail)
    return BackendError("INTERNAL", detail)


def _parse_total(headers: dict[str, str]) -> int | None:
    """`Content-Range: 0-49/137` -> 137."""
    value = headers.get("content-range", "")
    _, _, total = value.partition("/")
    return int(total) if total.strip().isdigit() else None


def _rows(body: Any) -> list[dict[str, Any]]:
    if isinstance(body, list):
        return [r for r in body if isinstance(r, dict)]
    return []


class LegacyRestBackend:
    def __init__(
        self,
        config: Config,
        credentials: Credentials,
        log: JsonlLog,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        page_size: int = DEFAULT_PAGE_SIZE,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._config = config
        self._creds = credentials
        self._log = log
        self._http = GlpiHttp(config.glpi_url, credentials.app_token, log, transport=transport)
        self._page_size = page_size
        self._sleep = sleep
        self._session: str | None = None
        self._scope: Scope | None = None  # the cached active scope (delta 1)
        self._tree: list[EntityNode] | None = None
        self.seed_fingerprint: str | None = None

    # -- session ---------------------------------------------------------------------------

    @property
    def writes(self) -> int:
        return self._http.writes

    async def open(self) -> None:
        health = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            health = await self._http.health()
            if health is not None and "seed_fingerprint" in health:
                break
            if attempt < MAX_ATTEMPTS:
                await self._sleep(BACKOFF_S[attempt - 1])
        # Decision (audit 9): contract section 2 step 1. A URL without /_proxy/health is not the proxy, so the
        # server refuses to start (fails closed) rather than send traffic around it.
        if health is None or "seed_fingerprint" not in health:
            raise BackendError(
                "UPSTREAM_UNAVAILABLE",
                "GET /_proxy/health did not answer like the fault proxy; GLPI_URL must be the proxy (http://localhost:8080)",
                "point GLPI_URL at the proxy and start the stack",
            )
        # Evidence that the traffic goes through the proxy; the fingerprint is not a secret.
        self.seed_fingerprint = health.get("seed_fingerprint")
        await self._init_session()

    async def set_session_scope(self, entity_id: int) -> None:
        """Startup step 4: the session entity, recursive. Later calls set their own scope."""
        await self._set_scope((entity_id, True), _Call())

    async def close(self) -> None:
        try:
            if self._session:
                # Best effort, one attempt: a failed killSession only leaves a token to expire.
                await self._http.send("GET", "/killSession", session_token=self._session)
        finally:
            self._session = None
            self._scope = None
            await self._http.aclose()

    async def _init_session(self) -> None:
        last = ""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            r = await self._http.send(
                "GET", "/initSession", user_token=self._creds.api_token, attempt=attempt
            )
            if r.kind is Kind.OK and isinstance(r.body, dict) and r.body.get("session_token"):
                self._session = str(r.body["session_token"])
                self._scope = None
                return
            last = r.describe() if r.kind is not Kind.GLPI_ERROR else f"{r.glpi_code} {r.glpi_message}"
            if r.kind is Kind.GLPI_ERROR:
                break  # wrong credentials do not get better with a retry
            if attempt < MAX_ATTEMPTS:
                await self._sleep(BACKOFF_S[attempt - 1])
        raise BackendError(
            "SESSION_FAILED", _one_line(f"initSession failed: {last}"), "check the bot's credentials and that the proxy is up"
        )

    async def _ensure_session(self) -> None:
        # Decision (BUG 4): a failed re-init leaves no session; the next call must try initSession again
        # (brief outages happen under an unseen fault schedule) instead of staying dead until restart.
        if self._session is None:
            await self._init_session()

    async def _reinit(self, st: _Call, reason: str) -> None:
        if st.reinits >= MAX_REINITS:
            raise BackendError(
                "UPSTREAM_UNAVAILABLE",
                f"the session expired again after {MAX_REINITS} re-inits in one call",
                "retry the call",
            )
        st.reinits += 1
        self._log.emit("reinit", reason=reason)
        self._session = None
        self._scope = None  # the cache is cleared on every re-init (delta 1)
        await self._init_session()

    # -- scope -----------------------------------------------------------------------------

    async def _set_scope(self, scope: Scope, st: _Call) -> None:
        if self._scope == scope:
            return  # fewer API calls mean fewer faults and fewer expiries (delta 1)
        entity, recursive = scope
        for attempt in range(1, MAX_ATTEMPTS + 1):
            await self._ensure_session()
            # Decision (BUG 3): clear the cache BEFORE sending. A cancelled or unclassified failure
            # mid-call then cannot leave a stale scope cached; success sets it again below.
            self._scope = None
            r = await self._http.send(
                "POST",
                "/changeActiveEntities",
                session_token=self._session,
                # Decision: is_recursive is always sent explicitly, never left to GLPI's default (T3).
                json={"entities_id": entity, "is_recursive": recursive},
                attempt=attempt,
            )
            if r.kind is Kind.OK:
                if r.body is False or (isinstance(r.body, list) and r.body and r.body[0] is False):
                    self._scope = None
                    raise BackendError(
                        "OUT_OF_SCOPE", f"GLPI would not make entity {entity} active for this session"
                    )
                self._scope = scope
                return
            self._scope = None  # any failed or doubtful scope call clears the cache
            if r.kind is Kind.EXPIRED:
                await self._reinit(st, "expired during changeActiveEntities")
                continue
            if r.kind is Kind.GLPI_ERROR:
                raise _error(r)
            # NOT_FORWARDED or LOST: the call is idempotent, so retry it either way (delta 1).
            if attempt < MAX_ATTEMPTS:
                await self._sleep(BACKOFF_S[attempt - 1])
        raise BackendError("UPSTREAM_UNAVAILABLE", "could not set the active entity", "retry the call")

    # -- reads -----------------------------------------------------------------------------

    async def _read(
        self,
        path: str,
        params: dict[str, Any] | None,
        scope: Scope | None,
        st: _Call,
        *,
        empty_is_expiry: bool = False,
        allow_not_found: bool = False,
    ) -> Resp:
        """One logical GET with retries and re-init. Returns an OK response, or a 404 if allowed."""
        transient = 0
        while True:
            if scope is not None:
                await self._set_scope(scope, st)
            await self._ensure_session()
            r = await self._http.send(
                "GET", path, session_token=self._session, params=params, attempt=transient + st.reinits + 1
            )
            if r.kind is Kind.OK:
                if empty_is_expiry and r.status == 200 and r.body == []:
                    # A read by id or a search returns an object on a live session, so [] is expiry.
                    await self._reinit(st, f"empty answer to {path} means an expired session")
                    continue
                return r
            if r.kind is Kind.EXPIRED:
                await self._reinit(st, f"{r.fault} on GET")
                continue
            if r.kind is Kind.GLPI_ERROR:
                if allow_not_found and r.glpi_code == "ERROR_ITEM_NOT_FOUND":
                    return r
                raise _error(r)
            # NOT_FORWARDED or LOST: safe to repeat a read.
            transient += 1
            if transient >= MAX_ATTEMPTS:
                raise BackendError(
                    "UPSTREAM_UNAVAILABLE",
                    _one_line(f"GET {path}: {r.describe()}; gave up after {MAX_ATTEMPTS} attempts"),
                    "retry the call",
                )
            await self._sleep(BACKOFF_S[transient - 1])

    async def _confirm_empty(self, scope: Scope | None, st: _Call) -> str:
        """After an empty read: 'ok', 'expired' or 'wrong_scope' (contract section 3).

        The check runs after the read, never before: an expired token stays expired until a new
        initSession, so "alive after" proves "alive during".
        """
        r = await self._read("/getFullSession", None, None, st)
        body = r.body
        if body == [] or not isinstance(body, dict):
            return "expired" if body == [] else "wrong_scope"
        session = body.get("session")
        if not isinstance(session, dict):
            return "expired"
        if scope is None:
            return "ok"  # the session's default scope was used, so there is no scope of ours to confirm
        entity, recursive = scope
        if entity != "all":
            if session.get("glpiactive_entity") != entity:
                return "wrong_scope"
            flag = _recursive_flag(session)
            if flag is not None and bool(flag) != recursive:
                return "wrong_scope"
        return "ok"

    async def _page_through(
        self, path: str, params: dict[str, Any], scope: Scope | None, st: _Call
    ) -> tuple[list[dict[str, Any]], bool]:
        """Every page to the Content-Range total. Returns (rows, expired_mid_listing)."""
        rows: list[dict[str, Any]] = []
        start = 0
        for _ in range(_MAX_PAGES):
            page_params = {**params, "range": f"{start}-{start + self._page_size - 1}"}
            r = await self._read(path, page_params, scope, st)
            page = _rows(r.body)
            total = _parse_total(r.headers)
            if not page:
                if start == 0 and not total:
                    break  # empty: the caller verifies before calling it "none"
                if total is not None and len(rows) >= total:
                    break
                return rows, True  # [] before the total was reached: the session expired
            rows.extend(page)
            if total is None:
                if r.status == 200:
                    break  # no Content-Range on a 200: that was the whole list
            elif len(rows) >= total:
                break
            start += len(page)
        return rows, False

    async def _list(self, path: str, params: dict[str, Any], scope: Scope | None) -> ListResult:
        st = _Call()
        for _ in range(MAX_REINITS + 2):
            rows, expired_mid = await self._page_through(path, params, scope, st)
            if expired_mid:
                await self._reinit(st, f"empty page before the total of {path}")
                continue
            if rows:
                return ListResult(rows, False)  # a non-empty list is its own proof
            verdict = await self._confirm_empty(scope, st)
            if verdict == "ok":
                return ListResult([], True)
            if verdict == "expired":
                await self._reinit(st, f"empty list of {path} and getFullSession shows an expired session")
            else:
                self._scope = None  # re-set the scope on the next attempt
        raise BackendError(
            "UPSTREAM_UNAVAILABLE",
            f"could not verify an empty answer for {path} (session or scope doubt remains)",
            "retry the call; an empty list is never reported as 'none' without this check",
        )

    async def list_items(self, itemtype: str, scope: Scope, *, expand_dropdowns: bool = False) -> ListResult:
        params: dict[str, Any] = {"expand_dropdowns": "true"} if expand_dropdowns else {}
        return await self._list(f"/{itemtype}", params, scope)

    async def list_subitems(self, itemtype: str, item_id: int, subtype: str, scope: Scope) -> ListResult:
        return await self._list(f"/{itemtype}/{int(item_id)}/{subtype}", {}, scope)

    async def get_item(
        self, itemtype: str, item_id: int, scope: Scope, *, expand_dropdowns: bool = False
    ) -> dict[str, Any] | None:
        """None only on a 404. Reading by id gives current values, never proof of visibility."""
        params = {"expand_dropdowns": "true"} if expand_dropdowns else None
        r = await self._read(
            f"/{itemtype}/{int(item_id)}", params, scope, _Call(), empty_is_expiry=True, allow_not_found=True
        )
        if r.kind is Kind.GLPI_ERROR:
            return None  # _read only lets a 404 (ERROR_ITEM_NOT_FOUND) through here
        if not isinstance(r.body, dict):
            # Decision (audit 7): contract section 4 allows None only for a 404; any other non-object
            # body is an unexpected answer and must not read as "not there".
            raise BackendError("UPSTREAM_UNAVAILABLE", f"GET /{itemtype}/{int(item_id)} returned an unexpected body", "retry the call")
        return r.body

    def forget_scope(self) -> None:
        """Drop the cached scope so the next call sets its own. Used after a raw scope experiment."""
        self._scope = None

    async def get_json(self, path: str, params: dict[str, Any] | None, scope: Scope) -> Any:
        """A read that returns an object on a live session (search, listSearchOptions...).

        `[]` from such a read is always an expired session, so it is never returned as data.
        """
        r = await self._read(path, params, scope, _Call(), empty_is_expiry=True)
        return r.body

    async def search(self, itemtype: str, params: dict[str, Any], scope: Scope) -> dict[str, Any]:
        body = await self.get_json(f"/search/{itemtype}", params, scope)
        return body if isinstance(body, dict) else {}

    async def entity_tree(self, *, refresh: bool = False) -> list[EntityNode]:
        if self._tree is not None and not refresh:
            return self._tree
        try:
            result = await self.list_items("Entity", ALL_ENTITIES)
        except BackendError as exc:
            if exc.code not in ("OUT_OF_SCOPE", "GLPI_RIGHT_MISSING"):
                raise
            # Decision: a profile that cannot make "all" entities active (inventory.bot, live check
            # T7/launcher test) reads the tree under the session's default scope, which for both
            # bots is their profile's whole visible tree (recursive; observed in T7).
            self._scope = None
            result = await self._list("/Entity", {}, None)
        nodes = []
        for row in result.items:
            complete = str(row.get("completename") or row.get("name") or "")
            segs = complete.split(SEP)
            parent = row.get("entities_id")
            nodes.append(
                EntityNode(
                    id=int(row["id"]),
                    name=str(row.get("name") or segs[-1]),
                    completename=complete,
                    parent_id=int(parent) if isinstance(parent, int) and parent >= 0 and int(row["id"]) != 0 else None,
                    ancestors=tuple(segs[:-1]),
                )
            )
        self._tree = nodes
        return nodes

    async def whoami(self) -> SessionInfo:
        r = await self._read("/getFullSession", None, None, _Call())
        session = r.body.get("session") if isinstance(r.body, dict) else None
        if not isinstance(session, dict):
            return SessionInfo(False, None, None, None, {}, self.writes)
        profile = session.get("glpiactiveprofile")
        profile = profile if isinstance(profile, dict) else {}
        rights = {k: v for k, v in profile.items() if isinstance(v, int) and not isinstance(v, bool)}
        flag = _recursive_flag(session)
        entity = session.get("glpiactive_entity")
        return SessionInfo(
            alive=True,
            active_entity=entity if isinstance(entity, int) else None,
            recursive=None if flag is None else bool(flag),
            profile_name=profile.get("name") if isinstance(profile.get("name"), str) else None,
            rights=rights,
            writes=self.writes,
        )

    # -- writes ----------------------------------------------------------------------------

    async def _write(
        self,
        method: str,
        path: str,
        body: Any,
        scope: Scope,
        parse: Callable[[Resp], WriteOutcome],
        params: dict[str, Any] | None = None,
    ) -> WriteOutcome:
        """One logical write. Only a provably unsent request is retried; a lost answer is Unknown."""
        st = _Call()
        unsent = 0
        while True:
            try:
                await self._set_scope(scope, st)
            except BackendError as exc:
                return NotApplied(exc.code, exc.reason)  # nothing was sent: scope calls change no record
            try:
                await self._ensure_session()
            except BackendError as exc:
                return NotApplied(exc.code, exc.reason)  # initSession failed: the write was never sent
            r = await self._http.send(
                method,
                path,
                session_token=self._session,
                params=params,
                json=body,
                attempt=unsent + st.reinits + 1,
            )
            if r.kind is Kind.OK:
                outcome = parse(r)
                budget = CURRENT_BUDGET.get()
                if budget is not None and isinstance(outcome, Applied) and outcome.id:
                    budget.glpi_id = outcome.id  # a later failure in the tool is `unknown` WITH this id
                return outcome
            if r.kind is Kind.EXPIRED:
                try:
                    await self._reinit(st, f"{r.fault} on {method}")
                except BackendError as exc:
                    return NotApplied(exc.code, exc.reason)
                continue
            if r.kind is Kind.LOST:
                # Decision: never retried here. The write may have been committed (a dropped 504),
                # so the tool layer looks it up before anything is created again (contract 4.2).
                return Unknown(_one_line(f"{r.describe()} after {method} {path}"))
            if r.kind is Kind.GLPI_ERROR:
                err = _error(r)
                return NotApplied(err.code, err.reason, r.glpi_code)
            unsent += 1  # NOT_FORWARDED
            if unsent > MAX_WRITE_RETRIES:
                return NotApplied(
                    "UPSTREAM_UNAVAILABLE",
                    _one_line(f"{method} {path}: {r.describe()}; never forwarded, gave up after {unsent} attempts"),
                )
            await self._sleep(BACKOFF_S[unsent - 1])

    @staticmethod
    def _parse_create(r: Resp) -> WriteOutcome:
        body = r.body
        if isinstance(body, dict) and isinstance(body.get("id"), int):
            return Applied(body["id"], body)
        return Applied(None, body)

    @staticmethod
    def _parse_update(item_id: int) -> Callable[[Resp], WriteOutcome]:
        def parse(r: Resp) -> WriteOutcome:
            # 200 [{"<id>": true, "message": ""}]; a false value is GLPI refusing this item.
            entry = r.body[0] if isinstance(r.body, list) and r.body and isinstance(r.body[0], dict) else None
            if entry is not None and entry.get(str(item_id)) is False:
                return NotApplied("INTERNAL", _one_line(f"GLPI did not apply the update: {entry.get('message', '')}"), "UPDATE_FALSE")
            return Applied(item_id, r.body)

        return parse

    async def create(self, itemtype: str, payload: dict[str, Any], scope: Scope) -> WriteOutcome:
        return await self._write("POST", f"/{itemtype}", {"input": payload}, scope, self._parse_create)

    async def update(self, itemtype: str, item_id: int, payload: dict[str, Any], scope: Scope) -> WriteOutcome:
        return await self._write(
            "PUT", f"/{itemtype}/{int(item_id)}", {"input": payload}, scope, self._parse_update(int(item_id))
        )

    async def delete(self, itemtype: str, item_id: int, scope: Scope, *, purge: bool) -> WriteOutcome:
        # Tests only (contract section 11): no tool deletes anything.
        params = {"force_purge": "true"} if purge else None
        return await self._write(
            "DELETE", f"/{itemtype}/{int(item_id)}", None, scope, lambda r: Applied(int(item_id), r.body), params
        )

    # -- live checks -----------------------------------------------------------------------

    async def raw(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        scope: Scope | None = None,
    ) -> Resp:
        """One request with the session and scope handled, returning the classified response as is.

        For the live checks only (contract section 10), which need to see 4xx bodies the tools hide.
        Retries a lost or unsent request up to the read limit for GETs; sends other methods once.
        """
        st = _Call()
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if scope is not None:
                await self._set_scope(scope, st)
            await self._ensure_session()
            r = await self._http.send(
                method, path, session_token=self._session, params=params, json=json, attempt=attempt
            )
            if r.kind is Kind.EXPIRED:
                await self._reinit(st, f"{r.fault} on raw {method}")
                continue
            if method == "GET" and r.kind in (Kind.NOT_FORWARDED, Kind.LOST) and attempt < MAX_ATTEMPTS:
                await self._sleep(BACKOFF_S[attempt - 1])
                continue
            return r
        return r
