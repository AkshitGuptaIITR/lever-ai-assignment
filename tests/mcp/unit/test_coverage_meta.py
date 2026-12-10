"""Gate criteria of contract section 11, checked mechanically: a tool without a test cannot be added silently."""

from __future__ import annotations

import re
from pathlib import Path

from mcp_server.roles import WRITE_TOOLS
from mcp_server.tools.registry import REGISTRY

ROOT = Path(__file__).resolve().parents[1]


def _calls(folder: str) -> set[str]:
    found: set[str] = set()
    for path in (ROOT / folder).glob("test_*.py"):
        found |= set(re.findall(r'\.call\(\s*"([a-z_]+)"', path.read_text(encoding="utf-8")))
        found |= set(re.findall(r'run_tool\([^,]+,\s*"([a-z_]+)"', path.read_text(encoding="utf-8")))
    return found


def test_all_18_tools_exist_and_each_has_a_unit_test_that_calls_it():
    assert len(REGISTRY) == 18
    missing = sorted(set(REGISTRY) - _calls("unit"))
    assert missing == [], f"no unit test calls: {missing}"


def test_all_7_write_tools_have_a_live_test_that_calls_them():
    assert len(WRITE_TOOLS) == 7
    # The live tests go through a shared helper, so the tool name appears as a string argument.
    text = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "live").glob("test_*.py"))
    missing = sorted(t for t in WRITE_TOOLS if f'"{t}"' not in text)
    assert missing == [], f"no live test calls: {missing}"
