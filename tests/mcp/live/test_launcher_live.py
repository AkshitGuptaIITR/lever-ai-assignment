"""Step 3.2d live: the launcher starts a real server child behind the proxy (proxy on)."""

from __future__ import annotations

import json
import subprocess
import urllib.request

import pytest

from mcp_server.client import ConnectError, connect
from mcp_server.roles import ROLE_TOOLS
from mcp_server.version import REPO_ROOT

pytestmark = pytest.mark.live

ENTITY = {"onboarding": "Root > Acme", "inventory": "Root > Acme > India > Engineering"}


@pytest.mark.parametrize("role", ["onboarding", "inventory"])
def test_connect_launches_the_server_lists_the_role_map_and_stops_it(tmp_path, role):
    log = tmp_path / f"{role}.jsonl"
    client = connect(role, ENTITY[role], log_file=log)
    try:
        assert sorted(client.list_tools()) == sorted(ROLE_TOOLS[role])
        other = "ensure_user" if role == "inventory" else "update_computer"
        assert client.call(other, {})["code"] == "TOOL_NOT_AVAILABLE"
    finally:
        client.close()
    events = [json.loads(x) for x in log.read_text().splitlines()]
    started = [e for e in events if e["event"] == "startup"]
    assert len(started) == 1 and started[0]["seed_fingerprint"] and started[0]["role"] == role
    assert events[-1]["event"] == "shutdown"  # the server exited cleanly when stdin closed


def test_the_launched_server_reports_the_git_commit_at_version(tmp_path):
    client = connect("onboarding", ENTITY["onboarding"], log_file=tmp_path / "v.jsonl")
    try:
        url = client.url
        with urllib.request.urlopen(f"{url}/version", timeout=10) as r:
            body = json.loads(r.read())
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()
        assert body["commit"] == head
    finally:
        client.close()


def test_connect_to_an_entity_that_does_not_exist_fails_closed(tmp_path):
    with pytest.raises(ConnectError) as err:
        connect("onboarding", "Root > Acme > Nowhere", log_file=tmp_path / "bad.jsonl")
    assert "exited with code 3 " in str(err.value)  # a clean startup failure, not an interpreter crash
