"""The per-call tool budget (contract section 4.1), visible to the backend through a context var."""

from __future__ import annotations

import time
from contextvars import ContextVar
from dataclasses import dataclass, field


@dataclass
class Budget:
    """The longest one tool call may take.

    `write_sent` is set by the HTTP layer the moment a write request leaves the process, and is
    cleared again if the answer proves the request was never forwarded. It decides what a budget
    overrun means: UPSTREAM_UNAVAILABLE before a write was sent, `unknown` after it.
    """

    seconds: float
    started: float = field(default_factory=time.monotonic)
    write_sent: bool = False
    # The id of the record the last forwarded write created or changed, once known. A failure after the
    # write (a readback that cannot list, the budget running out) is `unknown` and must carry it.
    glpi_id: int | None = None

    def remaining(self) -> float:
        return max(0.0, self.seconds - (time.monotonic() - self.started))


# Decision: a context var, not a parameter threaded through every backend call. The wrapper sets
# it once per tool call, and the HTTP layer (the only place that knows a write left) reads it.
CURRENT_BUDGET: ContextVar[Budget | None] = ContextVar("current_budget", default=None)
