"""The GlpiBackend interface and its value types (contract section 4).

# Decision: the methods are async (one async httpx client; the server is an asyncio app). The
# contract's Protocol sketch is sync for readability. Agents never see this interface: they use
# ToolClient, which is sync. The scope parameters are explicit because "every backend call sets
# the scope it needs" (contract section 2).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, Union

# A scope is (entity id, recursive). Decision: the id "all" means every entity the profile can
# see; the backend uses it only to read the entity tree at startup, before the session entity is
# resolved (resolving needs a tree, and the tree needs a scope).
Scope = tuple[Union[int, str], bool]


class BackendError(Exception):
    """A read-side refusal raised inside the backend or a tool helper.

    The wrapper turns it into a `refused` envelope, so a tool never needs a try/except for it.
    The message is one sanitised line and never holds a token, header or body.
    """

    def __init__(self, code: str, reason: str, resolve_hint: str = "", details: dict[str, Any] | None = None):
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.resolve_hint = resolve_hint
        self.details = details or {}


@dataclass(frozen=True)
class EntityNode:
    id: int
    name: str
    completename: str  # GLPI's own spelling: "Root entity > Acme > India"
    parent_id: int | None
    ancestors: tuple[str, ...]  # names from the root down, excluding this node


@dataclass(frozen=True)
class SessionInfo:
    alive: bool
    active_entity: int | None
    recursive: bool | None
    profile_name: str | None
    rights: dict[str, int]  # the active profile's integer rights, e.g. {"location": 23}
    writes: int  # write requests this process forwarded to GLPI (contract section 4)


@dataclass(frozen=True)
class ListResult:
    items: list[dict[str, Any]]
    # True only for an empty list whose session was alive after the read, whose scope was the one
    # the call set, and which GLPI did not answer with an error (contract section 3).
    empty_verified: bool = False


@dataclass(frozen=True)
class Applied:
    id: int | None
    body: Any = None


@dataclass(frozen=True)
class NotApplied:
    # A refusal code (contract section 3). UPSTREAM_UNAVAILABLE here means the write was provably
    # never forwarded and the retries are used up. Anything GLPI itself rejected carries its raw
    # code in `glpi_code`, so a tool can tell "login already used" from a generic failure.
    code: str
    reason: str
    glpi_code: str = ""


@dataclass(frozen=True)
class Unknown:
    reason: str
    details: dict[str, Any] = field(default_factory=dict)


WriteOutcome = Union[Applied, NotApplied, Unknown]


class GlpiBackend(Protocol):
    async def open(self) -> None: ...
    async def close(self) -> None: ...
    async def whoami(self) -> SessionInfo: ...
    async def entity_tree(self, *, refresh: bool = False) -> list[EntityNode]: ...
    async def list_items(
        self, itemtype: str, scope: Scope, *, expand_dropdowns: bool = False
    ) -> ListResult: ...
    async def list_subitems(self, itemtype: str, item_id: int, subtype: str, scope: Scope) -> ListResult: ...
    async def get_item(
        self, itemtype: str, item_id: int, scope: Scope, *, expand_dropdowns: bool = False
    ) -> dict[str, Any] | None: ...
    async def create(self, itemtype: str, payload: dict[str, Any], scope: Scope) -> WriteOutcome: ...
    async def update(self, itemtype: str, item_id: int, payload: dict[str, Any], scope: Scope) -> WriteOutcome: ...
    async def delete(self, itemtype: str, item_id: int, scope: Scope, *, purge: bool) -> WriteOutcome: ...
