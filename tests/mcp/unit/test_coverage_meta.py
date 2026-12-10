"""Gate criteria of contract section 11, checked from what the suite really did (not from names in the source).

A tool counts as covered when a real tool handler answered `ok` for it in a test that went through the real
wrapper (unit: the World fixture over MockGlpi; live: the in-process server over the proxy). A FakeClient, a
TOOL_NOT_AVAILABLE or a validation refusal does not count. This file runs last (tests/mcp/conftest.py), and it
only makes sense after the whole suite ran: run a subset and it will say which tools it did not see.
"""

from __future__ import annotations

import pytest

from mcp_server.roles import WRITE_TOOLS
from mcp_server.tools.registry import REGISTRY
from tests.mcp.recording import EXERCISED


def test_all_18_tools_exist_and_each_answered_ok_in_a_unit_test():
    assert len(REGISTRY) == 18
    missing = sorted(set(REGISTRY) - EXERCISED["unit"])
    assert missing == [], f"no unit test got an ok answer from: {missing}"


@pytest.mark.live
def test_all_7_write_tools_answered_ok_in_a_live_test():
    assert len(WRITE_TOOLS) == 7
    missing = sorted(set(WRITE_TOOLS) - EXERCISED["live"])
    assert missing == [], f"no live test got an ok answer from: {missing}"
