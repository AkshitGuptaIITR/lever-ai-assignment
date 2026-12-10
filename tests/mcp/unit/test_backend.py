"""Step 3.2b: LegacyRestBackend against a scripted GLPI behind a fault proxy (httpx.MockTransport)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from mcp_server.backend.base import Applied, BackendError, NotApplied, Unknown
from mcp_server.backend.entities import EntityDirectory, check_in_scope, is_within, to_glpi_path, to_input_path
from mcp_server.backend.http import Kind, classify
from mcp_server.backend.legacy_rest import BACKOFF_S, LegacyRestBackend
from mcp_server.budget import CURRENT_BUDGET, Budget
from mcp_server.config import Config, Credentials
from mcp_server.logsetup import JsonlLog
from mcp_server.testing.mock_glpi import INJECTED_502, INJECTED_TIMEOUT, PROXY_401, MockGlpi, jr

APP_TOKEN, API_TOKEN = "app-token-ZZZ111", "api-token-ZZZ222"
SCOPE = (4, True)


class Rig:
    def __init__(self, tmp_path: Path, mock: MockGlpi, page_size: int = 50):
        self.mock = mock
        self.sleeps: list[float] = []
        self.log_path = tmp_path / "server.jsonl"
        self.log = JsonlLog(self.log_path, secrets=[APP_TOKEN, API_TOKEN])
        cfg = Config(role="inventory", entity_path="Root > Acme > India > Engineering")

        async def fake_sleep(s: float) -> None:
            self.sleeps.append(s)

        self.backend = LegacyRestBackend(
            cfg, Credentials(APP_TOKEN, API_TOKEN), self.log,
            transport=mock.transport(), page_size=page_size, sleep=fake_sleep,
        )

    def events(self, name: str | None = None) -> list[dict]:
        rows = [json.loads(x) for x in self.log_path.read_text().splitlines()]
        return [r for r in rows if name is None or r["event"] == name]


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def mock():
    m = MockGlpi()
    m.data["Computer"] = [{"id": i, "name": f"ENG-LT-{i:03d}", "serial": f"S{i}"} for i in range(1, 121)]
    return m


@pytest.fixture
def rig(tmp_path, mock):
    return Rig(tmp_path, mock)


# --- classification ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "response, kind, fault",
    [
        (httpx.Response(200, json=[]), Kind.OK, "ok"),
        (httpx.Response(206, json=[{"id": 1}]), Kind.OK, "ok"),
        (httpx.Response(502, json={"error": "injected_502"}), Kind.NOT_FORWARDED, "injected_502"),
        (httpx.Response(504, json={"error": "injected_timeout"}), Kind.LOST, "injected_timeout"),
        (httpx.Response(504, json={"error": "upstream_timeout"}), Kind.LOST, "upstream_timeout"),
        (httpx.Response(502, json={"error": "upstream_unreachable"}), Kind.LOST, "upstream_unreachable"),
        (httpx.Response(401, json={"error": "ERROR_SESSION_TOKEN_INVALID"}), Kind.EXPIRED, "expired_proxy_401"),
        (httpx.Response(401, json=["ERROR_SESSION_TOKEN_INVALID", "x"]), Kind.EXPIRED, "expired_glpi_401"),
        (httpx.Response(500, text="<html>boom</html>"), Kind.LOST, "glpi_5xx"),
        (httpx.Response(500, json=["ERROR_GLPI_ADD", "x"]), Kind.LOST, "glpi_5xx"),
        (httpx.Response(403, json=["ERROR_RIGHT_MISSING", "You don't have permission"]), Kind.GLPI_ERROR, "glpi_error"),
        (httpx.Response(404, json=["ERROR_ITEM_NOT_FOUND", "Item not found"]), Kind.GLPI_ERROR, "glpi_error"),
        (httpx.Response(400, text="not json"), Kind.GLPI_ERROR, "http_400"),
    ],
)
def test_classify_every_response_shape(response, kind, fault):
    got = classify(response)
    assert (got.kind, got.fault) == (kind, fault)


# --- session, scope cache ------------------------------------------------------------------


def test_open_logs_the_seed_fingerprint_and_inits_a_session(rig):
    run(rig.backend.open())
    assert rig.backend.seed_fingerprint == "deadbeef"
    assert rig.mock.count("GET", "/initSession") == 1


def test_open_with_bad_credentials_is_SESSION_FAILED(rig):
    rig.mock.script("GET", "/initSession", jr(401, ["ERROR_GLPI_LOGIN", "Incorrect username or password"]))
    with pytest.raises(BackendError) as err:
        run(rig.backend.open())
    assert err.value.code == "SESSION_FAILED"
    assert API_TOKEN not in err.value.reason


def test_scope_is_cached_so_the_second_call_sends_no_changeActiveEntities(rig):
    async def go():
        await rig.backend.open()
        await rig.backend.list_items("Computer", SCOPE)
        await rig.backend.list_items("Computer", SCOPE)
        await rig.backend.list_items("Computer", (4, False))

    run(go())
    assert rig.mock.count("POST", "/changeActiveEntities") == 2  # (4,True) once, then (4,False)


def test_scope_cache_is_cleared_by_a_reinit(rig):
    async def go():
        await rig.backend.open()
        await rig.backend.list_items("Computer", SCOPE)
        rig.mock.expire_all()
        await rig.backend.list_items("Computer", SCOPE)

    run(go())
    assert rig.mock.count("POST", "/changeActiveEntities") == 2
    assert rig.events("reinit")


def test_changeActiveEntities_is_retried_on_a_dropped_answer_and_never_unknown_or_counted(rig):
    rig.mock.script("POST", "/changeActiveEntities", INJECTED_TIMEOUT(), INJECTED_502())

    async def go():
        await rig.backend.open()
        return await rig.backend.list_items("Computer", SCOPE)

    assert len(run(go()).items) == 120
    assert rig.mock.count("POST", "/changeActiveEntities") == 3
    assert rig.backend.writes == 0 and not rig.events("write_forwarded")


# --- reads ---------------------------------------------------------------------------------


def test_read_retries_injected_502_with_backoff_then_succeeds(rig):
    rig.mock.script("GET", "/Computer", INJECTED_502(), INJECTED_502())

    async def go():
        await rig.backend.open()
        return await rig.backend.list_items("Computer", SCOPE)

    assert len(run(go()).items) == 120
    assert rig.sleeps == list(BACKOFF_S[:2])


def test_read_gives_up_after_four_attempts_with_UPSTREAM_UNAVAILABLE(rig):
    rig.mock.script("GET", "/Computer", *[INJECTED_TIMEOUT() for _ in range(6)])

    async def go():
        await rig.backend.open()
        await rig.backend.list_items("Computer", SCOPE)

    with pytest.raises(BackendError) as err:
        run(go())
    assert err.value.code == "UPSTREAM_UNAVAILABLE" and "injected_timeout" in err.value.reason
    assert rig.mock.count("GET", "/Computer") == 4


def test_paging_follows_content_range_to_the_end(tmp_path, mock):
    rig = Rig(tmp_path, mock, page_size=50)

    async def go():
        await rig.backend.open()
        return await rig.backend.list_items("Computer", SCOPE)

    result = run(go())
    assert [r["id"] for r in result.items] == list(range(1, 121))
    assert rig.mock.count("GET", "/Computer") == 3  # 50 + 50 + 20, the first two answered 206
    assert result.empty_verified is False


def test_session_expiring_mid_listing_restarts_the_listing_and_returns_every_row(tmp_path, mock):
    rig = Rig(tmp_path, mock, page_size=50)
    calls = {"n": 0}

    original = mock._serve

    def serve(request, api, method):
        if method == "GET" and api == "/Computer":
            calls["n"] += 1
            if calls["n"] == 2:
                mock.expire_all()  # the second page meets an expired token: the proxy answers 200 []
        return original(request, api, method)

    mock._serve = serve

    async def go():
        await rig.backend.open()
        return await rig.backend.list_items("Computer", SCOPE)

    result = run(go())
    assert [r["id"] for r in result.items] == list(range(1, 121))
    assert len(rig.events("reinit")) == 1


def test_empty_list_is_verified_only_after_a_live_session_and_the_right_scope(rig):
    async def go():
        await rig.backend.open()
        return await rig.backend.list_items("Group", SCOPE)

    result = run(go())
    assert result.items == [] and result.empty_verified is True
    # the check came after the read
    paths = [p for _, p, _ in rig.mock.calls]
    assert paths.index("/Group") < paths.index("/getFullSession")


def test_empty_answer_from_an_expired_session_is_never_reported_as_none(rig):
    rig.mock.data["Group"] = [{"id": 7, "name": "Support"}]

    async def go():
        await rig.backend.open()
        rig.mock.expire_all()  # the proxy now answers every GET with 200 []
        return await rig.backend.list_items("Group", SCOPE)

    result = run(go())
    assert [r["name"] for r in result.items] == ["Support"]
    assert rig.events("reinit")


def test_empty_after_expiry_is_verified_on_the_new_session(rig):
    async def go():
        await rig.backend.open()
        rig.mock.expire_all()
        return await rig.backend.list_items("Group", SCOPE)

    result = run(go())
    assert result.items == [] and result.empty_verified is True and rig.events("reinit")


def test_empty_with_the_wrong_active_entity_is_retried_not_reported(rig):
    # The first getFullSession claims another entity; the call must set its scope again and re-read.
    rig.mock.script(
        "GET", "/getFullSession", jr(200, {"session": {"glpiactive_entity": 0, "glpiactive_entity_recursive": True}})
    )

    async def go():
        await rig.backend.open()
        return await rig.backend.list_items("Group", SCOPE)

    result = run(go())
    assert result.empty_verified is True
    assert rig.mock.count("POST", "/changeActiveEntities") == 2


def test_unverifiable_empty_is_UPSTREAM_UNAVAILABLE_not_an_empty_list(rig):
    rig.mock.script("GET", "/getFullSession", *[jr(200, {"session": {"glpiactive_entity": 0}}) for _ in range(5)])

    async def go():
        await rig.backend.open()
        await rig.backend.list_items("Group", SCOPE)

    with pytest.raises(BackendError) as err:
        run(go())
    assert err.value.code == "UPSTREAM_UNAVAILABLE"


def test_get_item_returns_none_only_on_404_and_treats_empty_as_expiry(rig):
    async def go():
        await rig.backend.open()
        missing = await rig.backend.get_item("Computer", 99999, SCOPE)
        rig.mock.expire_all()
        found = await rig.backend.get_item("Computer", 5, SCOPE)
        return missing, found

    missing, found = run(go())
    assert missing is None
    assert found["id"] == 5 and rig.events("reinit")


def test_a_right_missing_answer_is_GLPI_RIGHT_MISSING(rig):
    rig.mock.script("GET", "/Location", jr(403, ["ERROR_RIGHT_MISSING", "You don't have permission to perform this action."]))

    async def go():
        await rig.backend.open()
        await rig.backend.list_items("Location", SCOPE)

    with pytest.raises(BackendError) as err:
        run(go())
    assert err.value.code == "GLPI_RIGHT_MISSING"


def test_at_most_two_reinits_per_call(rig):
    async def go():
        await rig.backend.open()
        for _ in range(4):
            rig.mock.script("GET", "/Computer/5", jr(200, []))
        await rig.backend.get_item("Computer", 5, SCOPE)

    with pytest.raises(BackendError) as err:
        run(go())
    assert err.value.code == "UPSTREAM_UNAVAILABLE" and len(rig.events("reinit")) == 2


# --- writes --------------------------------------------------------------------------------


def test_create_applied_returns_the_new_id_and_counts_one_forwarded_write(rig):
    async def go():
        await rig.backend.open()
        return await rig.backend.create("Group", {"name": "zz-p3-aaaa1111"}, SCOPE)

    outcome = run(go())
    assert isinstance(outcome, Applied) and outcome.id
    assert rig.backend.writes == 1
    assert [e["method"] for e in rig.events("write_forwarded")] == ["POST"]


def test_injected_502_on_a_write_is_retried_and_not_counted(rig):
    rig.mock.script("POST", "/Group", INJECTED_502(), INJECTED_502())

    async def go():
        await rig.backend.open()
        return await rig.backend.create("Group", {"name": "g"}, SCOPE)

    assert isinstance(run(go()), Applied)
    assert rig.backend.writes == 1 and len(rig.mock.data["Group"]) == 1


def test_write_never_forwarded_four_times_is_NotApplied_UPSTREAM_UNAVAILABLE(rig):
    rig.mock.script("POST", "/Group", *[INJECTED_502() for _ in range(5)])

    async def go():
        await rig.backend.open()
        return await rig.backend.create("Group", {"name": "g"}, SCOPE)

    outcome = run(go())
    assert isinstance(outcome, NotApplied) and outcome.code == "UPSTREAM_UNAVAILABLE"
    assert rig.backend.writes == 0 and rig.mock.data.get("Group", []) == []
    assert rig.mock.count("POST", "/Group") == 4


def test_dropped_write_is_Unknown_not_failed_and_is_never_retried(rig):
    rig.mock.script_dropped_write("POST", "/Group")

    async def go():
        await rig.backend.open()
        return await rig.backend.create("Group", {"name": "g"}, SCOPE)

    outcome = run(go())
    assert isinstance(outcome, Unknown) and "injected_timeout" in outcome.reason
    assert rig.mock.count("POST", "/Group") == 1  # not retried
    assert len(rig.mock.data["Group"]) == 1  # GLPI committed it
    assert rig.backend.writes == 1  # forwarded, so counted


def test_write_with_an_expired_token_reinits_restores_scope_and_retries(rig):
    async def go():
        await rig.backend.open()
        await rig.backend.list_items("Computer", SCOPE)
        rig.mock.expire_all()
        return await rig.backend.update("Computer", 3, {"states_id": 2}, SCOPE)

    outcome = run(go())
    assert isinstance(outcome, Applied) and outcome.id == 3
    assert rig.mock.data["Computer"][2]["states_id"] == 2
    assert rig.mock.count("POST", "/changeActiveEntities") == 2  # scope restored after the re-init
    assert rig.backend.writes == 1  # the proxy's 401 never reached GLPI and is not counted


def test_glpi_rejecting_a_write_is_NotApplied_with_the_glpi_code(rig):
    rig.mock.script("POST", "/User", jr(400, ["ERROR_GLPI_ADD", "Unable to add. The login is already used"]))

    async def go():
        await rig.backend.open()
        return await rig.backend.create("User", {"name": "x"}, SCOPE)

    outcome = run(go())
    assert isinstance(outcome, NotApplied) and outcome.glpi_code == "ERROR_GLPI_ADD"
    assert "already used" in outcome.reason


def test_right_missing_on_a_write_is_NotApplied_GLPI_RIGHT_MISSING(rig):
    rig.mock.script("DELETE", "/Ticket/5", jr(403, ["ERROR_RIGHT_MISSING", "no"]))

    async def go():
        await rig.backend.open()
        return await rig.backend.delete("Ticket", 5, SCOPE, purge=True)

    assert run(go()).code == "GLPI_RIGHT_MISSING"


def test_update_false_in_the_answer_is_not_reported_as_applied(rig):
    rig.mock.script("PUT", "/Computer/3", jr(200, [{"3": False, "message": "nope"}]))

    async def go():
        await rig.backend.open()
        return await rig.backend.update("Computer", 3, {"states_id": 2}, SCOPE)

    assert isinstance(run(go()), NotApplied)


def test_budget_write_sent_flag_follows_what_was_provably_sent(rig):
    budget = Budget(60)

    async def go():
        CURRENT_BUDGET.set(budget)
        await rig.backend.open()
        rig.mock.script("POST", "/Group", *[INJECTED_502() for _ in range(5)])
        await rig.backend.create("Group", {"name": "a"}, SCOPE)
        after_unsent = budget.write_sent
        rig.mock.script_dropped_write("POST", "/Group")
        await rig.backend.create("Group", {"name": "b"}, SCOPE)
        return after_unsent, budget.write_sent

    unsent, sent = run(go())
    assert unsent is False and sent is True


# --- secrets ---------------------------------------------------------------------------------


def test_server_log_holds_no_token_and_no_body(rig):
    async def go():
        await rig.backend.open()
        await rig.backend.list_items("Computer", SCOPE)
        await rig.backend.create("Group", {"name": "visible-in-body-only"}, SCOPE)

    run(go())
    text = rig.log_path.read_text()
    assert APP_TOKEN not in text and API_TOKEN not in text
    assert "visible-in-body-only" not in text and "tok-0001" not in text
    assert all(e["event"] in {"http", "write_forwarded", "reinit"} for e in rig.events())


# --- whoami and the entity tree ------------------------------------------------------------


def test_whoami_reports_integer_rights_and_the_write_count(rig):
    async def go():
        await rig.backend.open()
        await rig.backend.create("Group", {"name": "g"}, SCOPE)
        return await rig.backend.whoami()

    info = run(go())
    assert info.alive and info.active_entity == 4 and info.recursive is True
    assert info.rights == {"location": 23, "state": 0} and info.writes == 1


def test_entity_tree_builds_nodes_and_caches(rig):
    rig.mock.data["Entity"] = [
        {"id": 0, "name": "Root entity", "completename": "Root entity", "entities_id": -1},
        {"id": 1, "name": "Acme", "completename": "Root entity > Acme", "entities_id": 0},
        {"id": 4, "name": "Engineering", "completename": "Root entity > Acme > India > Engineering", "entities_id": 2},
    ]

    async def go():
        await rig.backend.open()
        first = await rig.backend.entity_tree()
        again = await rig.backend.entity_tree()
        return first, again

    first, again = run(go())
    assert first is again and rig.mock.count("GET", "/Entity") == 1
    by_id = {n.id: n for n in first}
    assert by_id[0].parent_id is None and by_id[1].parent_id == 0
    assert by_id[4].ancestors == ("Root entity", "Acme", "India")


def test_entity_tree_falls_back_to_the_default_scope_when_all_entities_cannot_be_made_active(rig):
    rig.mock.data["Entity"] = [{"id": 4, "name": "Engineering", "completename": "Root entity > Acme > India > Engineering", "entities_id": 2}]
    rig.mock.script("POST", "/changeActiveEntities", jr(200, False))

    async def go():
        await rig.backend.open()
        return await rig.backend.entity_tree()

    nodes = run(go())
    assert [n.id for n in nodes] == [4]
    assert rig.mock.count("POST", "/changeActiveEntities") == 1  # asked once, refused, then no scope call


# --- entity paths ----------------------------------------------------------------------------

SESSION = "Root > Acme > India > Engineering"


def test_root_mapping_only_touches_the_first_segment():
    assert to_glpi_path("Root > Acme") == "Root entity > Acme"
    assert to_input_path("Root entity > Acme") == "Root > Acme"
    assert to_glpi_path("Acme > Root") == "Acme > Root"


@pytest.mark.parametrize(
    "path, inside",
    [
        (SESSION, True),
        (SESSION + " > Floor", True),
        ("Root > Acme > India", False),
        ("Root > Acme > Europe", False),
        ("Root > Acme > India > Engineering2", False),
        ("root > acme > india > engineering", False),  # case-sensitive
        ("  " + SESSION + "  ", True),  # only the outer whitespace of the cell is trimmed
    ],
)
def test_subtree_check_is_exact_segments(path, inside):
    assert is_within(path, SESSION) is inside


def test_out_of_scope_is_refused_by_pure_string_work():
    with pytest.raises(BackendError) as err:
        check_in_scope("Root > Acme > Europe", SESSION)
    assert err.value.code == "OUT_OF_SCOPE"
    with pytest.raises(BackendError) as err:
        check_in_scope("   ", SESSION)
    assert err.value.code == "MISSING_REQUIRED_FIELD"


def test_directory_resolves_exactly_refreshes_once_and_names_candidates_without_using_them():
    from mcp_server.backend.base import EntityNode

    node = lambda i, c, p: EntityNode(i, c.split(" > ")[-1], c, p, tuple(c.split(" > ")[:-1]))  # noqa: E731
    tree = [node(2, "Root entity > Acme > India", 1), node(4, "Root entity > Acme > India > Engineering", 2)]
    fetches = []

    async def fetch(*, refresh=False):
        fetches.append(refresh)
        return tree

    d = EntityDirectory("Root > Acme > India", fetch)

    async def go():
        await d.load()
        ok = await d.resolve("Root > Acme > India > Engineering")
        with pytest.raises(BackendError) as miss:
            await d.resolve("Root > Acme > India > Eng")
        with pytest.raises(BackendError) as out:
            await d.resolve("Root > Acme > Europe")
        return ok, miss.value, out.value

    ok, miss, out = run(go())
    assert ok.id == 4
    assert miss.code == "NOT_FOUND" and "Root > Acme > India > Engineering" in miss.resolve_hint
    assert miss.details["candidates"] == ["Root > Acme > India > Engineering"]
    assert out.code == "OUT_OF_SCOPE"
    assert fetches == [False, True]  # refreshed once for the miss; the scope refusal fetched nothing
