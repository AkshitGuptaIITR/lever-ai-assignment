"""Entity paths: normalisation, the subtree check, and the cached tree (contract section 2).

The subtree check is pure string work on purpose: a path outside the session subtree must be
refused before any GLPI call, even when the path names nothing at all (golden 08: 0 proxy calls).
"""

from __future__ import annotations

from typing import Awaitable, Callable

from mcp_server.backend.base import BackendError, EntityNode

SEP = " > "
# Decision: the input spelling of the root is `Root`, and GLPI's is `Root entity`. Only this first
# segment is mapped. Every other segment must match exactly (case-sensitive, no trimming), so
# `India > Eng` can never resolve to `India > Engineering`.
INPUT_ROOT = "Root"
GLPI_ROOT = "Root entity"


def split_path(path: str) -> list[str]:
    """Split an input path. Only the outer whitespace of the whole cell is trimmed."""
    return path.strip().split(SEP)


def to_input_path(completename: str) -> str:
    """GLPI's `Root entity > Acme` -> the input spelling `Root > Acme`."""
    segs = completename.split(SEP)
    if segs and segs[0] == GLPI_ROOT:
        segs[0] = INPUT_ROOT
    return SEP.join(segs)


def to_glpi_path(path: str) -> str:
    segs = split_path(path)
    if segs and segs[0] == INPUT_ROOT:
        segs[0] = GLPI_ROOT
    return SEP.join(segs)


def normalise(path: str) -> str:
    return SEP.join(split_path(path))


def is_within(path: str, session_path: str) -> bool:
    """True when `path` is the session entity or lies below it. Exact segments, no GLPI call."""
    target, root = split_path(path), split_path(session_path)
    return target[: len(root)] == root


def check_in_scope(path: str, session_path: str) -> str:
    """Return the normalised path, or raise OUT_OF_SCOPE before anything touches GLPI."""
    if not path or not path.strip():
        raise BackendError("MISSING_REQUIRED_FIELD", "entity_path is blank", "give a path such as 'Root > Acme'", {"fields": ["entity_path"]})
    if not is_within(path, session_path):
        raise BackendError(
            "OUT_OF_SCOPE",
            f"entity '{normalise(path)}' is outside this session's entity '{session_path}'",
            f"use '{session_path}' or an entity below it; a different tenant needs a session started for it",
            {"session_entity": session_path},
        )
    return normalise(path)


def node_path(node: EntityNode) -> str:
    return to_input_path(node.completename)


class EntityDirectory:
    """The tree cache: refreshed once when a path does not resolve, then the path is refused."""

    def __init__(self, session_path: str, fetch: Callable[..., Awaitable[list[EntityNode]]]) -> None:
        self.session_path = normalise(session_path)
        self._fetch = fetch
        self._nodes: list[EntityNode] = []

    async def load(self, *, refresh: bool = False) -> list[EntityNode]:
        self._nodes = await self._fetch(refresh=refresh)
        return self._nodes

    def _find(self, path: str) -> EntityNode | None:
        for node in self._nodes:
            if node_path(node) == path:
                return node
        return None

    def candidates(self, path: str) -> list[str]:
        """Close paths worth *naming* in a hint. They are never used on the caller's behalf."""
        segs = split_path(path)
        last = segs[-1].lower()
        parent = SEP.join(segs[:-1])
        out = []
        for node in self._nodes:
            p = node_path(node)
            if not is_within(p, self.session_path):
                continue
            psegs = split_path(p)
            same_parent = SEP.join(psegs[:-1]) == parent
            close = psegs[-1].lower().startswith(last) or last.startswith(psegs[-1].lower())
            if same_parent and close:
                out.append(p)
        return sorted(out)

    async def resolve(self, path: str) -> EntityNode:
        """Scope check (no GLPI call), then an exact lookup, refreshing the tree once on a miss."""
        norm = check_in_scope(path, self.session_path)
        node = self._find(norm)
        if node is None:
            await self.load(refresh=True)
            node = self._find(norm)
        if node is None:
            near = self.candidates(norm)
            hint = f"did you mean: {', '.join(near)}?" if near else "list_entity_tree shows the entities that exist"
            raise BackendError("NOT_FOUND", f"entity '{norm}' does not exist in scope", hint, {"candidates": near})
        return node

    def by_id(self, entity_id: int) -> EntityNode | None:
        return next((n for n in self._nodes if n.id == entity_id), None)

    def path_of(self, entity_id: int) -> str | None:
        """The input-spelling path of an entity id, or None when this session cannot see that entity."""
        node = self.by_id(entity_id)
        return node_path(node) if node else None

    def ancestor_ids(self, node: EntityNode) -> list[int]:
        """Ids of the ancestors this session can see (an inventory session sees none above its entity)."""
        by_name = {n.completename: n.id for n in self._nodes}
        out = []
        for i in range(1, len(node.ancestors) + 1):
            found = by_name.get(SEP.join(node.ancestors[:i]))
            if found is not None:
                out.append(found)
        return out

    def children_of(self, entity_id: int) -> list[EntityNode]:
        return [n for n in self._nodes if n.parent_id == entity_id]

    def in_session_subtree(self, entity_id: Any) -> bool:
        """True only for an entity inside this session's subtree (the session entity included)."""
        try:
            return int(entity_id) in {n.id for n in self.subtree()}
        except (TypeError, ValueError):
            return False

    def subtree(self) -> list[EntityNode]:
        return sorted(
            (n for n in self._nodes if is_within(node_path(n), self.session_path)), key=node_path
        )
