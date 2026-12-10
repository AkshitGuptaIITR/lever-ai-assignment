"""Shared fixtures: the seed snapshot (built from the seed dump and the docs/findings.md tables)
and the repo's own inventory.csv. Seed ids and counts live here and in golden/, never in agent code."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agents.agent_b.csvfile import read_csv
from agents.agent_b.planner import Computer, LocationValue, ValueMaps

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = Path(__file__).parent / "fixtures" / "seed_snapshot.json"


@pytest.fixture(scope="session")
def snapshot() -> dict:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def computers(snapshot) -> list[Computer]:
    return [Computer(**c) for c in snapshot["computers"]]


@pytest.fixture(scope="session")
def csv_file():
    return read_csv(ROOT / "inventory.csv")


def make_maps(snapshot: dict, *, t1_proves: bool, with_kiran: bool = False) -> ValueMaps:
    # Berlin Office is the one location outside the session entity (findings.md, Locations).
    def scope(name: str) -> str:
        if not t1_proves:
            return "unproven"
        return "out" if name == "Berlin Office" else "in"

    users = dict(snapshot["users"])
    if with_kiran:
        users["kiran.naidu"] = 35
    return ValueMaps(
        states=dict(snapshot["states"]),
        locations={n: LocationValue(i, scope(n)) for n, i in snapshot["locations"].items()},
        users=users,
    )


@pytest.fixture
def maps_proves(snapshot) -> ValueMaps:
    return make_maps(snapshot, t1_proves=True)


@pytest.fixture
def maps_fail_closed(snapshot) -> ValueMaps:
    return make_maps(snapshot, t1_proves=False)
