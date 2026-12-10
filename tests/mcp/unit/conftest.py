"""A seed-like GLPI behind the MockGlpi, and a started server context per role."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from mcp_server.app import AppContext, run_tool
from mcp_server.backend.legacy_rest import LegacyRestBackend
from mcp_server.config import Config, Credentials
from mcp_server.logsetup import JsonlLog
from mcp_server.testing.mock_glpi import MockGlpi
from tests.mcp.recording import record

ENTITIES = [
    (0, "Root entity", -1), (1, "Acme", 0), (2, "India", 1), (3, "Sales", 2), (4, "Engineering", 2), (5, "Europe", 1), (6, "Berlin", 5),
]
ENTITY_PATH = {0: "Root entity", 1: "Root entity > Acme", 2: "Root entity > Acme > India", 3: "Root entity > Acme > India > Sales",
               4: "Root entity > Acme > India > Engineering", 5: "Root entity > Acme > Europe", 6: "Root entity > Acme > Europe > Berlin"}


def make_world() -> MockGlpi:
    m = MockGlpi()
    m.data["Entity"] = [{"id": i, "name": n, "completename": ENTITY_PATH[i], "entities_id": p} for i, n, p in ENTITIES]
    loc = lambda i, n, e, rec, parent=0: {"id": i, "name": n, "completename": n, "entities_id": e, "is_recursive": rec, "locations_id": parent}  # noqa: E731
    m.data["Location"] = [loc(1, "Mumbai Office", 1, 1), loc(4, "Mumbai Office", 2, 1), loc(5, "Hyderabad Hub", 2, 1), loc(7, "mumbai office", 3, 0),
                          loc(9, "Floor 3 Lab", 4, 0), loc(10, "Floor 4 Lab", 4, 0), loc(12, "Berlin Office", 6, 0)]
    m.data["Group"] = [{"id": 1, "name": "IT Operations", "entities_id": 1, "is_recursive": 1}, {"id": 3, "name": "India Helpdesk", "entities_id": 2, "is_recursive": 1},
                       {"id": 5, "name": "Platform Team", "entities_id": 4, "is_recursive": 0}, {"id": 7, "name": "Support", "entities_id": 5, "is_recursive": 1}]
    m.data["SupplierType"] = [{"id": 1, "name": "Hardware"}, {"id": 2, "name": "Distributor"}, {"id": 3, "name": "Network"}, {"id": 4, "name": "IT services"}]
    m.data["Supplier"] = [{"id": 1, "name": "Dell India Pvt Ltd", "entities_id": 1, "is_recursive": 0, "suppliertypes_id": 1, "phonenumber": "+91 80 4000 1000"},
                          {"id": 4, "name": "Redington Distribution", "entities_id": 2, "is_recursive": 0, "suppliertypes_id": 2, "phonenumber": "+91 44 4224 3353"}]
    m.data["ITILCategory"] = [{"id": 1, "name": "Hardware", "completename": "Hardware", "entities_id": 1, "is_recursive": 1, "itilcategories_id": 0},
                              {"id": 2, "name": "Laptop", "completename": "Hardware > Laptop", "entities_id": 1, "is_recursive": 1, "itilcategories_id": 1}]
    m.data["Profile"] = [{"id": 1, "name": "Self-Service"}, {"id": 3, "name": "Admin"}, {"id": 6, "name": "Technician"}, {"id": 9, "name": "Onboarding admin"}]
    m.data["User"] = [{"id": 18, "name": "aditya.kulkarni", "firstname": "Aditya", "realname": "Kulkarni", "entities_id": 4, "is_active": 1, "is_deleted": 0},
                      {"id": 19, "name": "nisha.menon", "firstname": "Nisha", "realname": "Menon", "entities_id": 4, "is_active": 1, "is_deleted": 0}]
    m.data["Profile_User"] = [{"id": 1, "users_id": 18, "profiles_id": 1, "entities_id": 4, "is_recursive": 0},
                              {"id": 2, "users_id": 19, "profiles_id": 1, "entities_id": 4, "is_recursive": 0}]
    m.data["UserEmail"] = [{"id": 1, "users_id": 18, "is_default": 1, "email": "aditya.kulkarni@acme.example"}]
    m.data["Computer"] = [
        {"id": 1, "name": "ENG-LT-001", "serial": "5CG2307X13", "entities_id": 4, "states_id": 2, "locations_id": 9, "users_id": 19, "is_deleted": 0, "is_template": 0},
        {"id": 2, "name": "ENG-LT-002", "serial": "SN10", "entities_id": 4, "states_id": 1, "locations_id": 10, "users_id": 18, "is_deleted": 0, "is_template": 0},
        {"id": 3, "name": "ENG-LT-003", "serial": "SN100", "entities_id": 4, "states_id": 3, "locations_id": 9, "users_id": 0, "is_deleted": 0, "is_template": 0},
        {"id": 4, "name": "ENG-LT-004", "serial": "DUP", "entities_id": 4, "states_id": 2, "locations_id": 9, "users_id": 0, "is_deleted": 0, "is_template": 0},
        {"id": 5, "name": "ENG-LT-005", "serial": "DUP", "entities_id": 4, "states_id": 2, "locations_id": 9, "users_id": 0, "is_deleted": 0, "is_template": 0},
    ]
    m.expand_names = {"states_id": {1: "Certified 2026-Q4", 2: "In use", 3: "In repair"}, "locations_id": {9: "Floor 3 Lab", 10: "Floor 4 Lab"},
                      "users_id": {18: "aditya.kulkarni", 19: "nisha.menon"}}
    m.data["Ticket"] = [{"id": 1, "name": "Laptop ENG-LT-007 battery swelling", "content": "<p>seed ticket</p>", "entities_id": 4, "is_deleted": 0, "status": 2}]
    return m


class World:
    def __init__(self, tmp_path: Path, role: str, entity_path: str, mock: MockGlpi | None = None, budget: float = 30):
        self.mock = mock or make_world()
        cfg = Config(role=role, entity_path=entity_path, tool_budget_s=budget)
        self.log_path = tmp_path / "w.jsonl"
        self.log = JsonlLog(self.log_path, secrets=["tok-secret-1"])

        async def no_sleep(s):
            pass

        self.backend = LegacyRestBackend(cfg, Credentials("app-secret-1", "tok-secret-1"), self.log, transport=self.mock.transport(), sleep=no_sleep)
        self.app = AppContext(config=cfg, log=self.log, version={"commit": "x", "dirty": False}, backend=self.backend)
        asyncio.run(self._start())

    async def _start(self):
        await self.app.startup()

    def call(self, tool: str, args: dict | None = None) -> dict:
        return record("unit", tool, asyncio.run(run_tool(self.app, tool, args or {})))

    def calls(self, method: str, suffix: str) -> int:
        return self.mock.count(method, suffix)


@pytest.fixture
def onboarding(tmp_path):
    return World(tmp_path, "onboarding", "Root > Acme")


@pytest.fixture
def inventory(tmp_path):
    return World(tmp_path, "inventory", "Root > Acme > India > Engineering")


@pytest.fixture
def india(tmp_path):
    """An onboarding session scoped to India, to prove a path outside the subtree is refused."""
    return World(tmp_path, "onboarding", "Root > Acme > India")
