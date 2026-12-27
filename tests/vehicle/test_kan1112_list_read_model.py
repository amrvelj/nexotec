"""KAN-1112 (ADR-474): the list «Fahrzeuge» reads one stored row per dealer group and car, so that
row must always say what the car says. Each writer works it out again in its own transaction; what the
calendar, a pending fact or a release from before the values left out of date is worked out live.

`tests/vehicle/test_kan461_vehicle_grid.py` asks every sort and condition of the stored rows and of the
live ones. Here: who writes the row, and when it is not read. On Postgres."""

import contextlib
import datetime as dt
import os
import threading
import uuid

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core import list_query
from app.core.auth import create_access_token
from app.core.base import utcnow
from app.core.config import get_settings
from app.core.outbox import OutboxEvent, publish
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import ReconciliationAlarm, run_reconciliation
from app.core.reconciliation_model import ReconciliationOrphan
from app.group_vehicle_fill import fill_group_vehicles
from app.platform.organisation.models.dealership import Dealership
from app.vehicle import reconciliation as vehicle_reconciliation
from app.vehicle.consumers import handle_group_vehicle_message
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.models.configuration import (
    ConfigurationMatchMethod,
    ConfigurationMode,
    ConfigurationSource,
    VehicleConfiguration,
)
from app.vehicle.models.group_vehicle import GroupVehicle
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.models.vehicle_history import OdometerSource, ServiceStayMoment
from app.vehicle.models.vehicle_mdm import CatalogueMatchStatus, VehicleMdm
from app.vehicle.schemas.vehicle_mdm import VehicleMdmUpdate
from app.vehicle.services import plate as plate_service
from app.vehicle.services.group_vehicle import known_rows, note_group_knows
from app.vehicle.services.list_values import refresh_list_rows, stale_list_rows
from app.vehicle.services.merge import merge_vehicles
from app.vehicle.services.service_stay_readings import apply_stay_message
from app.vehicle.services.stock_purchase_record import learn_from_stock_purchase
from app.vehicle.services.vehicle_history import record_odometer_reading
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm, update_vehicle_mdm
from app.vehicle.services.vin_correction import correct_vehicle_vin
from tests.group_vehicle_support import forget_list_values, projection_filled
from tests.inventory.test_inventory_invoicing_gate import _make_dealership
from tests.plate_support import seed_plate
from tests.race_support import LOCK_WAIT_SECONDS
from tests.vin_support import unique_vin

pytestmark = pytest.mark.skipif(
    not os.environ.get("DMS_TEST_DATABASE_URL"), reason="row locks, UNION plans and JSON functions are Postgres's (ADR-011)"
)

SEARCH = "/v1/vehicle-mdm/search"
DAY = dt.timedelta(days=1)


# --- helpers -----------------------------------------------------------------------------------


@pytest.fixture
def today() -> dt.date:
    """The Swiss day the test begins on; `_on` moves the application's, not this one."""

    return plate_service.swiss_today()


@pytest.fixture
def groups(db_session) -> tuple[Dealership, Dealership]:
    """Two Betriebe of two dealer groups; the first fill is recorded."""

    garages = _make_dealership(db_session), _make_dealership(db_session)
    projection_filled(db_session)
    return garages


def _car(db: Session, *garages: Dealership, variant: ModelVariant | None = None) -> VehicleMdm:
    """A car every one of these Betriebe's groups knows."""

    car = create_vehicle_mdm(db, vin=unique_vin(), catalogue_variant_id=variant.id if variant else None)
    for garage in garages:
        note_group_knows(db, group_id=garage.dealer_group_id, vehicle_id=car.id)
    db.commit()
    return car


def _variant(db: Session, make: str, model: str = "Modell", name: str = "1.0") -> ModelVariant:
    brand = Brand(code=f"b-{uuid.uuid4().hex[:8]}", display_name=make)
    db.add(brand)
    db.flush()
    group = ModelGroup(brand_id=brand.id, name=model)
    db.add(group)
    db.flush()
    variant = ModelVariant(model_group_id=group.id, name=name, model_year_from=2020)
    db.add(variant)
    db.commit()
    return variant


def _rows(db: Session, car: VehicleMdm | uuid.UUID, column: str) -> dict[uuid.UUID, object]:
    """What each group's stored row of the car holds in `column`."""

    vehicle_id = car if isinstance(car, uuid.UUID) else car.id
    return {
        group_id: value
        for group_id, value in db.execute(
            select(GroupVehicle.group_id, getattr(GroupVehicle, column)).where(GroupVehicle.vehicle_id == vehicle_id)
        )
    }


def _reading(db: Session, car: VehicleMdm, garage: Dealership, value: int, *, days_ago: int = 0, commit: bool = True):
    return record_odometer_reading(
        db, vehicle_id=car.id, value=value, reading_date=plate_service.swiss_today() - days_ago * DAY, source=OdometerSource.MANUAL,
        recording_tenant_id=garage.id, commit=commit,
    )


def _items(client, garage: Dealership, *, counted_to: int = 10_000, **params) -> list[dict]:
    """The whole list, read page by page; its total is what the pages held, counted no further than `counted_to`."""

    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=garage.id, group_id=garage.dealer_group_id, roles=frozenset(),
        is_dealer_manager=True,
    )
    items: list[dict] = []
    cursor = None
    while True:
        query = {"q": "", "limit": 2, **params, **({"cursor": cursor} if cursor else {})}
        response = client.get(SEARCH, params=query, headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200, response.text
        page = response.json()["filtered"]
        items += page["items"]
        cursor = page["nextCursor"]
        if cursor is None:
            assert (page["total"], page["totalIsEstimate"]) == (min(len(items), counted_to), len(items) > counted_to)
            return items


def _plates(client, garage: Dealership, **params) -> list[str | None]:
    return [item["plate"] for item in _items(client, garage, **params)]


def _on(monkeypatch, day: dt.date) -> None:
    """The Swiss day is `day` from here on; nothing else happens."""

    monkeypatch.setattr(plate_service, "swiss_today", lambda: day)


# --- every writer leaves the row as the car is -----------------------------------------------------


def test_a_car_entered_by_hand_has_its_row_worked_out(db_session, groups):
    ours, _theirs = groups
    car = create_vehicle_mdm(
        db_session, vin=unique_vin(), catalogue_variant_id=_variant(db_session, "Kia").id,
        known_to_group=ours.dealer_group_id,
    )

    assert _rows(db_session, car, "vin") == {ours.dealer_group_id: car.vin}
    assert _rows(db_session, car, "grid_make") == {ours.dealer_group_id: "Kia"}
    assert _rows(db_session, car, "refresh_due_on") == {ours.dealer_group_id: None}
    assert stale_list_rows(db_session) == []


def test_a_changed_record_changes_the_row_of_every_group_that_knows_it(db_session, groups):
    ours, theirs = groups
    car = _car(db_session, ours, theirs)
    data = VehicleMdmUpdate(first_registration_date=dt.date(2021, 5, 4), stammnummer="683535588")

    update_vehicle_mdm(db_session, vehicle=car, data=data, actor_id=None, tenant_id=ours.id)

    both = {ours.dealer_group_id, theirs.dealer_group_id}
    assert _rows(db_session, car, "first_registration_date") == dict.fromkeys(both, dt.date(2021, 5, 4))
    assert _rows(db_session, car, "stammnummer") == dict.fromkeys(both, "683535588")
    assert _rows(db_session, car, "updated_at") == dict.fromkeys(both, car.updated_at)
    assert stale_list_rows(db_session) == []


@pytest.mark.parametrize("commit", [True, False])
def test_a_mileage_reaches_the_row_of_every_group_that_knows_the_car(db_session, groups, commit):
    ours, theirs = groups
    car = _car(db_session, ours, theirs)

    _reading(db_session, car, theirs, 48_500, commit=commit)
    _reading(db_session, car, theirs, 12_000, days_ago=30, commit=commit)  # older: not the current one
    db_session.commit()

    assert _rows(db_session, car, "grid_mileage") == {ours.dealer_group_id: 48_500, theirs.dealer_group_id: 48_500}
    assert stale_list_rows(db_session) == []


def test_a_mileage_moved_to_the_corrected_car_leaves_the_wrong_ones_row(db_session, groups, today):
    ours, _theirs = groups
    wrong, right = _car(db_session, ours), _car(db_session, ours)
    stay = uuid.uuid4()

    def fact(car: VehicleMdm, minutes: int, **more) -> OutboxMessage:
        return OutboxMessage(
            id=uuid.uuid4(), event_type="aftersales.service_stay.began", tenant_id=ours.id, aggregate_id=stay,
            occurred_at=utcnow() + dt.timedelta(minutes=minutes),
            payload={"vehicleId": str(car.id), "arrivalMileage": 61_000, "arrivedOn": today.isoformat(), **more},
        )

    apply_stay_message(db_session, fact(wrong, 0), moments=[ServiceStayMoment.ARRIVAL])
    db_session.commit()
    assert _rows(db_session, wrong, "grid_mileage") == {ours.dealer_group_id: 61_000}

    apply_stay_message(
        db_session, fact(right, 1, correctedFromVehicleId=str(wrong.id)), moments=[ServiceStayMoment.ARRIVAL]
    )
    db_session.commit()

    assert _rows(db_session, wrong, "grid_mileage") == {ours.dealer_group_id: None}
    assert _rows(db_session, right, "grid_mileage") == {ours.dealer_group_id: 61_000}
    assert stale_list_rows(db_session) == []


def test_a_stock_purchase_that_teaches_the_record_teaches_the_row(db_session, groups):
    ours, theirs = groups
    car = _car(db_session, ours, theirs)
    configuration = VehicleConfiguration(
        tenant_id=ours.id, source=ConfigurationSource.MANUAL, mode=ConfigurationMode.RECORD,
        match_method=ConfigurationMatchMethod.MANUAL, catalogue_variant_id=_variant(db_session, "Škoda", "Octavia").id,
        first_registration_date=dt.date(2022, 3, 1), brand_display_name="Škoda", model_group_name="Octavia",
        variant_name="1.0",
    )
    db_session.add(configuration)
    db_session.commit()

    learn_from_stock_purchase(
        db_session, tenant_id=ours.id, vehicle_id=car.id, configuration_id=configuration.id, odometer_km=None,
        occurred_at=utcnow(),
    )
    db_session.commit()

    both = {ours.dealer_group_id, theirs.dealer_group_id}
    assert _rows(db_session, car, "grid_model") == dict.fromkeys(both, "Octavia")
    assert _rows(db_session, car, "catalogue_match_status") == dict.fromkeys(both, CatalogueMatchStatus.MATCHED)
    assert _rows(db_session, car, "first_registration_date") == dict.fromkeys(both, dt.date(2022, 3, 1))
    assert stale_list_rows(db_session) == []


def test_a_corrected_vin_is_the_rows_vin(db_session, groups):
    ours, _theirs = groups
    car = _car(db_session, ours)
    right = unique_vin()

    correct_vehicle_vin(
        db_session, vehicle_id=car.id, old_vin=car.vin, new_vin=right, reason="typing", actor_id=None, tenant_id=ours.id
    )

    assert _rows(db_session, car, "vin") == {ours.dealer_group_id: right}
    assert stale_list_rows(db_session) == []


def test_a_plate_recorded_moved_and_ended_is_so_on_every_cars_row(db_session, groups, today):
    ours, _theirs = groups
    first, second = _car(db_session, ours), _car(db_session, ours)
    group = ours.dealer_group_id
    row = seed_plate(db_session, vehicle_id=first.id, group_id=group, plate="ZH 111200", valid_from=today - 10 * DAY)
    assert _rows(db_session, first, "grid_plate") == {group: "ZH 111200"}

    moved = plate_service.record_plate(
        db_session, vehicle_id=second.id, group_id=group, recording_tenant_id=ours.id, actor_id=None, plate="ZH 111200",
        canton="ZH", valid_from=today, move_from=[plate_service.PlateVersionRef(row.id, row.version)],
    )
    db_session.commit()
    assert (_rows(db_session, first, "grid_plate"), _rows(db_session, second, "grid_plate")) == (
        {group: None}, {group: "ZH 111200"},
    )
    assert stale_list_rows(db_session) == []

    plate_service.correct_assignment(
        db_session, moved, vehicle_id=first.id, valid_to=None, actor_id=None, tenant_id=ours.id, reason="wrong VIN"
    )
    db_session.commit()
    assert (_rows(db_session, first, "grid_plate"), _rows(db_session, second, "grid_plate")) == (
        {group: "ZH 111200"}, {group: None},
    )
    assert stale_list_rows(db_session) == []

    plate_service.end_plate(
        db_session, row=moved, valid_to=today, expected_version=moved.version, actor_id=None, tenant_id=ours.id
    )
    db_session.commit()
    assert _rows(db_session, first, "grid_plate") == {group: "ZH 111200"}  # current until midnight
    assert _rows(db_session, first, "refresh_due_on") == {group: today + DAY}
    assert stale_list_rows(db_session) == []


def test_a_merge_gives_the_survivors_row_the_duplicates_plate_and_mileage(db_session, groups):
    ours, theirs = groups
    survivor, duplicate = _car(db_session, ours), _car(db_session, ours, theirs)
    seed_plate(db_session, vehicle_id=duplicate.id, group_id=ours.dealer_group_id, plate="BE 111201")
    _reading(db_session, duplicate, ours, 77_000)

    merge_vehicles(db_session, survivor_id=survivor.id, duplicate_id=duplicate.id, actor_id=uuid.uuid4())

    assert _rows(db_session, duplicate, "vin") == {}
    assert _rows(db_session, survivor, "grid_plate") == {ours.dealer_group_id: "BE 111201", theirs.dealer_group_id: None}
    assert _rows(db_session, survivor, "grid_mileage") == {ours.dealer_group_id: 77_000, theirs.dealer_group_id: 77_000}
    assert stale_list_rows(db_session) == []


def test_a_plate_of_another_group_is_on_that_groups_row_alone(client, db_session, groups):
    """ADR-039: neither group ever learns the other's plate, though both list the car."""

    ours, theirs = groups
    car = _car(db_session, ours, theirs)
    seed_plate(db_session, vehicle_id=car.id, group_id=theirs.dealer_group_id, plate="AG 111202")

    assert _rows(db_session, car, "grid_plate") == {ours.dealer_group_id: None, theirs.dealer_group_id: "AG 111202"}
    assert _plates(client, ours) == [None]
    assert _items(client, ours, filter="plate:contains:111202") == []
    forget_list_values(db_session)  # and worked out live
    assert (_plates(client, ours), _plates(client, theirs)) == ([None], ["AG 111202"])
    assert _items(client, ours, filter="plate:contains:111202") == []


# --- two writers at once ---------------------------------------------------------------------------


@pytest.mark.parametrize("row_first", [True, False])
def test_a_mileage_and_a_new_groups_row_written_at_once_leave_both_rows_right(db_session, engine, groups, row_first):
    """Each would work the row out without the other's change, were it not for the car's lock."""

    ours, theirs = groups
    car = _car(db_session, ours)
    waited = threading.Event()

    def note(db: Session) -> None:
        note_group_knows(db, group_id=theirs.dealer_group_id, vehicle_id=car.id)

    def read(db: Session) -> None:
        _reading(db, car, ours, 90_000, commit=False)

    first, second = (note, read) if row_first else (read, note)

    def run_second() -> None:
        with Session(engine) as db:
            second(db)
            waited.set()
            db.commit()

    with Session(engine) as db:
        first(db)
        thread = threading.Thread(target=run_second)
        thread.start()
        assert not waited.wait(0.5), "the second writer waits for the car"
        db.commit()
    thread.join(timeout=LOCK_WAIT_SECONDS)
    assert not thread.is_alive()

    db_session.expire_all()
    assert _rows(db_session, car, "grid_mileage") == {ours.dealer_group_id: 90_000, theirs.dealer_group_id: 90_000}
    assert stale_list_rows(db_session) == []


def test_naming_a_car_the_group_already_knows_waits_for_nobody(db_session, engine, groups):
    """The common case, a fact about a car in the list, takes no lock on the car."""

    ours, _theirs = groups
    car = _car(db_session, ours)
    with Session(engine) as holder, Session(engine) as other:
        refresh_list_rows(holder, [car.id])
        other.connection().exec_driver_sql("SET LOCAL lock_timeout = '500ms'")
        assert note_group_knows(other, group_id=ours.dealer_group_id, vehicle_id=car.id) is False
        other.rollback()
        holder.rollback()


# --- the calendar ----------------------------------------------------------------------------------


def test_a_plate_that_starts_or_ends_at_midnight_is_right_the_next_morning_without_the_job(
    client, db_session, groups, monkeypatch, today
):
    ours, _theirs = groups
    starts, ends, stays = (_car(db_session, ours) for _ in range(3))
    group = ours.dealer_group_id
    seed_plate(db_session, vehicle_id=starts.id, group_id=group, plate="ZH 300", valid_from=today + DAY)
    seed_plate(db_session, vehicle_id=ends.id, group_id=group, plate="ZH 100", valid_from=today - DAY, valid_to=today)
    seed_plate(db_session, vehicle_id=stays.id, group_id=group, plate="ZH 200", valid_from=today - DAY)
    assert _plates(client, ours, sort="plate:asc") == ["ZH 100", "ZH 200", None]
    assert known_rows(db_session, group_id=group).rows is GroupVehicle

    _on(monkeypatch, today + DAY)

    assert known_rows(db_session, group_id=group).rows is not GroupVehicle
    assert _plates(client, ours, sort="plate:asc") == ["ZH 200", "ZH 300", None]
    assert _plates(client, ours, sort="plate:desc") == ["ZH 300", "ZH 200", None]
    assert _plates(client, ours, filter="plate:equals:zh300") == ["ZH 300"]
    assert _plates(client, ours, filter="plate:equals:zh100") == []
    # The stored rows still say what they said yesterday; the daily fill writes them again.
    assert _rows(db_session, starts, "grid_plate") == {group: None}
    assert fill_group_vehicles(db_session).refreshed == 2
    assert _rows(db_session, starts, "grid_plate") == {group: "ZH 300"}
    assert known_rows(db_session, group_id=group).rows is GroupVehicle
    assert _plates(client, ours, sort="plate:asc") == ["ZH 200", "ZH 300", None]


# --- a fact on its way -------------------------------------------------------------------------------


def _pending_fact(db: Session, garage: Dealership, car: VehicleMdm) -> OutboxMessage:
    event = OutboxEvent(
        event_type="valuation.created", tenant_id=garage.id, producer="valuation", aggregate_type="valuation",
        aggregate_id=uuid.uuid4(), payload={"vehicleId": str(car.id)},
    )
    message = publish(db, event)
    db.commit()
    return message


@pytest.mark.parametrize("sort", ["mileage:asc", "mileage:desc", "make:asc", "vehicleNumber:desc"])
def test_a_car_whose_fact_is_pending_is_in_its_place_and_paging_across_it_loses_none(client, db_session, groups, sort):
    ours, theirs = groups
    known = [_car(db_session, ours, variant=_variant(db_session, make)) for make in ("Audi", "Kia", "Volvo", "VW")]
    new = _car(db_session, theirs, variant=_variant(db_session, "Mazda"))
    for car, value in zip([*known, new], (10_000, 20_000, 40_000, 50_000, 30_000), strict=True):
        _reading(db_session, car, theirs, value)
    db_session.execute(
        update(GroupVehicle).where(GroupVehicle.vehicle_id == new.id, GroupVehicle.group_id == ours.dealer_group_id)
        .values(known_since=utcnow())
    )
    message = _pending_fact(db_session, ours, new)
    assert _rows(db_session, new, "vin").keys() == {theirs.dealer_group_id}

    items = _items(client, ours, sort=sort)
    field, direction = sort.split(":")
    values = [item[field] for item in items]
    assert len(items) == 5 and str(new.id) in {item["id"] for item in items}
    assert values == sorted(values, key=lambda value: value.lower() if isinstance(value, str) else value, reverse=direction == "desc")

    # Consumed while the message still says «pending»: the car is in both places, and shows once.
    handle_group_vehicle_message(db_session, message)
    db_session.commit()
    assert [item["id"] for item in _items(client, ours, sort=sort)] == [item["id"] for item in items]


# --- the catalogue -----------------------------------------------------------------------------------


def test_a_renamed_brand_filters_at_once_and_takes_its_place_with_the_daily_fill(client, db_session, groups):
    ours, _theirs = groups
    variants = [_variant(db_session, make) for make in ("Audi", "Kia", "VW")]
    for variant in variants:
        _car(db_session, ours, variant=variant)
    kia = db_session.get(ModelGroup, variants[1].model_group_id).brand
    kia.display_name = "Zeekr"
    db_session.commit()

    def makes(**params) -> list[str]:
        return [item["make"] for item in _items(client, ours, **params)]

    assert makes(filter="make:equals:zeekr") == ["Zeekr"]
    assert makes(filter="make:contains:Kia") == []
    assert makes(q="zeekr") == ["Zeekr"]
    assert sorted(makes(filter="make:notEquals:Audi")) == ["VW", "Zeekr"]
    assert makes(sort="make:asc") == ["Audi", "Zeekr", "VW"]  # the new name, still in the old one's place
    assert fill_group_vehicles(db_session).refreshed == 1
    assert makes(sort="make:asc") == ["Audi", "VW", "Zeekr"]


# --- the equipment texts ------------------------------------------------------------------------------


def test_an_equipment_filter_matches_whole_values_and_never_across_two(client, db_session, groups):
    ours, _theirs = groups
    car = _car(db_session, ours)
    car.extras = ["Navi", "Sitzheizung vorn", "x" * 5_000]
    car.eigenschaften = ["50% Rabatt"]
    refresh_list_rows(db_session, [car.id])
    db_session.commit()

    def finds(predicate: str) -> bool:
        return bool(_items(client, ours, filter=predicate))

    assert finds("extras:equals:navi") and finds("extras:contains:HEIZUNG")
    assert not finds("extras:equals:sitzheizung") and finds("extras:notEquals:sitzheizung")
    assert not finds("extras:notEquals:Navi")
    assert not finds("extras:contains:navi\x1fsitz") and not finds("extras:contains:navisitz")
    assert finds("eigenschaften:contains:50%") and not finds("eigenschaften:contains:5_%")
    # A provider's text has no length limit; what a list sorts by has one, or no index could hold it.
    car.extras = ["y" * 5_000]
    refresh_list_rows(db_session, [car.id])
    db_session.commit()
    assert _rows(db_session, car, "grid_extras_sort") == {ours.dealer_group_id: "y" * 200}


# --- the nightly check ----------------------------------------------------------------------------------

_CHECK = "vehicle_group_vehicle list values differ from the car"


def _findings(db: Session) -> list[uuid.UUID]:
    check = next(check for check in vehicle_reconciliation.CHECKS if check.label == _CHECK)
    db.execute(delete(ReconciliationOrphan))
    with contextlib.suppress(ReconciliationAlarm):  # raised once the findings are stored
        run_reconciliation(db, context="vehicle", checks=[check])
    return list(db.scalars(select(ReconciliationOrphan.source_row_id)))


@pytest.mark.parametrize(("few", "threshold"), [(2, 10_000), (200, 10_000), (200, 2), (2, 2)])
def test_a_condition_many_or_few_cars_match_counts_and_pages_the_same(
    client, db_session, groups, monkeypatch, few, threshold
):
    """Few matches are read once and then by their ids; more are counted, then read in the sort's order. With
    more than the count goes to, the ids at hand are some of the matches: the page is never cut from them."""

    monkeypatch.setattr(list_query, "FEW_MATCHES", few)
    monkeypatch.setattr(get_settings(), "count_exact_threshold", threshold)
    ours, theirs = groups
    kia, seat = _variant(db_session, "Kia", "Sportage"), _variant(db_session, "Seat", "Leon")
    cars = [_car(db_session, ours, variant=kia) for _ in range(3)] + [_car(db_session, ours, variant=seat)]
    _car(db_session, theirs, variant=kia)  # another group's
    merged = _car(db_session, ours, variant=kia)
    db_session.execute(  # a merge the row has not followed yet (`follow_missed_merges`)
        update(VehicleMdm).where(VehicleMdm.id == merged.id).values(merged_into_vehicle_id=cars[0].id)
    )
    db_session.commit()
    newest_first = [str(car.id) for car in reversed(cars)]

    def ids(**params) -> list[str]:  # `_items` holds the total to the cars paged through
        return [item["id"] for item in _items(client, ours, sort="vehicleNumber:desc", counted_to=threshold, **params)]

    assert ids() == newest_first
    assert ids(filter="make:equals:kia") == newest_first[1:]
    assert ids(filter="make:notEquals:kia") == newest_first[:1]
    assert ids(filter="make:equals:zzz") == []
    assert ids(q="sport") == newest_first[1:]
    assert ids(q=cars[1].vin[3:].lower()) == [str(cars[1].id)]
    assert ids(q="no car has this") == []


def test_a_row_a_writer_missed_is_reported_and_left_to_the_fill(db_session, groups):
    ours, _theirs = groups
    right, wrong = _car(db_session, ours), _car(db_session, ours)
    assert _findings(db_session) == []
    db_session.execute(update(GroupVehicle).where(GroupVehicle.vehicle_id == wrong.id).values(grid_mileage=1))
    db_session.commit()

    row_id = db_session.scalar(select(GroupVehicle.id).where(GroupVehicle.vehicle_id == wrong.id))
    assert _findings(db_session) == [row_id]
    assert _rows(db_session, wrong, "grid_mileage") == {ours.dealer_group_id: 1}
    assert stale_list_rows(db_session) == [wrong.id]
    assert fill_group_vehicles(db_session).refreshed == 1
    assert _findings(db_session) == []
    assert _rows(db_session, right, "grid_mileage") == {ours.dealer_group_id: None}


def test_a_due_plate_and_a_renamed_brand_are_no_finding(db_session, groups, monkeypatch, today):
    ours, _theirs = groups
    variant = _variant(db_session, "Kia")
    car = _car(db_session, ours, variant=variant)
    seed_plate(db_session, vehicle_id=car.id, group_id=ours.dealer_group_id, plate="ZH 111203", valid_to=today)
    db_session.get(ModelGroup, variant.model_group_id).brand.display_name = "Zeekr"
    db_session.commit()
    assert _findings(db_session) == []

    _on(monkeypatch, today + DAY)
    assert db_session.scalar(select(VehiclePlate.valid_to)) == today
    assert _findings(db_session) == []
    assert stale_list_rows(db_session) == [car.id]
