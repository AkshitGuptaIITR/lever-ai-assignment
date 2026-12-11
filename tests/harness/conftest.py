from __future__ import annotations

import pytest

from agents.agent_b.csvfile import CsvRow
from agents.agent_b.planner import Computer, LocationValue, Plan, ValueMaps, build_plan

PATH = "Root > Acme > India > Engineering"


@pytest.fixture
def tiny_plan() -> Plan:
    """A small synthetic plan (harness tests must not depend on the seed): two updates and one ticket."""
    computers = [Computer(1, "PC-1", "S1", 2, 9, 0), Computer(2, "PC-2", "S2", 1, 9, 0)]
    maps = ValueMaps(states={"In use": 2, "Certified 2026-Q4": 1}, locations={"Lab": LocationValue(9, "in")}, users={})
    rows = [
        CsvRow(4, "S1", None, "Lab", None, "Certified", None),
        CsvRow(5, "S2", None, "Lab", None, "In use", None),
        CsvRow(6, "NOPE", None, None, None, "In use", None),
    ]
    return build_plan(4, PATH, rows, computers, maps)
