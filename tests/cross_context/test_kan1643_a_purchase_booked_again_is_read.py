"""KAN-1643 — a purchase booked again after its storno gives the vehicle record the km it was
booked with.

Vehicle read a bought car's km from `inventory.pipeline_vehicle.vin_assigned` alone. A stornoed car
keeps its VIN and its record, so booking it again assigns nothing: Stock carried the new take-over km
(KAN-1265, ruling cc) and the record's history kept the first booking's figure. Now
`inventory.stock_item.purchased` names the km too and says whether the booking promoted the car;
Vehicle reads the one that did not (`vehicle.odometer_on_stock_purchase`).

Over HTTP, and every fact delivered by the worker's own registry (`app.worker.register_handlers`
through `poll_once`): a consumer missing from it fails this test. On Postgres.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker

from app.core.outbox_model import OutboxMessage, OutboxStatus
from app.core.outbox_transport import InProcessTransport
from app.core.outbox_worker import poll_once
from app.vehicle.models.vehicle_history import OdometerSource
from app.vehicle.services.plate import swiss_today
from app.vehicle.services.vehicle_history import record_odometer_reading
from app.worker import register_handlers
from tests.inventory.test_inventory_purchase_configuration_vin import _tenant_of
from tests.inventory.test_inventory_purchase_promotes import _auth, _create, _purchase, _token
from tests.vin_support import unique_vin

VIN_ASSIGNED = "inventory.pipeline_vehicle.vin_assigned"
PURCHASED = "inventory.stock_item.purchased"


def _deliver(engine, db_session) -> None:
    transport = InProcessTransport(sessionmaker(bind=engine, autoflush=False, expire_on_commit=False))
    register_handlers(transport)
    while (result := poll_once(db_session, transport)).claimed:
        assert (result.retried, result.dead) == (0, 0), db_session.scalars(
            select(OutboxMessage.last_error).where(OutboxMessage.status != OutboxStatus.PUBLISHED)
        ).all()
    db_session.expire_all()


def _deliver_again(engine, db_session) -> None:
    """At-least-once: the worker is handed every fact a second time."""

    db_session.execute(update(OutboxMessage).values(status=OutboxStatus.PENDING, published_at=None))
    db_session.commit()
    _deliver(engine, db_session)


def _happened_on(db_session, item_id: str, day: dt.date) -> None:
    """The facts of the car's first booking are of an earlier day."""

    noon = dt.datetime.combine(day, dt.time(12), tzinfo=dt.UTC)
    db_session.execute(update(OutboxMessage).where(OutboxMessage.aggregate_id == uuid.UUID(item_id)).values(occurred_at=noon))
    db_session.commit()


def _book(client, token: str, item: dict, *, km: int, **extra: object) -> dict:
    response = _purchase(client, token, item, odometerKm=km, **extra)
    assert response.status_code == 200, response.text
    return response.json()


def _storno(client, token: str, item: dict) -> dict:
    response = client.post(
        f"/v1/inventory/stock-items/{item['id']}/purchase/storno",
        json={"reason": "Falscher Kilometerstand"},
        headers=_auth(token, **{"If-Match": str(item["version"])}),
    )
    assert response.status_code == 200, response.text
    read = client.get(f"/v1/inventory/stock-items/{item['id']}", headers=_auth(token))
    assert read.status_code == 200, read.text
    return read.json()


def _readings(client, token: str, vehicle_id: str) -> list[tuple[int, str, str]]:
    """Newest first, as the Vehicle 360 lists them."""

    response = client.get(f"/v1/vehicle-mdm/{vehicle_id}/odometer-readings", headers=_auth(token))
    assert response.status_code == 200, response.text
    return [(r["value"], r["source"], r["readingDate"]) for r in response.json()]


@pytest.fixture
def token(client) -> str:
    return _token(client)


def test_booked_again_with_another_km_the_record_gets_that_reading_once(client, db_session, engine, token):
    first_day, today = swiss_today() - dt.timedelta(days=5), swiss_today()
    bought = _book(client, token, _create(client, db_session, token), km=48_500, vin=unique_vin())
    vehicle_id = bought["vehicleId"]
    _happened_on(db_session, bought["id"], first_day)
    _deliver(engine, db_session)
    # The first booking states its km in two facts; the record holds it once.
    assert _readings(client, token, vehicle_id) == [(48_500, "stock_purchase", first_day.isoformat())]

    again = _book(client, token, _storno(client, token, bought), km=48_900)
    assert again["vehicleId"] == vehicle_id
    _deliver(engine, db_session)
    expected = [
        (48_900, "stock_purchase", today.isoformat()),
        (48_500, "stock_purchase", first_day.isoformat()),
    ]
    assert _readings(client, token, vehicle_id) == expected

    _deliver_again(engine, db_session)
    assert _readings(client, token, vehicle_id) == expected


def test_booked_again_with_the_same_km_the_record_gets_nothing(client, db_session, engine, token):
    """Whatever was read in between: the workshop's higher km does not make the booking's a new one."""

    bought = _book(client, token, _create(client, db_session, token), km=48_500, vin=unique_vin())
    vehicle_id = bought["vehicleId"]
    _deliver(engine, db_session)
    record_odometer_reading(
        db_session, vehicle_id=uuid.UUID(vehicle_id), value=48_520, reading_date=swiss_today(),
        source=OdometerSource.SERVICE_VISIT, recording_tenant_id=_tenant_of(token),
    )

    _book(client, token, _storno(client, token, bought), km=48_500)
    _deliver(engine, db_session)

    assert sorted(value for value, _, _ in _readings(client, token, vehicle_id)) == [48_500, 48_520]


def test_a_km_corrected_on_the_car_before_it_is_booked_again_reaches_the_record(client, db_session, engine, token):
    """Stock's own km is already the booked one, the record's is not: what the record was told decides."""

    bought = _book(client, token, _create(client, db_session, token), km=48_500, vin=unique_vin())
    _deliver(engine, db_session)
    stornoed = _storno(client, token, bought)
    corrected = client.patch(
        f"/v1/inventory/stock-items/{bought['id']}",
        json={"odometerKm": 48_900},
        headers=_auth(token, **{"If-Match": str(stornoed["version"])}),
    )
    assert corrected.status_code == 200, corrected.text

    _book(client, token, corrected.json(), km=48_900)
    _deliver(engine, db_session)

    assert sorted(value for value, _, _ in _readings(client, token, bought["vehicleId"])) == [48_500, 48_900]


def test_another_betriebs_reading_of_the_car_is_not_this_ones(client, db_session, engine, token):
    vin = unique_vin()
    bought = _book(client, token, _create(client, db_session, token), km=48_500, vin=vin)
    vehicle_id = bought["vehicleId"]
    stornoed = _storno(client, token, bought)
    other = _token(client)
    assert _book(client, other, _create(client, db_session, other), km=48_900, vin=vin)["vehicleId"] == vehicle_id
    _deliver(engine, db_session)

    same = _book(client, token, stornoed, km=48_500)
    _deliver(engine, db_session)
    assert sorted(value for value, _, _ in _readings(client, token, vehicle_id)) == [48_500, 48_900]

    _book(client, token, _storno(client, token, same), km=48_900)
    _deliver(engine, db_session)
    assert sorted(value for value, _, _ in _readings(client, token, vehicle_id)) == [48_500, 48_900, 48_900]


@pytest.mark.parametrize("late", [VIN_ASSIGNED, PURCHASED])
@pytest.mark.parametrize(("km_again", "expected"), [(48_500, [48_500]), (48_900, [48_500, 48_900])])
def test_a_fact_of_the_first_booking_arriving_last_adds_its_km_at_most_once(
    client, db_session, engine, token, late, km_again, expected
):
    """Delivery is unordered: one of the first booking's facts failed, and is delivered after the second's."""

    bought = _book(client, token, _create(client, db_session, token), km=48_500, vin=unique_vin())
    fact = db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == late, OutboxMessage.aggregate_id == uuid.UUID(bought["id"])
        )
    ).one()
    fact.status = OutboxStatus.DEAD
    db_session.commit()
    _book(client, token, _storno(client, token, bought), km=km_again)
    _deliver(engine, db_session)

    fact = db_session.get(OutboxMessage, fact.id)
    fact.status = OutboxStatus.PENDING
    db_session.commit()
    _deliver(engine, db_session)

    assert sorted(value for value, _, _ in _readings(client, token, bought["vehicleId"])) == expected


def test_the_purchase_names_its_km_and_whether_it_promoted_the_car(client, db_session, token):
    bought = _book(client, token, _create(client, db_session, token), km=48_500, vin=unique_vin())
    _book(client, token, _storno(client, token, bought), km=48_900)

    payloads = db_session.scalars(
        select(OutboxMessage.payload)
        .where(OutboxMessage.event_type == PURCHASED, OutboxMessage.aggregate_id == uuid.UUID(bought["id"]))
        .order_by(OutboxMessage.id)
    ).all()
    assert [(p["odometerKm"], p["promoted"]) for p in payloads] == [(48_500, True), (48_900, False)]
