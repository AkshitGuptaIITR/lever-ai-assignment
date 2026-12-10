"""Shared helpers for the live checks: connect as a role, scratch records, cleanup, safe printing.

Scratch records only (design section 5.4): names `zz-p3-<8 hex>`, computer serials
`ZZTEST-<8 hex>`; every one is removed in `finally`. Seed records are never touched.
"""

from __future__ import annotations

import secrets as _secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agents.common.transcript import mask, secret_values
from mcp_server.backend.base import Applied, NotApplied, Scope, Unknown
from mcp_server.backend.legacy_rest import LegacyRestBackend
from mcp_server.config import Config, load_credentials
from mcp_server.logsetup import JsonlLog

ENTITY_OF_ROLE = {"onboarding": "Root", "inventory": "Root > Acme > India > Engineering"}
SCOPE_OF_ROLE: dict[str, Scope] = {"onboarding": (0, True), "inventory": (4, True)}
ENGINEERING = 4  # the seed's entity id for Root > Acme > India > Engineering (live checks only)

_SECRETS = secret_values()


def say(text: str = "") -> None:
    """Print through the secret mask. Checks print facts, never tokens, headers or bodies of auth calls."""
    print(mask(text, _SECRETS), flush=True)


def scratch_name() -> str:
    return f"zz-p3-{_secrets.token_hex(4)}"


def scratch_serial() -> str:
    return f"ZZTEST-{_secrets.token_hex(4)}"


def pick(row: dict[str, Any] | None, *keys: str) -> dict[str, Any]:
    return {k: (row or {}).get(k) for k in keys}


@dataclass
class Result:
    verdict: str  # PASS | FAIL | INCONCLUSIVE
    meaning: str  # what it means for the design, in one or two sentences


@dataclass
class Ctx:
    log_dir: Path
    backends: dict[str, LegacyRestBackend] = field(default_factory=dict)
    cleanup_items: list[tuple[str, str, int]] = field(default_factory=list)  # (role, itemtype, id)

    async def backend(self, role: str) -> LegacyRestBackend:
        if role not in self.backends:
            cfg = Config(role=role, entity_path=ENTITY_OF_ROLE[role])
            creds = load_credentials(role)
            log = JsonlLog(self.log_dir / f"live-checks-{role}.jsonl", secrets=creds.secrets())
            backend = LegacyRestBackend(cfg, creds, log)
            await backend.open()
            self.backends[role] = backend
        return self.backends[role]

    def remember(self, role: str, itemtype: str, item_id: int) -> None:
        self.cleanup_items.append((role, itemtype, item_id))

    async def create_scratch(
        self, role: str, itemtype: str, payload: dict[str, Any], scope: Scope, *, cleanup_role: str | None = None
    ) -> int | None:
        """Create one scratch record; if the answer was lost, find it by name before giving up."""
        backend = await self.backend(role)
        outcome = await backend.create(itemtype, payload, scope)
        if isinstance(outcome, Applied) and outcome.id:
            self.remember(cleanup_role or role, itemtype, outcome.id)
            return outcome.id
        if isinstance(outcome, Unknown):
            found = await backend.list_items(itemtype, scope)
            key = "name" if "name" in payload else "serial"
            for row in found.items:
                if row.get(key) == payload.get(key):
                    self.remember(cleanup_role or role, itemtype, int(row["id"]))
                    return int(row["id"])
        say(f"  (could not create scratch {itemtype}: {type(outcome).__name__} {getattr(outcome, 'reason', '')})")
        return None

    async def cleanup(self) -> None:
        # Newest first, so children go before parents. Each purge goes through the role that holds
        # the delete right (the Ticket cleanup runs as onboarding.bot).
        for role, itemtype, item_id in reversed(self.cleanup_items):
            backend = await self.backend(role)
            scope = SCOPE_OF_ROLE[role]
            status = "NOT removed"
            for _ in range(3):
                outcome = await backend.delete(itemtype, item_id, scope, purge=True)
                if isinstance(outcome, Applied):
                    status = "removed"
                    break
                if isinstance(outcome, Unknown):
                    # The answer was lost, so the delete may have been committed: look before repeating it.
                    if await backend.get_item(itemtype, item_id, scope) is None:
                        status = "removed (the delete answer was lost; a read now finds nothing)"
                        break
                    continue
                status = f"NOT removed ({type(outcome).__name__}: {getattr(outcome, 'reason', '')})"
                break
            say(f"  cleanup {itemtype} #{item_id} as {role}: {status}")
        self.cleanup_items.clear()

    async def close(self) -> None:
        for backend in self.backends.values():
            await backend.close()
