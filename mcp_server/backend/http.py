"""One async httpx client, and the one place a response is classified (design section 3.3).

Classes:
  OK            200, 201, 206, 207
  NOT_FORWARDED the proxy answered before forwarding: injected_502, or its expired-token 401; or
                the connection never opened. A retry is always safe.
  EXPIRED       a 401 ERROR_SESSION_TOKEN_INVALID in either form: the proxy's object (never
                forwarded) or GLPI's array. Re-init, restore the scope, retry.
  LOST          the answer is missing or untrustworthy: injected_timeout (GLPI committed the
                write), upstream_timeout, upstream_unreachable, our own timeout, a GLPI 5xx.
                For a write this means `unknown`.
  GLPI_ERROR    any other GLPI error array, with its code and message.

A `200 []` is classified OK here. What it means depends on the request (contract section 4.1),
so the caller decides.
"""

from __future__ import annotations

import asyncio
import enum
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx

from mcp_server.budget import CURRENT_BUDGET
from mcp_server.logsetup import JsonlLog

# Decision: longer than the proxy's 120 s upstream timeout plus its largest injected delay (6 s),
# so a timeout in our own client is a real surprise and not a race against the proxy.
READ_TIMEOUT_S = 130.0

_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
# These change no record, so they are neither counted in `writes` nor treated as unknown (delta 1).
_NOT_RECORD_WRITES = ("/initSession", "/killSession", "/changeActiveEntities")


class Kind(enum.Enum):
    OK = "ok"
    NOT_FORWARDED = "not_forwarded"
    EXPIRED = "expired"
    LOST = "lost"
    GLPI_ERROR = "glpi_error"


@dataclass
class Resp:
    kind: Kind
    status: int | None
    body: Any = None
    headers: dict[str, str] = field(default_factory=dict)
    fault: str = ""  # a short label for the log and for reasons, never a body or a header value
    glpi_code: str = ""
    glpi_message: str = ""

    def describe(self) -> str:
        """One sanitised line naming the fault, for `reason` fields (design section 3.7)."""
        return f"{self.status if self.status is not None else 'no response'} {self.fault}".strip()


def _json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def classify(response: httpx.Response) -> Resp:
    status = response.status_code
    body = _json(response)
    headers = {k.lower(): v for k, v in response.headers.items()}
    base = dict(status=status, body=body, headers=headers)
    proxy_error = body.get("error") if isinstance(body, dict) else None

    if status in (200, 201, 206, 207):
        return Resp(Kind.OK, fault="ok", **base)
    if status == 502 and proxy_error == "injected_502":
        return Resp(Kind.NOT_FORWARDED, fault="injected_502", **base)
    if status in (502, 504) and isinstance(proxy_error, str):
        # injected_timeout, upstream_timeout, upstream_unreachable
        return Resp(Kind.LOST, fault=proxy_error, **base)
    if status == 401 and proxy_error == "ERROR_SESSION_TOKEN_INVALID":
        return Resp(Kind.EXPIRED, fault="expired_proxy_401", **base)
    if isinstance(body, list) and body and isinstance(body[0], str) and body[0].startswith("ERROR"):
        code = body[0]
        message = str(body[1]) if len(body) > 1 else ""
        if code == "ERROR_SESSION_TOKEN_INVALID":
            return Resp(Kind.EXPIRED, fault="expired_glpi_401", glpi_code=code, glpi_message=message, **base)
        if status >= 500:
            return Resp(Kind.LOST, fault="glpi_5xx", glpi_code=code, glpi_message=message, **base)
        return Resp(Kind.GLPI_ERROR, fault="glpi_error", glpi_code=code, glpi_message=message, **base)
    if status >= 500:
        return Resp(Kind.LOST, fault="glpi_5xx", **base)
    # An unrecognised 4xx with no GLPI error array: report it as a GLPI error we cannot name.
    return Resp(Kind.GLPI_ERROR, fault=f"http_{status}", glpi_code="ERROR_UNRECOGNISED", **base)


def is_record_write(method: str, path: str) -> bool:
    return method in _WRITE_METHODS and not path.endswith(_NOT_RECORD_WRITES)


class GlpiHttp:
    def __init__(
        self,
        root_url: str,
        app_token: str,
        log: JsonlLog,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_s: float = READ_TIMEOUT_S,
    ) -> None:
        self._root = root_url.rstrip("/")
        # Decision: legacy API only (findings.md "API"); the prefix lives here so paths elsewhere
        # are plain itemtype paths and a future /api.php backend replaces this class, not the callers.
        self._base = self._root + "/apirest.php"
        self._app_token = app_token
        self._log = log
        self._client = httpx.AsyncClient(
            transport=transport, timeout=httpx.Timeout(timeout_s, connect=10.0), follow_redirects=False
        )
        self.writes = 0  # contract section 4: record writes forwarded to GLPI

    async def aclose(self) -> None:
        await self._client.aclose()

    async def health(self) -> dict[str, Any] | None:
        """GET /_proxy/health: evidence that the traffic goes through the proxy (contract section 2)."""
        try:
            response = await self._client.get(f"{self._root}/_proxy/health")
            body = _json(response)
        except httpx.HTTPError:
            return None
        return body if isinstance(body, dict) else None

    async def send(
        self,
        method: str,
        path: str,
        *,
        session_token: str | None = None,
        user_token: str | None = None,
        params: dict[str, Any] | None = None,
        json: Any = None,
        attempt: int = 1,
    ) -> Resp:
        """Send one request and classify the answer. Never raises for a transport problem."""
        headers = {"App-Token": self._app_token}
        if session_token:
            headers["Session-Token"] = session_token
        if user_token:
            headers["Authorization"] = f"user_token {user_token}"
        record_write = is_record_write(method, path)
        budget = CURRENT_BUDGET.get()
        previous_flag = budget.write_sent if budget else False
        if record_write and budget:
            # Conservative: from here the write may have left. Cleared below if provably not.
            budget.write_sent = True
        t0 = time.monotonic()
        try:
            response = await self._client.request(
                method, f"{self._base}{path}", headers=headers, params=params, json=json
            )
            resp = classify(response)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            # Decision: a connection that never opened never carried the request, so this is safe
            # to retry even for a write.
            resp = Resp(Kind.NOT_FORWARDED, None, fault="connect_failed")
        except httpx.TimeoutException:
            resp = Resp(Kind.LOST, None, fault="client_timeout")
        except httpx.RequestError as exc:
            # Decision (audit 5): TransportError plus DecodingError and TooManyRedirects. The answer is
            # missing or untrustworthy, so a write is `unknown`, never "not applied".
            resp = Resp(Kind.LOST, None, fault=f"transport_{type(exc).__name__}")
        except asyncio.CancelledError:
            if record_write:
                # Decision (audit 6): a write cancelled in flight may have left. Count and log it as sent,
                # so "at most one PUT per op" in the log is honest, and leave budget.write_sent set.
                self.writes += 1
                self._log.emit("write_forwarded", method=method, itemtype=_itemtype(path), id=_item_id(path))
            raise
        forwarded = record_write and resp.kind is not Kind.NOT_FORWARDED and not (
            resp.kind is Kind.EXPIRED and resp.fault == "expired_proxy_401"
        )
        if record_write:
            if forwarded:
                self.writes += 1
                self._log.emit("write_forwarded", method=method, itemtype=_itemtype(path), id=_item_id(path))
            elif budget:
                budget.write_sent = previous_flag
        self._log.emit(
            "http",
            method=method,
            path=urlsplit(path).path,
            status=resp.status,
            fault=resp.fault,
            attempt=attempt,
            ms=round((time.monotonic() - t0) * 1000),
        )
        return resp


def _segments(path: str) -> list[str]:
    return [s for s in urlsplit(path).path.split("/") if s]


def _itemtype(path: str) -> str | None:
    segs = _segments(path)
    return segs[0] if segs else None


def _item_id(path: str) -> int | None:
    segs = _segments(path)
    return int(segs[1]) if len(segs) > 1 and segs[1].isdigit() else None
