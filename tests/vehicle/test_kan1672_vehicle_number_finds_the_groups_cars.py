"""KAN-1672 (Anto; ADR-043 as amended 2026-12-26): a whole vehicle number (F-000123) finds only the cars
the caller's dealer group knows, in the search box and in the lookup. Numbers are handed out in order, so
finding any car by one let a dealer read the platform's register by counting. The number of another car
answers exactly like a number that does not exist.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import delete, event

from app.core.outbox import OutboxEvent, publish
from app.vehicle.models.group_vehicle import GroupVehicle
from app.vehicle.services.merge import merge_vehicles
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.group_vehicle_support import known_to_group, projection_filled
from tests.inventory.test_inventory_invoicing_gate import _make_dealership
from tests.plate_support import seed_plate
from tests.vehicle.test_kan1339_vehicles_list_shows_the_groups_cars import _headers, _search, _sister_of

NO_SUCH_NUMBER = "F-999999"


def _lookup(client, dealership, number: str) -> tuple[int, dict]:
    response = client.get("/v1/vehicle-mdm/lookup", params={"vehicle_number": number}, headers=_headers(dealership))
    return response.status_code, response.json()


def _assert_found(client, dealership, vehicle) -> None:
    found = _search(client, dealership, q=vehicle.vehicle_number.lower())
    assert found["resolved"] is not None and found["resolved"]["id"] == str(vehicle.id)
    assert found["filtered"]["items"] == []
    status, body = _lookup(client, dealership, vehicle.vehicle_number)
    assert (status, body.get("vin")) == (200, vehicle.vin)


def _assert_like_no_such_number(client, dealership, vehicle) -> None:
    nothing = _search(client, dealership, q=NO_SUCH_NUMBER)
    assert (nothing["resolved"], nothing["pickerCandidates"], nothing["filtered"]["total"]) == (None, [], 0)
    for typed in (vehicle.vehicle_number, f" {vehicle.vehicle_number.lower()} "):
        assert _search(client, dealership, q=typed) == nothing, typed
    not_found = _lookup(client, dealership, NO_SUCH_NUMBER)
    assert not_found[0] == 404
    assert _lookup(client, dealership, vehicle.vehicle_number) == not_found


@pytest.fixture
def garages(db_session):
    """Our Betrieb and another group's, one car each; the projection is filled."""

    ours, theirs = _make_dealership(db_session), _make_dealership(db_session)
    our_car = create_vehicle_mdm(db_session, vin="WVWZZZ1KZAW167201", catalogue_variant_id=None)
    their_car = create_vehicle_mdm(db_session, vin="WVWZZZ1KZAW167202", catalogue_variant_id=None)
    known_to_group(db_session, ours.dealer_group_id, our_car.id)
    known_to_group(db_session, theirs.dealer_group_id, their_car.id)
    projection_filled(db_session)
    return ours, theirs, our_car, their_car


def test_the_number_of_a_car_the_group_does_not_know_answers_like_no_such_number(client, garages):
    ours, theirs, our_car, their_car = garages

    _assert_like_no_such_number(client, ours, their_car)
    _assert_like_no_such_number(client, theirs, our_car)


def test_another_cars_number_costs_the_same_reads_as_no_such_number(client, db_session, garages):
    """Nor does the answer's time tell the two apart by a read more or less: a live car's number, or one
    merged away, once or through a chain."""

    ours, _theirs, _our_car, their_car = garages
    first, second = (
        create_vehicle_mdm(db_session, vin=vin, catalogue_variant_id=None)
        for vin in ("WVWZZZ1KZAW167205", "WVWZZZ1KZAW167206")
    )
    for duplicate, survivor in ((first, second), (second, their_car)):
        merge_vehicles(db_session, survivor_id=survivor.id, duplicate_id=duplicate.id, actor_id=uuid.uuid4())
    numbers = [vehicle.vehicle_number for vehicle in (their_car, second, first)]
    reads: list[str] = []

    def count(_conn, _cursor, statement, *_rest) -> None:
        reads.append(statement)

    def reads_of(path: str, parameter: str, number: str) -> int:
        reads.clear()
        client.get(f"/v1/vehicle-mdm/{path}", params={parameter: number}, headers=_headers(ours))
        return len(reads)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        for path, parameter in (("lookup", "vehicle_number"), ("search", "q")):
            no_such_number = reads_of(path, parameter, NO_SUCH_NUMBER)
            assert no_such_number > 0
            for number in numbers:
                assert reads_of(path, parameter, number) == no_such_number, (path, number)
    finally:
        event.remove(engine, "before_cursor_execute", count)


def test_the_number_of_a_car_the_group_knows_finds_it_in_every_betrieb_of_the_group(client, db_session, garages):
    ours, theirs, our_car, their_car = garages

    _assert_found(client, ours, our_car)
    _assert_found(client, _sister_of(db_session, ours), our_car)
    _assert_found(client, theirs, their_car)


def test_a_car_known_by_a_fact_still_in_the_outbox_is_found_by_its_number(client, db_session, garages):
    ours, _theirs, _our_car, their_car = garages
    publish(
        db_session,
        OutboxEvent(
            event_type="valuation.created", producer="test", aggregate_type="test", aggregate_id=uuid.uuid4(),
            tenant_id=ours.id, payload={"vehicleId": str(their_car.id)},
        ),
    )
    db_session.commit()

    _assert_found(client, ours, their_car)


def test_before_the_first_fill_a_number_finds_the_car_of_the_groups_own_rows(client, db_session):
    ours, theirs = _make_dealership(db_session), _make_dealership(db_session)
    car = create_vehicle_mdm(db_session, vin="WVWZZZ1KZAW167203", catalogue_variant_id=None)
    seed_plate(
        db_session, vehicle_id=car.id, group_id=ours.dealer_group_id, plate="ZH 167203",
        valid_from=dt.date(2020, 1, 1), recording_tenant_id=ours.id,
    )
    db_session.execute(delete(GroupVehicle))  # the row was written before the projection existed
    db_session.commit()

    _assert_found(client, ours, car)
    _assert_like_no_such_number(client, theirs, car)


def test_a_merged_away_number_still_finds_its_record_for_a_group_that_knows_the_car(client, db_session, garages):
    """FR-V-12: the merge moved the group's knowledge onto the survivor; the paper still says the old number."""

    ours, theirs, our_car, _their_car = garages
    survivor, last = (
        create_vehicle_mdm(db_session, vin=vin, catalogue_variant_id=None)
        for vin in ("WVWZZZ1KZAW167204", "WVWZZZ1KZAW167207")
    )
    merge_vehicles(db_session, survivor_id=survivor.id, duplicate_id=our_car.id, actor_id=uuid.uuid4())
    merge_vehicles(db_session, survivor_id=last.id, duplicate_id=survivor.id, actor_id=uuid.uuid4())

    for vehicle in (our_car, survivor, last):
        _assert_found(client, ours, vehicle)
        _assert_like_no_such_number(client, theirs, vehicle)
