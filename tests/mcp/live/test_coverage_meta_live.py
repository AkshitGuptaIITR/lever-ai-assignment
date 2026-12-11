"""Gate criterion of contract section 11: all 7 write tools answered `ok` in a live test.

Counts only calls that went through a RecordingClient on the real server (tests/mcp/recording.py). It runs last
(tests/mcp/conftest.py) and needs the live write-tool tests to have run in the same session.
"""

from __future__ import annotations

import pytest

from mcp_server.roles import WRITE_TOOLS
from tests.mcp.recording import EXERCISED

pytestmark = pytest.mark.live


def test_all_7_write_tools_answered_ok_in_a_live_test():
    assert len(WRITE_TOOLS) == 7
    missing = sorted(set(WRITE_TOOLS) - EXERCISED["live"])
    assert missing == [], f"no live test got an ok answer from: {missing}"
