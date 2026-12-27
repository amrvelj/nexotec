"""KAN-1653 (1): right after «Fahrzeug ist da» the order shows the mileage just typed.

The readings are Vehicle's and learn an arrival or a departure from the stay's fact, a moment later.
Until then `vehicleMileage` answered the reading of before. It is now the newer of Vehicle's latest
and the one the order's own stay took, so the answer is the same before the fact arrives and after."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from app.core.auth import AccessRole
from app.core.outbox_model import OutboxMessage
from app.core.relative_dates import today_in_session_zone
from app.vehicle.consumers import handle_stay_arrived_message, handle_stay_departed_message
from app.vehicle.models.vehicle_history import OdometerSource
from app.vehicle.public import current_mileage
from app.vehicle.services.vehicle_history import record_odometer_reading
from tests.aftersales.service_order_support import (
    add_job,
    add_position,
    create_order,
    headers,
    make_betrieb,
    make_car_before_vin,
    make_contact,
    make_vehicle,
)
from tests.identity_support import create_user


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _reading(db, betrieb, car: uuid.UUID, value: int, *, days_ago: int = 0) -> None:
    record_odometer_reading(db, vehicle_id=car, value=value, source=OdometerSource.MANUAL,
                            reading_date=today_in_session_zone()[0] - dt.timedelta(days=days_ago),
                            recording_tenant_id=betrieb.id)


def _order(client, db, betrieb, car: uuid.UUID) -> dict:
    return _ok(create_order(client, betrieb, make_contact(db, betrieb).id, car), 201)


def _arrive(client, betrieb, order: dict, mileage: int) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": mileage},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _read(client, betrieb, order: dict) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))


def _deliver(db, event_type: str, handler) -> None:
    message = db.scalar(select(OutboxMessage).where(OutboxMessage.event_type == event_type))
    assert message is not None
    handler(db, message)
    db.commit()


def test_the_arrivals_answer_shows_the_mileage_just_typed(client, db_session, betrieb):
    car = make_vehicle(db_session)
    _reading(db_session, betrieb, car, 40_000, days_ago=200)
    order = _order(client, db_session, betrieb, car)
    assert order["vehicleMileage"] == 40_000

    after = _arrive(client, betrieb, order, 42_000)

    assert current_mileage(db_session, car) == 40_000  # the fact is not delivered yet
    assert after["vehicleMileage"] == 42_000
    assert _read(client, betrieb, order)["vehicleMileage"] == 42_000
    assert after["stay"]["handoverPreviousMileage"] == 42_000


def test_a_reading_of_the_same_day_from_before_the_arrival_is_the_older_one(client, db_session, betrieb):
    car = make_vehicle(db_session)
    _reading(db_session, betrieb, car, 41_990)
    order = _order(client, db_session, betrieb, car)

    assert _arrive(client, betrieb, order, 42_000)["vehicleMileage"] == 42_000


def test_a_lower_mileage_typed_is_the_same_before_the_fact_arrives_and_after(client, db_session, betrieb):
    """A lower reading is taken and flagged (check 22), and it is the newest one: the head and both
    hints name it, whether Vehicle has learnt it or not."""

    car = make_vehicle(db_session)
    _reading(db_session, betrieb, car, 50_000, days_ago=30)
    after = _arrive(client, betrieb, _order(client, db_session, betrieb, car), 42_000)
    before_the_fact = (after["vehicleMileage"], after["stay"]["handoverPreviousMileage"])

    _deliver(db_session, "aftersales.service_stay.arrived", handle_stay_arrived_message)

    assert current_mileage(db_session, car) == 42_000
    read = _read(client, betrieb, after)
    assert (read["vehicleMileage"], read["stay"]["handoverPreviousMileage"]) == before_the_fact == (42_000, 42_000)


def test_a_reading_recorded_after_the_arrival_wins(client, db_session, betrieb):
    car = make_vehicle(db_session)
    order = _arrive(client, betrieb, _order(client, db_session, betrieb, car), 42_000)

    _reading(db_session, betrieb, car, 42_030)

    assert _read(client, betrieb, order)["vehicleMileage"] == 42_030


def test_an_older_day_recorded_after_the_arrival_does_not(client, db_session, betrieb):
    car = make_vehicle(db_session)
    order = _arrive(client, betrieb, _order(client, db_session, betrieb, car), 42_000)

    _reading(db_session, betrieb, car, 39_000, days_ago=90)

    assert _read(client, betrieb, order)["vehicleMileage"] == 42_000


def test_a_car_before_its_vin_shows_what_was_typed_at_its_arrival(client, db_session, betrieb):
    configuration = make_car_before_vin(db_session, betrieb)
    order = _ok(create_order(client, betrieb, make_contact(db_session, betrieb).id, None,
                             vehicleConfigurationId=str(configuration)), 201)
    assert order["vehicleMileage"] is None

    assert _arrive(client, betrieb, order, 42_000)["vehicleMileage"] == 42_000


def test_after_the_handover_the_mileage_of_the_departure_is_shown(client, db_session, betrieb):
    car = make_vehicle(db_session)
    tech = uuid.UUID(create_user(client, str(betrieb.id), firstName="Marco", lastName="Mechaniker", role="technician",
                                 accessRoles=["technician"], isDealerManager=False)["id"])
    order = add_job(client, betrieb, _order(client, db_session, betrieb, car))
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, kind="labour_fixed", text="Ölwechsel",
                             labourCategoryId=str(betrieb.category_id), unitPrice="120.00", priceEntered="net"), 201)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                            json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "accepted"}]},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    order = _arrive(client, betrieb, order, 42_000)
    _ok(client.post(f"/v1/technician/positions/{order['jobs'][0]['positions'][0]['id']}/done", json={},
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech, if_match=order["version"])))
    _ok(client.post(f"/v1/service-orders/{order['id']}/ready-for-billing", json={},
                    headers=headers(betrieb, if_match=_read(client, betrieb, order)["version"])), 201)

    left = _ok(client.post(f"/v1/service-orders/{order['id']}/handover",
                           json={"takenBy": "other", "takenByName": "Lisa Fahrer", "keyHandedOver": True,
                                 "mileage": 42_100},
                           headers=headers(betrieb, if_match=_read(client, betrieb, order)["version"])), 201)
    assert left["vehicleMileage"] == 42_100

    # The arrival's fact, delivered only now, records its 42'000 after the departure's 42'100.
    _deliver(db_session, "aftersales.service_stay.arrived", handle_stay_arrived_message)
    assert current_mileage(db_session, car) == 42_000
    assert _read(client, betrieb, order)["vehicleMileage"] == 42_100
    _deliver(db_session, "aftersales.service_stay.departed", handle_stay_departed_message)
    assert _read(client, betrieb, order)["vehicleMileage"] == 42_100
