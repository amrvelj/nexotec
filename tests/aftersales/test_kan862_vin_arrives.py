"""KAN-862 PR-3 (ADR-242 (4); criteria 3 and 4): the VIN arrives.

Entered on the order («VIN eintragen») or with «Fahrzeug ist da», the VIN finds or creates the car's
record in Vehicles; every order and stay of that car in the Betrieb points to it from then on; a
running stay joins the record's running stay (check 23); the arrival's mileage reaches the record
with the arrival's day; the planner's bookings follow; reconciliation reports a half-done entry.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, update

from app.aftersales import reconciliation
from app.aftersales.models.service_order import ServiceOrder
from app.aftersales.models.service_stay import ServiceOrderStay, ServiceStay
from app.core.auth import AccessRole
from app.core.consumer import consume_once
from app.core.reconciliation import StateCheck, find_rows_in_state
from app.planning.consumers import handle_order_vehicle_identified_message
from app.vehicle.consumers import handle_stay_vehicle_identified_message
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.vehicle_history import VehicleOdometerReading
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.public import assign_vin_to_record_configuration
from tests.aftersales.service_order_support import (
    create_order,
    headers,
    make_betrieb,
    make_car_before_vin,
    make_contact,
)
from tests.aftersales.test_kan862_order_without_vin import (
    PLATE,
    _accepted_and_here,
    _arrive,
    _messages,
    _ok,
    _order_before_vin,
    _reason,
    _technician,
)
from tests.vin_support import unique_vin


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _enter_vin(client, betrieb, order: dict, vin: str):
    return client.post(f"/v1/service-orders/{order['id']}/vin", json={"vin": vin},
                       headers=headers(betrieb, if_match=order["version"]))


def _record(db_session, vin: str) -> VehicleMdm:
    db_session.expire_all()
    return db_session.scalars(select(VehicleMdm).where(VehicleMdm.vin == vin)).one()


# --- criterion 3: the VIN finds or creates the record; the order points to it -------------------------


def test_the_vin_entered_on_the_order_creates_the_record_and_the_order_points_to_it(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _order_before_vin(client, db_session, betrieb, configuration_id)
    vin = unique_vin()

    entered = _ok(_enter_vin(client, betrieb, order, vin.lower()))  # normalised by Vehicle

    record = _record(db_session, vin)
    assert entered["vehicleId"] == str(record.id)
    assert entered["vinMissing"] is False
    assert entered["vehicleConfigurationId"] == str(configuration_id)  # the car's history stays
    assert entered["vehicleLabel"].endswith(vin)
    assert entered["version"] == order["version"] + 1
    configuration = db_session.get(VehicleConfiguration, configuration_id)
    assert (configuration.vin, configuration.vehicle_id) == (vin, record.id)
    history = _ok(client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)))
    assert "service_order_vin_entered" in {row["action"] for row in history["items"]}
    [fact] = _messages(db_session, "aftersales.service_order.vehicle_identified", order["id"])
    assert (fact.payload["vehicleId"], fact.payload["configurationId"]) == (str(record.id), str(configuration_id))
    assert fact.payload["vehicleLabel"] == entered["vehicleLabel"]


def test_a_vin_already_in_the_register_finds_that_record(client, db_session, betrieb):
    from tests.aftersales.service_order_support import make_vehicle

    existing = db_session.get(VehicleMdm, make_vehicle(db_session))
    order = _order_before_vin(client, db_session, betrieb)

    entered = _ok(_enter_vin(client, betrieb, order, existing.vin))

    assert entered["vehicleId"] == str(existing.id)
    assert db_session.scalars(select(VehicleMdm).where(VehicleMdm.vin == existing.vin)).all() == [existing]


def test_every_order_of_that_car_in_the_betrieb_follows(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    first = _order_before_vin(client, db_session, betrieb, configuration_id)
    second = _order_before_vin(client, db_session, betrieb, configuration_id)
    vin = unique_vin()

    _ok(_enter_vin(client, betrieb, first, vin))

    other = _ok(client.get(f"/v1/service-orders/{second['id']}", headers=headers(betrieb)))
    assert other["vehicleId"] == str(_record(db_session, vin).id)
    assert other["vinMissing"] is False
    history = _ok(client.get(f"/v1/service-orders/{second['id']}/history", headers=headers(betrieb)))
    [row] = [r for r in history["items"] if r["action"] == "service_order_vin_entered"]
    assert first["orderNumber"] in (row.get("reason") or "")


@pytest.mark.parametrize(
    ("vin", "status", "reason"),
    [("WVWZZZ1KZAW00000I", 422, "vin_invalid"), ("ABC", 422, "vin_invalid")],
)
def test_a_vin_that_is_no_vin_is_refused_and_nothing_moves(client, db_session, betrieb, vin, status, reason):
    order = _order_before_vin(client, db_session, betrieb)

    response = _enter_vin(client, betrieb, order, vin)

    assert response.status_code == status
    assert _reason(response) == reason
    assert _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))["vinMissing"] is True


def test_the_vin_is_entered_once_a_stale_version_or_a_cancelled_order_is_refused(client, db_session, betrieb):
    order = _order_before_vin(client, db_session, betrieb)
    stale = _enter_vin(client, betrieb, {**order, "version": order["version"] + 5}, unique_vin())
    assert stale.status_code == 409

    entered = _ok(_enter_vin(client, betrieb, order, unique_vin()))
    again = _enter_vin(client, betrieb, entered, unique_vin())
    assert again.status_code == 409
    assert _reason(again) == "service_order_vin_present"

    cancelled = _order_before_vin(client, db_session, betrieb)
    cancelled = _ok(client.post(f"/v1/service-orders/{cancelled['id']}/cancel", json={"reason": "Kunde zieht zurück"},
                                headers=headers(betrieb, if_match=cancelled["version"])))
    frozen = _enter_vin(client, betrieb, cancelled, unique_vin())
    assert frozen.status_code == 409
    assert _reason(frozen) == "service_order_frozen"


def test_another_betriebs_order_is_not_found(client, db_session, betrieb):
    other = make_betrieb(client, db_session)
    order = _order_before_vin(client, db_session, other)

    response = client.post(f"/v1/service-orders/{order['id']}/vin", json={"vin": unique_vin()},
                           headers=headers(betrieb, if_match=order["version"]))

    assert response.status_code == 404


# --- criterion 4 and check 23: the stay, its mileage, the record's running stay -----------------------


def test_the_stay_follows_and_the_arrivals_mileage_reaches_the_record_with_its_day(client, db_session, betrieb):
    order = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb))
    vin = unique_vin()

    entered = _ok(_enter_vin(client, betrieb, order, vin))

    record = _record(db_session, vin)
    stay = db_session.get(ServiceStay, uuid.UUID(order["stay"]["id"]))
    db_session.refresh(stay)
    assert stay.vehicle_id == record.id
    assert entered["stay"]["id"] == order["stay"]["id"]
    [fact] = _messages(db_session, "aftersales.service_stay.vehicle_identified", stay.id)
    consume_once(db_session, message=fact, consumer_name="vehicle.odometer_on_vin_entered",
                 handler=handle_stay_vehicle_identified_message)
    [reading] = db_session.scalars(select(VehicleOdometerReading).where(VehicleOdometerReading.vehicle_id == record.id))
    assert (reading.value, reading.reading_date.isoformat()) == (42_000, fact.payload["arrivedOn"])


def test_a_running_stay_joins_the_records_running_stay_check_23(client, db_session, betrieb):
    """The car came in twice: once under an order before its VIN, once under an order for its record."""
    from tests.aftersales.service_order_support import make_vehicle

    record_id = make_vehicle(db_session)
    record = db_session.get(VehicleMdm, record_id)
    contact = make_contact(db_session, betrieb)
    by_record = _arrive(client, betrieb, _ok(create_order(client, betrieb, contact.id, record_id), 201))
    before_vin = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb))

    entered = _ok(_enter_vin(client, betrieb, before_vin, record.vin))

    assert entered["stay"]["id"] == by_record["stay"]["id"]
    assert {o["orderNumber"] for o in entered["stay"]["orders"]} == {by_record["orderNumber"], before_vin["orderNumber"]}
    db_session.expire_all()
    running = db_session.scalars(
        select(ServiceStay).where(ServiceStay.tenant_id == betrieb.id, ServiceStay.departed_at.is_(None))
    ).all()
    assert [s.id for s in running] == [uuid.UUID(by_record["stay"]["id"])]
    assert db_session.get(ServiceStay, uuid.UUID(before_vin["stay"]["id"])) is None
    # The second arrival's mileage still reaches the record, with its own day.
    [fact] = _messages(db_session, "aftersales.service_stay.vehicle_identified", before_vin["stay"]["id"])
    assert fact.payload["vehicleId"] == str(record_id)
    links = db_session.scalars(select(ServiceOrderStay.stay_id).where(
        ServiceOrderStay.service_order_id == uuid.UUID(before_vin["id"]))).all()
    assert links == [uuid.UUID(by_record["stay"]["id"])]


def test_fahrzeug_ist_da_with_the_vin_enters_it_first_and_receives_the_car_on_its_record(client, db_session, betrieb):
    order = _order_before_vin(client, db_session, betrieb)
    vin = unique_vin()

    received = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 51_000, "vin": vin},
                               headers=headers(betrieb, if_match=order["version"])), 201)

    record = _record(db_session, vin)
    assert received["vehicleId"] == str(record.id)
    assert received["stay"]["arrivalMileage"] == 51_000
    [arrived] = _messages(db_session, "aftersales.service_stay.arrived", received["stay"]["id"])
    assert arrived.payload["vehicleId"] == str(record.id)


# --- the road on: work starts once the VIN is there --------------------------------------------------


def test_the_clock_starts_once_the_vin_is_entered(client, db_session, betrieb):
    order = _accepted_and_here(client, db_session, betrieb)
    tech = _technician(client, betrieb)
    position_id = order["jobs"][0]["positions"][0]["id"]
    start = lambda: client.post(f"/v1/technician/positions/{position_id}/clock", json={},
                                headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech))
    assert _reason(start()) == "service_order_vin_missing"

    _ok(_enter_vin(client, betrieb, order, unique_vin()))

    assert start().status_code == 201


# --- the planner's bookings follow (ADR-242 T3) ------------------------------------------------------


def test_the_orders_bookings_move_from_the_configuration_to_the_record(client, db_session, betrieb):
    from app.planning.models.booking import Booking
    from tests.aftersales.planner_support import make_planner

    planner = make_planner(client, db_session, betrieb)
    order = _order_before_vin(client, db_session, betrieb)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/jobs", json={"name": "Service"},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    job_id = order["jobs"][0]["id"]
    day = dt.datetime.now(dt.UTC).date() + dt.timedelta(days=3)
    order = _ok(client.post(
        f"/v1/service-orders/{order['id']}/jobs/{job_id}/bookings",
        json={"workplaceId": str(planner.lift_1), "personIds": [str(planner.lea)],
              "startsAt": dt.datetime.combine(day, dt.time(8), tzinfo=dt.UTC).isoformat(),
              "endsAt": dt.datetime.combine(day, dt.time(9), tzinfo=dt.UTC).isoformat(), "confirmedWarnings": []},
        headers=headers(betrieb, if_match=order["version"])), 201)
    vin = unique_vin()

    entered = _ok(_enter_vin(client, betrieb, order, vin))
    [fact] = _messages(db_session, "aftersales.service_order.vehicle_identified", order["id"])
    consume_once(db_session, message=fact, consumer_name="planning.order_bookings_on_vehicle_identified",
                 handler=handle_order_vehicle_identified_message)

    db_session.expire_all()
    booking = db_session.scalars(select(Booking).where(Booking.job_id == uuid.UUID(job_id))).one()
    assert booking.vehicle_id == _record(db_session, vin).id
    assert booking.vehicle_label == entered["vehicleLabel"]


# --- reconciliation: a half-done entry is reported ---------------------------------------------------


def _half_done(db_session) -> set[str]:
    return {
        check.label
        for check in reconciliation.CHECKS
        if isinstance(check, StateCheck)
        and "whose configuration has its record" in check.label
        and find_rows_in_state(db_session, check)
    }


def test_vehicles_half_without_the_workshops_is_reported_and_entering_again_finishes_it(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb, configuration_id))
    vin = unique_vin()
    # Vehicle's half ran, the workshop's did not (the request failed between them).
    assign_vin_to_record_configuration(db_session, tenant_id=betrieb.id, configuration_id=configuration_id, vin=vin,
                                       actor_id=None)
    an_hour_ago = dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)
    db_session.execute(update(ServiceOrder).values(updated_at=an_hour_ago))
    db_session.execute(update(ServiceStay).values(updated_at=an_hour_ago))
    db_session.commit()
    assert _half_done(db_session) == {
        "service_order names a car before its VIN whose configuration has its record",
        "service_stay names a car before its VIN whose configuration has its record",
    }

    current = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    _ok(_enter_vin(client, betrieb, current, vin))

    assert _half_done(db_session) == set()
