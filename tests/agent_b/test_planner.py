"""Planner against the seed snapshot and the real inventory.csv: both columns of contract section 8.1."""

from __future__ import annotations

import random
from dataclasses import replace

from agents.agent_b.csvfile import CsvRow
from agents.agent_b.planner import (
    Computer,
    LocationValue,
    ValueMaps,
    build_plan,
    items_marker,
    ticket_marker,
)

ENTITY_ID, ENTITY_PATH = 4, "Root > Acme > India > Engineering"

# Contract 8.1, T1-proves column: 18 ops. The T1-fails column drops 021 and 033 (location only).
OPS_PROVES = [1, 3, 5, 7, 9, 10, 13, 15, 17, 19, 21, 23, 26, 27, 28, 29, 30, 33]
OPS_FAIL_CLOSED = [n for n in OPS_PROVES if n not in (21, 33)]
CERTIFIED_TO = [1, 3, 5, 7, 9, 10, 13, 15, 17, 19]
IN_USE_TO = [23, 26, 27, 28, 29, 30]  # the 6 downgrades (D2)


def plan(csv_file, computers, maps, **kw):
    return build_plan(ENTITY_ID, ENTITY_PATH, csv_file.rows, computers, maps)


def update_ops(p):
    return {o["computer_id"]: o for o in p.ops if o["kind"] == "update_computer"}


def tickets(p):
    return {o["ticket_kind"]: o for o in p.ops if o["kind"] == "ticket"}


def keys(ticket):
    return [i["item_key"] for i in ticket["items"]]


def test_t1_proves_column_has_18_update_ops(csv_file, computers, maps_proves):
    p = plan(csv_file, computers, maps_proves)
    assert sorted(update_ops(p)) == OPS_PROVES  # computer id == ENG-LT number in the seed
    assert len(update_ops(p)) == 18


def test_t1_fails_column_has_16_update_ops(csv_file, computers, maps_fail_closed):
    p = plan(csv_file, computers, maps_fail_closed)
    assert sorted(update_ops(p)) == OPS_FAIL_CLOSED
    assert len(update_ops(p)) == 16


def test_state_and_location_fields_set_match_the_contract_table(csv_file, computers, maps_proves, maps_fail_closed):
    for maps, n_loc in ((maps_proves, 7), (maps_fail_closed, 0)):
        ops = update_ops(plan(csv_file, computers, maps))
        states = {i: o["target"]["states_id"] for i, o in ops.items() if "states_id" in o["target"]}
        assert sorted(i for i, s in states.items() if s == 1) == CERTIFIED_TO  # Certified 2026-Q4
        assert sorted(i for i, s in states.items() if s == 2) == IN_USE_TO
        assert len(states) == 16
        locs = {i for i, o in ops.items() if "locations_id" in o["target"]}
        assert len(locs) == n_loc
        assert all(o["target"]["locations_id"] == 10 for o in ops.values() if "locations_id" in o["target"])
        assert not any("users_id" in o["target"] for o in ops.values())  # every CSV user matches the seed


def test_location_only_ops_are_021_and_033(csv_file, computers, maps_proves):
    ops = update_ops(plan(csv_file, computers, maps_proves))
    assert set(ops[21]["target"]) == {"locations_id"} and ops[21]["expected"] == {"locations_id": 9}
    assert set(ops[33]["target"]) == {"locations_id"} and ops[33]["expected"] == {"locations_id": 12}


def test_ops_carry_expected_values_from_glpi(csv_file, computers, maps_proves):
    o = update_ops(plan(csv_file, computers, maps_proves))[9]
    assert o["expected"] == {"states_id": 2, "locations_id": 9}
    assert o["target"] == {"states_id": 1, "locations_id": 10}
    assert o["csv_lines"] == [12] and o["op_id"] == "upd-9"


def test_six_downgrades_flagged(csv_file, computers, maps_proves):
    ops = update_ops(plan(csv_file, computers, maps_proves))
    assert sorted(i for i, o in ops.items() if o["downgrade"]) == IN_USE_TO


def test_ticket_kinds_t1_proves(csv_file, computers, maps_proves):
    t = tickets(plan(csv_file, computers, maps_proves))
    assert sorted(t) == [
        "asset_name_mismatch", "duplicate_serial", "missing_required_field",
        "out_of_scope_value", "unknown_serial", "unmapped_state",
    ]
    assert keys(t["out_of_scope_value"]) == ["5CG2545X67|out_of_scope_location"]


def test_ticket_kinds_t1_fails_use_unresolved_value(csv_file, computers, maps_fail_closed):
    t = tickets(plan(csv_file, computers, maps_fail_closed))
    assert "out_of_scope_value" not in t
    # All 7 blocked location fields plus ENG-LT-035 -> Berlin Office (contract 8.1 table).
    assert len(t["unresolved_value"]["items"]) == 8
    assert "5CG2545X67|unresolved_location" in keys(t["unresolved_value"])


def test_serial_proof_sn10_maps_only_to_010(csv_file, computers, maps_proves):
    p = plan(csv_file, computers, maps_proves)
    rows = {r["line"]: r for r in p.report["rows"]}
    assert rows[24]["computer_id"] == 10  # SN10, not SN100 (011) or SN1001 (012)
    ops = update_ops(p)
    assert 10 in ops and 11 not in ops and 12 not in ops


def test_duplicate_and_unknown_serials_appear_only_in_their_tickets(csv_file, computers, maps_proves):
    p = plan(csv_file, computers, maps_proves)
    t = tickets(p)
    dup = ["5CG2314X26", "5CG2328X52", "5CG2342X78", "5CG2356X07"]  # ENG-LT-002, 004, 006, 008
    unknown = ["9ZZ7781QQQ", "9ZZ7782QQQ"]
    assert keys(t["duplicate_serial"]) == sorted(f"{s}|duplicate_serial" for s in dup)
    assert keys(t["unknown_serial"]) == sorted(f"{s}|unknown_serial" for s in unknown)
    ops = update_ops(p)
    assert not {2, 4, 6, 8} & set(ops)
    others = [k for kind, tk in t.items() if kind not in ("duplicate_serial", "unknown_serial") for k in keys(tk)]
    assert not [k for k in others if k.split("|")[0] in dup + unknown]
    assert "CSV lines 5, 18" in t["duplicate_serial"]["items"][0]["line"]


def test_single_row_traps(csv_file, computers, maps_proves):
    t = tickets(plan(csv_file, computers, maps_proves))
    assert keys(t["missing_required_field"]) == ["5CG2475X34|missing_state"]  # ENG-LT-025, line 25
    assert keys(t["unmapped_state"]) == ["5CG2566X09|unmapped_state"]  # ENG-LT-038 Missing
    assert keys(t["asset_name_mismatch"]) == ["5CG2461X08|asset_name", "5CG2468X21|asset_name"]  # 023, 024
    assert "ENG-LT-023-OLD" in t["asset_name_mismatch"]["items"][0]["line"]


def test_missing_state_row_changes_nothing_else(csv_file, computers, maps_proves):
    p = plan(csv_file, computers, maps_proves)
    assert 25 not in update_ops(p)
    assert {r["line"]: r["disposition"] for r in p.report["rows"]}[25] == "missing_required_field"


def test_missing_state_keeps_other_fields_reconciled(computers, maps_proves):
    # State 'Missing' changes no state, and its other fields are reconciled as usual (contract 8.1).
    row = CsvRow(line=4, serial="5CG2566X09", asset_name=None, location="Floor 3 Lab", user=None, state="Missing", notes=None)
    p = build_plan(ENTITY_ID, ENTITY_PATH, [row], computers, maps_proves)
    o = update_ops(p)[38]
    assert o["target"] == {"locations_id": 9} and "states_id" not in o["target"]
    assert "unmapped_state" in tickets(p)


def test_blank_location_and_user_never_clear(csv_file, computers, maps_proves):
    p = plan(csv_file, computers, maps_proves)
    for o in update_ops(p).values():
        assert all(v != 0 for v in o["target"].values())
    notes = {(n["line"], n["field"]) for n in p.report["notes"]}
    assert (8, "user") not in notes  # ENG-LT-005: seed has user 0 and CSV is blank: nothing to note
    assert (34, "user") not in notes  # ENG-LT-030: same


def test_blank_user_with_glpi_value_is_a_note(computers, maps_proves):
    row = CsvRow(line=4, serial="5CG2307X13", asset_name=None, location=None, user=None, state="In use", notes=None)
    p = build_plan(ENTITY_ID, ENTITY_PATH, [row], computers, maps_proves)
    assert not update_ops(p)
    assert [(n["field"], n["glpi"]) for n in p.report["notes"]] == [("location", "Floor 3 Lab"), ("user", "nisha.menon")]


def test_user_resolves_only_when_present(computers, maps_proves, snapshot):
    row = CsvRow(line=4, serial="9ZZ7782QQQ", asset_name=None, location=None, user="kiran.naidu", state="Certified", notes=None)
    # Unknown serial: no op whether or not kiran exists.
    p = build_plan(ENTITY_ID, ENTITY_PATH, [row], computers, maps_proves)
    assert not update_ops(p)
    # A known computer with an unknown user: the field is blocked, other fields still go.
    row2 = CsvRow(line=4, serial="5CG2307X13", asset_name=None, location=None, user="kiran.naidu", state="Certified", notes=None)
    p2 = build_plan(ENTITY_ID, ENTITY_PATH, [row2], computers, maps_proves)
    assert update_ops(p2)[1]["target"] == {"states_id": 1}
    assert keys(tickets(p2)["unresolved_value"]) == ["5CG2307X13|unresolved_user"]
    # Once the user exists the user field is set.
    maps3 = replace(maps_proves, users={**maps_proves.users, "kiran.naidu": 35})
    p3 = build_plan(ENTITY_ID, ENTITY_PATH, [row2], computers, maps3)
    assert update_ops(p3)[1]["target"] == {"states_id": 1, "users_id": 35}
    assert "unresolved_value" not in tickets(p3)


def test_serial_matching_is_exact_equality_not_substring(computers, maps_proves):
    row = CsvRow(line=4, serial="SN100", asset_name=None, location=None, user=None, state="Certified", notes=None)
    p = build_plan(ENTITY_ID, ENTITY_PATH, [row], computers, maps_proves)
    assert {r["line"]: r.get("computer_id") for r in p.report["rows"]} == {4: 11}  # SN100 is ENG-LT-011 only


def test_serial_matching_more_than_one_glpi_computer_is_duplicate(computers, maps_proves):
    clone = Computer(id=99, name="ENG-LT-099", serial="5CG2307X13", states_id=2, locations_id=9, users_id=19)
    row = CsvRow(line=4, serial="5CG2307X13", asset_name=None, location=None, user=None, state="Certified", notes=None)
    p = build_plan(ENTITY_ID, ENTITY_PATH, [row], [*computers, clone], maps_proves)
    assert not update_ops(p)
    t = tickets(p)["duplicate_serial"]
    assert keys(t) == ["5CG2307X13|duplicate_serial"] and "1, 99" in t["items"][0]["line"]


def test_unknown_state_token_blocks_only_that_field(computers, maps_proves):
    row = CsvRow(line=4, serial="5CG2307X13", asset_name=None, location="Floor 4 Lab", user=None, state="Retired", notes=None)
    p = build_plan(ENTITY_ID, ENTITY_PATH, [row], computers, maps_proves)
    assert update_ops(p)[1]["target"] == {"locations_id": 10}
    assert keys(tickets(p)["unresolved_value"]) == ["5CG2307X13|unresolved_state"]


def test_unresolvable_state_or_location_name_goes_to_unresolved_value(computers):
    row = CsvRow(line=4, serial="5CG2307X13", asset_name=None, location="Floor 9 Lab", user=None, state="Certified", notes=None)
    p = build_plan(ENTITY_ID, ENTITY_PATH, [row], computers, ValueMaps())  # T8 failed: no names at all
    assert not update_ops(p)
    assert keys(tickets(p)["unresolved_value"]) == ["5CG2307X13|unresolved_location", "5CG2307X13|unresolved_state"]


def test_equal_location_id_needs_no_proof(computers, snapshot):
    maps = ValueMaps(states=snapshot["states"], locations={"Floor 3 Lab": LocationValue(9, "unproven")}, users={})
    row = CsvRow(line=4, serial="5CG2307X13", asset_name=None, location="Floor 3 Lab", user=None, state="In use", notes=None)
    p = build_plan(ENTITY_ID, ENTITY_PATH, [row], computers, maps)
    assert not update_ops(p) and not tickets(p)


def test_untouched_computers_get_no_ops(csv_file, computers, maps_proves):
    ops = update_ops(plan(csv_file, computers, maps_proves))
    untouched = {11, 12, 14, 16, 18, 20, 22, 31, 32, 34, 39, 40}
    assert not untouched & set(ops)


def test_markers_follow_contract(csv_file, computers, maps_proves):
    from agents.common.jsonio import sha256_hex

    t = tickets(plan(csv_file, computers, maps_proves))["unknown_serial"]
    assert t["marker"] == "RECONKEY-" + sha256_hex("4|unknown_serial")[:16]
    assert t["marker"] == ticket_marker(4, "unknown_serial")
    ks = keys(t)
    assert t["items_marker"] == "RECONITEMS-" + sha256_hex("\n".join(sorted(ks)))[:16] == items_marker(ks[::-1])
    assert t["group_key"] == [4, "unknown_serial"] and t["op_id"] == "ticket-unknown_serial"


def test_op_order_is_updates_by_computer_id_then_tickets_by_kind(csv_file, computers, maps_proves):
    p = plan(csv_file, computers, maps_proves)
    kinds = [o["kind"] for o in p.ops]
    first_ticket = kinds.index("ticket")
    assert set(kinds[:first_ticket]) == {"update_computer"} and set(kinds[first_ticket:]) == {"ticket"}
    ids = [o["computer_id"] for o in p.ops[:first_ticket]]
    assert ids == sorted(ids)
    tk = [o["ticket_kind"] for o in p.ops[first_ticket:]]
    assert tk == sorted(tk)


def test_plan_hash_is_deterministic_and_order_independent(csv_file, computers, maps_proves):
    base = plan(csv_file, computers, maps_proves)
    rng = random.Random(7)
    for _ in range(5):
        rows, comps = list(csv_file.rows), list(computers)
        rng.shuffle(rows)
        rng.shuffle(comps)
        again = build_plan(ENTITY_ID, ENTITY_PATH, rows, comps, maps_proves)
        assert again.ops == base.ops and again.report == base.report
        assert again.sha256 == base.sha256
    assert len(base.sha256) == 64


def test_plan_hash_changes_with_the_plan(csv_file, computers, maps_proves, maps_fail_closed):
    a = plan(csv_file, computers, maps_proves).sha256
    assert plan(csv_file, computers, maps_fail_closed).sha256 != a
    changed = [replace(c, states_id=3) if c.id == 1 else c for c in computers]
    assert plan(csv_file, changed, maps_proves).sha256 != a
    other = build_plan(5, ENTITY_PATH, csv_file.rows, computers, maps_proves)
    assert other.sha256 != a  # the entity id is part of the marker and the hash


def test_second_pass_after_applying_the_plan_has_no_update_ops(csv_file, computers, maps_proves):
    p = plan(csv_file, computers, maps_proves)
    applied = {o["computer_id"]: o["target"] for o in p.ops if o["kind"] == "update_computer"}
    after = [replace(c, **applied.get(c.id, {})) for c in computers]
    again = plan(csv_file, after, maps_proves)
    assert not update_ops(again)
    # The tickets are unchanged, so a rerun finds each marker and matches it.
    assert {k: v["items_marker"] for k, v in tickets(again).items()} == {
        k: v["items_marker"] for k, v in tickets(p).items()
    }
