"""Agent B end to end against the REAL tool bodies (mcp_server.app.run_tool) over the MCP team's MockGlpi.

No network and no proxy: this is the check that the adapters and the runner read what the real tools return, not
what my own fake returns. It is NOT a live run. MockGlpi is not a GLPI emulator (no entity visibility, no rights)."""

from __future__ import annotations

import asyncio
import io
import json

import pytest

from agents.agent_b.runner import Config, run
from mcp_server.app import run_tool
from tests.mcp.unit.conftest import World

ENTITY = "Root > Acme > India > Engineering"
CSV = """# Entity: Root > Acme > India > Engineering
Serial*,Asset name,Location,User,State*,Notes
5CG2307X13,ENG-LT-001,Floor 3 Lab,nisha.menon,Certified,
SN10,ENG-LT-002,Floor 4 Lab,aditya.kulkarni,In use,
DUP,ENG-LT-004,Floor 3 Lab,,In use,
NOPE123,ENG-LT-099,Floor 3 Lab,,In use,
SN100,ENG-LT-003,Floor 3 Lab,,Missing,
"""


class RealClient:
    """A ToolClient over the real tool wrapper, so Agent B sees exactly the envelopes the server produces."""

    def __init__(self, world):
        self.world = world
        self.calls: list[tuple[str, dict]] = []

    def list_tools(self):
        return []

    def call(self, tool, args):
        self.calls.append((tool, args))
        return asyncio.run(run_tool(self.world.app, tool, args or {}))

    def close(self):
        pass


@pytest.fixture
def world(tmp_path):
    return World(tmp_path, "inventory", ENTITY)


def go(tmp_path, world, answer, client=None):
    csv = tmp_path / "inv.csv"
    csv.write_text(CSV, encoding="utf-8")
    client = client or RealClient(world)
    cfg = Config(csv_path=csv, state_dir=tmp_path / "state", transcripts_dir=tmp_path / "transcripts", reports_dir=tmp_path / "reports",
                 logs_dir=tmp_path / "logs", entity=ENTITY, answer=answer)
    err = io.StringIO()
    code = run(cfg, lambda role, entity, *, log_file: client, stdin=None, stdout=io.StringIO(), stderr=err)
    return code, client, err.getvalue()


def checkpoint(tmp_path):
    (p,) = (tmp_path / "state" / "agent-b").glob("*.json")
    return json.loads(p.read_text(encoding="utf-8"))


def test_decline_plans_from_the_real_tools_and_writes_nothing(tmp_path, world):
    code, client, err = go(tmp_path, world, "no")
    assert code == 2, err
    cp = checkpoint(tmp_path)
    kinds = sorted(o["kind"] if o["kind"] == "update_computer" else o["ticket_kind"] for o in cp["plan"])
    # ENG-LT-001: Floor 3 Lab already set so only the state changes; DUP is a duplicate serial; NOPE123 is unknown;
    # SN100 says Missing, which has no GLPI state.
    assert "update_computer" in kinds and "duplicate_serial" in kinds and "unknown_serial" in kinds and "unmapped_state" in kinds, kinds
    assert world.mock.count("PUT", "/Computer/1") == 0 and not [c for c in client.calls if c[0] in ("update_computer", "ensure_discrepancy_ticket")]


def test_yes_run_applies_through_the_real_tools_and_a_rerun_changes_nothing(tmp_path, world):
    code, client, err = go(tmp_path, world, "yes")
    assert code == 0, err
    cp = checkpoint(tmp_path)
    assert all(v["status"] in ("applied", "matched_existing", "followup_added", "already_applied") for v in cp["ops"].values()), cp["ops"]
    assert world.mock.count("PUT", "/Computer/1") == 1  # ENG-LT-001: In use -> Certified 2026-Q4
    tickets = [c for c in client.calls if c[0] == "ensure_discrepancy_ticket"]
    assert tickets
    assert len(world.mock.data["Ticket"]) == 4  # the seed ticket and one per kind
    before = (world.mock.count("PUT", "/Computer/1"), len(world.mock.data["Ticket"]))
    code2, _, err2 = go(tmp_path, world, "yes")
    assert code2 == 0, err2
    assert (world.mock.count("PUT", "/Computer/1"), len(world.mock.data["Ticket"])) == before  # no double update, no duplicate ticket


class Kill(BaseException):
    """A simulated hard kill (BaseException, so no `except Exception` in agent code can swallow it)."""


class KillingClient(RealClient):
    """Kills the process right after the n-th write tool has returned (before the agent can checkpoint it)."""

    def __init__(self, world, kill_after_write: int):
        super().__init__(world)
        self.left = kill_after_write

    def call(self, tool, args):
        env = super().call(tool, args)
        if tool in ("update_computer", "ensure_discrepancy_ticket"):
            self.left -= 1
            if self.left == 0:
                raise Kill()
        return env


@pytest.mark.parametrize("nth", [1, 2, 3, 4, 5])
def test_kill_right_after_a_real_write_then_restart_duplicates_nothing(nth, tmp_path, world):
    # The window between the server's committed write and the agent's checkpoint, on each of the 5 ops of this plan.
    with pytest.raises(Kill):
        go(tmp_path, world, "yes", client=KillingClient(world, nth))
    puts_before = {i: world.mock.count("PUT", f"/Computer/{i}") for i in (1, 2)}
    code, _, err = go(tmp_path, world, "yes")
    assert code == 0, err
    cp = checkpoint(tmp_path)
    assert len(cp["ops"]) == 5 and all(v["status"] in ("applied", "already_applied", "matched_existing") for v in cp["ops"].values()), cp["ops"]
    for i in (1, 2):  # a computer is PUT once in total, never again after the restart
        assert world.mock.count("PUT", f"/Computer/{i}") == 1, (i, puts_before)
    new = [t for t in world.mock.data["Ticket"] if t["id"] != 1]  # id 1 is the seed ticket
    assert len(new) == 3 and len({t["name"] for t in new}) == 3  # one ticket per kind, none duplicated
