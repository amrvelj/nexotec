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
    return client.post(
        f"/v1/service-orders/{order['id']}/vin", json={"vin": vin}, headers=headers(betrieb, if_match=order["version"])
    )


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
    # KAN-942: named by its plate, now the register's; the VIN beside it.
    assert (entered["vehicleLabel"], entered["vehicleVin"]) == ("ZH 862001 · Volkswagen Golf", vin)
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
    assert row["after"]["vinEnteredOn"] == first["orderNumber"]  # data, phrased by the screen


@pytest.mark.parametrize(
    ("vin", "status", "reason"),
    [
        # Letters and digits only; a chassis number only for a car first registered before 1981 (KAN-353).
        ("WVWZZZ1KZAW-0000", 422, "vin_invalid"),
        ("WVWZZZ1KZAW00000I", 422, "chassis_number_requires_pre_1981_registration"),
        ("ABC", 422, "chassis_number_requires_pre_1981_registration"),
        ("WVWZZZ1KZAW0000012", 422, "vin_invalid"),
    ],
)
def test_a_vin_that_is_no_vin_is_refused_and_nothing_moves(client, db_session, betrieb, vin, status, reason):
    order = _order_before_vin(client, db_session, betrieb)

    response = _enter_vin(client, betrieb, order, vin)

    assert response.status_code == status
    assert _reason(response) == reason
    assert _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))["vinMissing"] is True


def test_the_vin_is_entered_once_a_stale_version_or_a_cancelled_order_is_refused(client, db_session, betrieb):
    # Both before the VIN: with it the plate is that car's, and a later order's new car is asked about it.
    order, cancelled = (_order_before_vin(client, db_session, betrieb) for _ in range(2))
    stale = _enter_vin(client, betrieb, {**order, "version": order["version"] + 5}, unique_vin())
    assert stale.status_code == 409

    entered = _ok(_enter_vin(client, betrieb, order, unique_vin()))
    again = _enter_vin(client, betrieb, entered, unique_vin())
    assert again.status_code == 409
    assert _reason(again) == "service_order_vin_present"

    cancelled = _ok(
        client.post(
            f"/v1/service-orders/{cancelled['id']}/cancel",
            json={"reason": "Kunde zieht zurück"},
            headers=headers(betrieb, if_match=cancelled["version"]),
        )
    )
    frozen = _enter_vin(client, betrieb, cancelled, unique_vin())
    assert frozen.status_code == 409
    assert _reason(frozen) == "service_order_frozen"


def test_another_betriebs_order_is_not_found(client, db_session, betrieb):
    other = make_betrieb(client, db_session)
    order = _order_before_vin(client, db_session, other)

    response = client.post(
        f"/v1/service-orders/{order['id']}/vin",
        json={"vin": unique_vin()},
        headers=headers(betrieb, if_match=order["version"]),
    )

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
    consume_once(
        db_session,
        message=fact,
        consumer_name="vehicle.odometer_on_vin_entered",
        handler=handle_stay_vehicle_identified_message,
    )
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
    assert {o["orderNumber"] for o in entered["stay"]["orders"]} == {
        by_record["orderNumber"],
        before_vin["orderNumber"],
    }
    db_session.expire_all()
    running = db_session.scalars(
        select(ServiceStay).where(ServiceStay.tenant_id == betrieb.id, ServiceStay.departed_at.is_(None))
    ).all()
    assert [s.id for s in running] == [uuid.UUID(by_record["stay"]["id"])]
    assert db_session.get(ServiceStay, uuid.UUID(before_vin["stay"]["id"])) is None
    # The second arrival's mileage still reaches the record, with its own day.
    [fact] = _messages(db_session, "aftersales.service_stay.vehicle_identified", before_vin["stay"]["id"])
    assert fact.payload["vehicleId"] == str(record_id)
    links = db_session.scalars(
        select(ServiceOrderStay.stay_id).where(ServiceOrderStay.service_order_id == uuid.UUID(before_vin["id"]))
    ).all()
    assert links == [uuid.UUID(by_record["stay"]["id"])]


def test_fahrzeug_ist_da_with_the_vin_enters_it_first_and_receives_the_car_on_its_record(client, db_session, betrieb):
    order = _order_before_vin(client, db_session, betrieb)
    vin = unique_vin()

    received = _ok(
        client.post(
            f"/v1/service-orders/{order['id']}/arrival",
            json={"mileage": 51_000, "vin": vin},
            headers=headers(betrieb, if_match=order["version"]),
        ),
        201,
    )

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
    start = lambda: client.post(
        f"/v1/technician/positions/{position_id}/clock",
        json={},
        headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech),
    )
    assert _reason(start()) == "service_order_vin_missing"

    _ok(_enter_vin(client, betrieb, order, unique_vin()))

    assert start().status_code == 201


# --- the planner's bookings follow (ADR-242 T3) ------------------------------------------------------


def test_the_orders_bookings_move_from_the_configuration_to_the_record(client, db_session, betrieb):
    from app.planning.models.booking import Booking
    from tests.aftersales.planner_support import make_planner

    planner = make_planner(client, db_session, betrieb)
    order = _order_before_vin(client, db_session, betrieb)
    order = _ok(
        client.post(
            f"/v1/service-orders/{order['id']}/jobs",
            json={"name": "Service"},
            headers=headers(betrieb, if_match=order["version"]),
        ),
        201,
    )
    job_id = order["jobs"][0]["id"]
    day = dt.datetime.now(dt.UTC).date() + dt.timedelta(days=3)
    order = _ok(
        client.post(
            f"/v1/service-orders/{order['id']}/jobs/{job_id}/bookings",
            json={
                "workplaceId": str(planner.lift_1),
                "personIds": [str(planner.lea)],
                "startsAt": dt.datetime.combine(day, dt.time(8), tzinfo=dt.UTC).isoformat(),
                "endsAt": dt.datetime.combine(day, dt.time(9), tzinfo=dt.UTC).isoformat(),
                "confirmedWarnings": [],
            },
            headers=headers(betrieb, if_match=order["version"]),
        ),
        201,
    )
    vin = unique_vin()

    entered = _ok(_enter_vin(client, betrieb, order, vin))
    [fact] = _messages(db_session, "aftersales.service_order.vehicle_identified", order["id"])
    # KAN-939: the fact names the car the order left — the id its bookings carried.
    booked_on = db_session.scalars(select(Booking.vehicle_id).where(Booking.job_id == uuid.UUID(job_id))).one()
    assert fact.payload["fromCarId"] == str(booked_on)
    consume_once(
        db_session,
        message=fact,
        consumer_name="planning.order_bookings_on_vehicle_identified",
        handler=handle_order_vehicle_identified_message,
    )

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
    assign_vin_to_record_configuration(
        db_session, tenant_id=betrieb.id, group_id=betrieb.group_id, configuration_id=configuration_id,
        vin=vin, actor_id=None,
    )
    two_hours_ago = dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)
    db_session.execute(update(ServiceOrder).values(updated_at=two_hours_ago))  # an order of the day before…
    db_session.execute(update(ServiceStay).values(updated_at=two_hours_ago))
    db_session.commit()
    assert _half_done(db_session) == set()  # …whose VIN went in just now: the workshop's half may be running
    # The grace runs from the configuration's link, not from the rows' last change.
    db_session.execute(
        update(VehicleConfiguration).where(VehicleConfiguration.id == configuration_id).values(updated_at=two_hours_ago)
    )
    db_session.commit()
    assert _half_done(db_session) == {
        "service_order names a car before its VIN whose configuration has its record",
        "service_stay names a car before its VIN whose configuration has its record",
    }

    current = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    _ok(_enter_vin(client, betrieb, current, vin))

    assert _half_done(db_session) == set()


# --- the desk sees and confirms the other orders of the car (Anto, 2026-12-03; ADR-242 T16) -----------


def _enter_vin_with(client, betrieb, order: dict, vin: str, also: list[str]):
    return client.post(
        f"/v1/service-orders/{order['id']}/vin",
        json={"vin": vin, "alsoOrderIds": also},
        headers=headers(betrieb, if_match=order["version"]),
    )


def _read(client, betrieb, order: dict) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))


def _configurations(db_session) -> set[uuid.UUID]:
    db_session.expire_all()
    return set(db_session.scalars(select(VehicleConfiguration.id)))


def test_an_order_the_desk_unticked_is_another_car_keeps_the_configuration_and_leaves_the_stay(
    client, db_session, betrieb
):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    first = _order_before_vin(client, db_session, betrieb, configuration_id)
    other_car = _order_before_vin(client, db_session, betrieb, configuration_id)  # joined by the plate, wrongly
    first = _arrive(client, betrieb, first)
    assert _read(client, betrieb, other_car)["stay"]["id"] == first["stay"]["id"]  # held by the stay (decision 61)
    vin = unique_vin()

    entered = _ok(_enter_vin_with(client, betrieb, first, vin, also=[]))

    record = _record(db_session, vin)
    copy_id = uuid.UUID(entered["vehicleConfigurationId"])
    assert entered["vehicleId"] == str(record.id)
    assert copy_id != configuration_id  # the car the VIN names takes a copy of the configuration
    copy = db_session.get(VehicleConfiguration, copy_id)
    assert (copy.vin, copy.vehicle_id, copy.licence_plate) == (vin, record.id, PLATE)
    kept = db_session.get(VehicleConfiguration, configuration_id)
    assert (kept.vin, kept.vehicle_id) == (None, None)  # the other car's, still without its VIN
    stay = db_session.get(ServiceStay, uuid.UUID(first["stay"]["id"]))
    assert (stay.vehicle_id, stay.vehicle_configuration_id) == (record.id, copy_id)

    apart = _read(client, betrieb, other_car)
    assert apart["vinMissing"] is True
    assert apart["vehicleConfigurationId"] == str(configuration_id)
    assert apart["stay"] is None  # it was never this car's order: it left the stay
    history = _ok(client.get(f"/v1/service-orders/{other_car['id']}/history", headers=headers(betrieb)))
    [left] = [row for row in history["items"] if row["action"] == "service_order_left_stay"]
    assert left["after"] == {"toldApartFrom": first["orderNumber"]}
    assert _messages(db_session, "aftersales.service_order.vehicle_identified", other_car["id"]) == []
    # Vehicle stamps the copy taken by the order (KAN-270).
    attached = _messages(db_session, "aftersales.service_order.configuration_attached", first["id"])
    assert str(copy_id) in {m.payload["configurationId"] for m in attached}
    # Nothing half-done is reported: the order told apart names a configuration without a record.
    assert _half_done_now(db_session) == set()

    # Its own VIN arrives later, on the configuration it kept.
    other_vin = unique_vin()
    # Two cars came with one plate: the desk answers, here with the Wechselschild (KAN-942).
    asked = _enter_vin(client, betrieb, _read(client, betrieb, other_car), other_vin)
    assert (asked.status_code, _reason(asked)) == (409, "plate_current_on_other_vehicle")
    [holder] = asked.json()["error"]["details"]["holders"]
    assert holder["vehicleId"] == str(record.id)
    own = _ok(
        client.post(
            f"/v1/service-orders/{other_car['id']}/vin",
            json={
                "vin": other_vin,
                "plateWechselschildWith": {"plateId": holder["plateId"], "version": holder["version"]},
            },
            headers=headers(betrieb, if_match=apart["version"]),
        )
    )
    assert own["vehicleId"] == str(_record(db_session, other_vin).id)
    assert own["vehicleConfigurationId"] == str(configuration_id)


def test_a_ticked_order_follows_and_an_unticked_one_stays(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    first = _order_before_vin(client, db_session, betrieb, configuration_id)
    same_car = _order_before_vin(client, db_session, betrieb, configuration_id)
    other_car = _order_before_vin(client, db_session, betrieb, configuration_id)
    vin = unique_vin()

    entered = _ok(_enter_vin_with(client, betrieb, first, vin, also=[same_car["id"]]))

    followed = _read(client, betrieb, same_car)
    assert (followed["vehicleId"], followed["vehicleConfigurationId"]) == (
        entered["vehicleId"],
        entered["vehicleConfigurationId"],
    )
    assert _read(client, betrieb, other_car)["vinMissing"] is True


def test_a_stay_holding_only_orders_told_apart_is_the_other_cars_and_keeps_the_configuration(
    client, db_session, betrieb
):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    other_car = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb, configuration_id))
    # That car left before this order was written (a departure as KAN-817 records it).
    db_session.execute(
        update(ServiceStay).values(
            departed_at=dt.datetime.now(dt.UTC), departure_kind="cancelled_order", departed_by=betrieb.user_id
        )
    )
    db_session.commit()
    order = _order_before_vin(client, db_session, betrieb, configuration_id)

    _ok(_enter_vin_with(client, betrieb, order, unique_vin(), also=[]))

    db_session.expire_all()
    stay = db_session.get(ServiceStay, uuid.UUID(other_car["stay"]["id"]))
    assert (stay.vehicle_id, stay.vehicle_configuration_id) == (None, configuration_id)
    assert _messages(db_session, "aftersales.service_stay.vehicle_identified", stay.id) == []


def test_an_order_the_desk_saw_that_is_no_longer_another_order_of_the_car_is_refused(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _order_before_vin(client, db_session, betrieb, configuration_id)
    elsewhere = _order_before_vin(client, db_session, betrieb)  # another car's order
    known = _configurations(db_session)

    response = _enter_vin_with(client, betrieb, order, unique_vin(), also=[elsewhere["id"]])

    assert response.status_code == 409
    assert _reason(response) == "service_order_vin_orders_changed"
    assert _read(client, betrieb, order)["vinMissing"] is True
    assert _configurations(db_session) == known


def test_a_failed_workshop_half_discards_the_copy_it_made(client, db_session, betrieb, monkeypatch):
    from app.aftersales.services import vin_arrival

    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _order_before_vin(client, db_session, betrieb, configuration_id)
    _order_before_vin(client, db_session, betrieb, configuration_id)
    known = _configurations(db_session)

    def broken(*args, **kwargs):
        raise RuntimeError("the workshop's half failed")

    monkeypatch.setattr(vin_arrival, "_follow", broken)
    with pytest.raises(RuntimeError):
        vin_arrival.enter_vin(
            db_session,
            tenant_id=betrieb.id,
            group_id=betrieb.group_id,
            order_id=uuid.UUID(order["id"]),
            expected_version=order["version"],
            vin=unique_vin(),
            actor_id=betrieb.user_id,
            also_order_ids=[],
        )

    assert _configurations(db_session) == known
    assert _read(client, betrieb, order)["vinMissing"] is True


def test_an_unfinished_entry_cannot_tell_an_order_apart(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _order_before_vin(client, db_session, betrieb, configuration_id)
    _order_before_vin(client, db_session, betrieb, configuration_id)
    assign_vin_to_record_configuration(
        db_session, tenant_id=betrieb.id, group_id=betrieb.group_id, configuration_id=configuration_id,
        vin=unique_vin(), actor_id=None,
    )

    response = _enter_vin_with(client, betrieb, order, unique_vin(), also=[])

    assert response.status_code == 409
    assert _reason(response) == "service_order_vin_entry_unfinished"


def _half_done_now(db_session) -> set[str]:
    """`_half_done` without the outbox grace: every row still before its VIN whose configuration has its record."""
    from app.vehicle.public import configuration_has_record

    db_session.expire_all()
    return {
        str(row)
        for row in db_session.scalars(
            select(ServiceOrder.id).where(
                ServiceOrder.vehicle_id.is_(None),
                configuration_has_record(ServiceOrder.vehicle_configuration_id, correlate=ServiceOrder),
            )
        )
    }


# --- the record's own orders and stay (review of PR-3a: decision 61 after the VIN) -----------------------


def test_an_order_not_received_joins_the_stay_its_record_has_here(client, db_session, betrieb):
    from tests.aftersales.service_order_support import make_vehicle

    record_id = make_vehicle(db_session)
    record = db_session.get(VehicleMdm, record_id)
    by_record = _arrive(
        client, betrieb, _ok(create_order(client, betrieb, make_contact(db_session, betrieb).id, record_id), 201)
    )
    before_vin = _order_before_vin(client, db_session, betrieb)  # not received: the car came under the other order

    entered = _ok(_enter_vin(client, betrieb, before_vin, record.vin))

    assert entered["stay"]["id"] == by_record["stay"]["id"]
    history = _ok(client.get(f"/v1/service-orders/{before_vin['id']}/history", headers=headers(betrieb)))
    [row] = [r for r in history["items"] if r["action"] == "service_order_vin_entered"]
    assert row["after"]["stayId"] == by_record["stay"]["id"]


def test_the_records_open_orders_join_the_stay_that_takes_the_record(client, db_session, betrieb):
    from tests.aftersales.service_order_support import make_vehicle

    record_id = make_vehicle(db_session)
    record = db_session.get(VehicleMdm, record_id)
    by_record = _ok(create_order(client, betrieb, make_contact(db_session, betrieb).id, record_id), 201)
    before_vin = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb))

    _ok(_enter_vin(client, betrieb, before_vin, record.vin))

    joined = _read(client, betrieb, by_record)
    assert joined["stay"]["id"] == before_vin["stay"]["id"]
    assert joined["version"] == by_record["version"] + 1
    history = _ok(client.get(f"/v1/service-orders/{by_record['id']}/history", headers=headers(betrieb)))
    assert "service_order_joined_stay" in {r["action"] for r in history["items"]}


def test_a_record_merged_meanwhile_is_followed_to_the_one_alive(client, db_session, betrieb):
    from tests.aftersales.service_order_support import make_vehicle

    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _order_before_vin(client, db_session, betrieb, configuration_id)
    vin = unique_vin()
    # Vehicle's half ran; then the record was merged into another before the workshop's half ran again.
    assign_vin_to_record_configuration(
        db_session, tenant_id=betrieb.id, group_id=betrieb.group_id, configuration_id=configuration_id,
        vin=vin, actor_id=None,
    )
    survivor = make_vehicle(db_session)
    db_session.execute(update(VehicleMdm).where(VehicleMdm.vin == vin).values(merged_into_vehicle_id=survivor))
    db_session.commit()

    entered = _ok(_enter_vin(client, betrieb, _read(client, betrieb, order), vin))

    assert entered["vehicleId"] == str(survivor)


# --- a car first registered before 1981: its chassis number (Anto, 2026-12-03; KAN-353, KAN-535) ----------


def test_a_pre_1981_cars_chassis_number_is_its_vin_here(client, db_session, betrieb):
    from app.vehicle.models.vehicle_mdm import VehicleIdentifierKind

    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    db_session.execute(
        update(VehicleConfiguration)
        .where(VehicleConfiguration.id == configuration_id)
        .values(first_registration_date=dt.date(1972, 5, 1), brand_display_name="Volkswagen")
    )
    db_session.commit()
    order = _order_before_vin(client, db_session, betrieb, configuration_id)

    entered = _ok(_enter_vin(client, betrieb, order, "11 2345 678"))

    record = _record(db_session, "112345678")
    assert record.identifier_kind == VehicleIdentifierKind.CHASSIS_NUMBER
    assert entered["vehicleId"] == str(record.id)
    configuration = db_session.get(VehicleConfiguration, configuration_id)
    assert (configuration.vin, configuration.vehicle_id) == ("112345678", record.id)
    # Entered again (a retry), the same record answers.
    assert (
        assign_vin_to_record_configuration(
            db_session, tenant_id=betrieb.id, group_id=betrieb.group_id, configuration_id=configuration_id,
            vin="112345678", actor_id=None,
        ).vehicle_id
        == record.id
    )


def test_a_chassis_number_without_the_make_is_refused(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    db_session.execute(
        update(VehicleConfiguration)
        .where(VehicleConfiguration.id == configuration_id)
        .values(first_registration_date=dt.date(1972, 5, 1), brand_display_name=None)
    )
    db_session.commit()
    order = _order_before_vin(client, db_session, betrieb, configuration_id)

    response = _enter_vin(client, betrieb, order, "112345678")

    assert response.status_code == 422
    assert _reason(response) == "chassis_number_requires_make"


# --- «Fahrzeug ist da» with the VIN: one request, two commits (review of PR-3a) ----------------------------


def _arrive_with_vin(client, betrieb, order: dict, vin: str, mileage: int = 51_000):
    return client.post(
        f"/v1/service-orders/{order['id']}/arrival",
        json={"mileage": mileage, "vin": vin},
        headers=headers(betrieb, if_match=order["version"]),
    )


def test_a_mileage_typed_wrong_is_refused_before_the_vin_is_entered(client, db_session, betrieb):
    order = _order_before_vin(client, db_session, betrieb)

    response = _arrive_with_vin(client, betrieb, order, unique_vin(), mileage=-1)

    assert _reason(response) == "service_stay_mileage_invalid"
    assert _read(client, betrieb, order)["vinMissing"] is True


def test_a_car_here_already_is_refused_before_the_vin_is_entered(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb, configuration_id))
    held = _read(client, betrieb, _order_before_vin(client, db_session, betrieb, configuration_id))

    response = _arrive_with_vin(client, betrieb, held, unique_vin())

    assert _reason(response) == "service_stay_car_already_here"
    assert _read(client, betrieb, held)["vinMissing"] is True


def test_the_arrival_with_the_vin_its_record_has_is_received_retry(client, db_session, betrieb):
    order = _order_before_vin(client, db_session, betrieb)
    vin = unique_vin()
    entered = _ok(_enter_vin(client, betrieb, order, vin))  # the first try's VIN went in, its arrival did not

    other = _arrive_with_vin(client, betrieb, entered, unique_vin())
    assert _reason(other) == "service_order_vin_present"
    received = _ok(_arrive_with_vin(client, betrieb, entered, vin.lower()), 201)

    assert received["stay"]["arrivalMileage"] == 51_000


def test_the_arrival_with_the_vin_of_a_car_in_the_house_is_refused_before_anything_is_written(
    client, db_session, betrieb
):
    """Anto, 2026-12-03 (PR-3b): the car the VIN names is here already, received through another order —
    the arrival would record nothing and lose what the desk typed, so it is refused before the VIN is
    written (ADR-242 T20); «VIN eintragen» enters it and the order joins that stay."""
    from tests.aftersales.service_order_support import make_vehicle

    record_id = make_vehicle(db_session)
    record = db_session.get(VehicleMdm, record_id)
    by_record = _arrive(
        client, betrieb, _ok(create_order(client, betrieb, make_contact(db_session, betrieb).id, record_id), 201)
    )
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    before_vin = _order_before_vin(client, db_session, betrieb, configuration_id)

    response = _arrive_with_vin(client, betrieb, before_vin, record.vin)

    assert response.status_code == 409
    assert _reason(response) == "service_order_vin_car_here"
    unchanged = _read(client, betrieb, before_vin)
    assert (unchanged["vinMissing"], unchanged["version"], unchanged["stay"]) == (True, before_vin["version"], None)
    db_session.expire_all()
    assert db_session.get(VehicleConfiguration, configuration_id).vin is None  # Vehicle's half never ran
    # «VIN eintragen» is the way: the order joins the stay its car has here.
    entered = _ok(_enter_vin(client, betrieb, unchanged, record.vin))
    assert entered["stay"]["id"] == by_record["stay"]["id"]
    assert entered["stay"]["arrivalMileage"] == 42_000
    assert len(db_session.scalars(select(ServiceStay).where(ServiceStay.tenant_id == betrieb.id)).all()) == 1


def test_the_arrival_with_the_vin_of_a_record_not_here_is_received_on_that_record(client, db_session, betrieb):
    # The pre-check refuses only a record that is here: a registered car not in the house is received on it.
    from tests.aftersales.service_order_support import make_vehicle

    record = db_session.get(VehicleMdm, make_vehicle(db_session))
    order = _order_before_vin(client, db_session, betrieb)

    received = _ok(_arrive_with_vin(client, betrieb, order, record.vin), 201)

    assert received["vehicleId"] == str(record.id)
    assert received["stay"]["arrivalMileage"] == 51_000


def test_the_arrival_with_a_vin_refuses_a_stale_version_or_a_frozen_order_first(client, db_session, betrieb):
    # As «VIN eintragen» refuses (review hygiene): the version and the frozen order before the car's VIN.
    from tests.aftersales.service_order_support import make_vehicle

    record_id = make_vehicle(db_session)
    record = db_session.get(VehicleMdm, record_id)
    _arrive(client, betrieb, _ok(create_order(client, betrieb, make_contact(db_session, betrieb).id, record_id), 201))
    order = _order_before_vin(client, db_session, betrieb)

    stale = _arrive_with_vin(client, betrieb, {**order, "version": order["version"] + 5}, record.vin)
    assert stale.status_code == 409
    assert "reason" not in stale.json()["error"].get("details", {})  # the If-Match conflict, not «car here»

    cancelled = _ok(
        client.post(
            f"/v1/service-orders/{order['id']}/cancel",
            json={"reason": "Kunde zieht zurück"},
            headers=headers(betrieb, if_match=order["version"]),
        )
    )
    assert _reason(_arrive_with_vin(client, betrieb, cancelled, record.vin)) == "service_order_frozen"


def test_the_arrival_with_a_chassis_number_after_1981_is_refused_before_anything_is_written(
    client, db_session, betrieb
):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _order_before_vin(client, db_session, betrieb, configuration_id)

    response = _arrive_with_vin(client, betrieb, order, "112345678")

    assert _reason(response) == "chassis_number_requires_pre_1981_registration"
    assert _read(client, betrieb, order)["stay"] is None
    db_session.expire_all()
    assert db_session.get(VehicleConfiguration, configuration_id).vin is None


# --- PR-3b: the list «VIN eintragen» shows, ticked (Anto, 2026-12-03: the desk sees and confirms) ---------


def _other_orders(client, betrieb, order: dict):
    return client.get(f"/v1/service-orders/{order['id']}/vin/other-orders", headers=headers(betrieb))


def test_the_other_orders_of_the_car_are_listed_by_number_with_their_stay(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    here = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb, configuration_id))
    joined = _order_before_vin(client, db_session, betrieb, configuration_id)  # a second order joins the stay
    apart = _order_before_vin(client, db_session, betrieb)  # another car: never listed

    listed = _ok(_other_orders(client, betrieb, here))

    assert [row["orderNumber"] for row in listed] == [joined["orderNumber"]]
    [row] = listed
    assert row["id"] == joined["id"]
    assert row["contactLabel"] == joined["contact"]["label"]
    assert (row["state"], row["orderDate"]) == (joined["state"], joined["orderDate"])
    assert _read(client, betrieb, joined)["stay"]["id"] == here["stay"]["id"]
    assert row["sameStay"] is True
    assert apart["id"] not in {r["id"] for r in listed}
    # What the list shows is what «VIN eintragen» takes as `alsoOrderIds`.
    entered = _ok(_enter_vin_with(client, betrieb, here, unique_vin(), [row["id"] for row in listed]))
    assert _read(client, betrieb, joined)["vehicleId"] == entered["vehicleId"]
    assert _ok(_other_orders(client, betrieb, entered)) == []  # the car has its record: nothing to confirm


def test_another_betriebs_order_has_no_list(client, db_session, betrieb):
    order = _order_before_vin(client, db_session, betrieb)
    other = make_betrieb(client, db_session)

    assert _other_orders(client, other, order).status_code == 404


def _enter_vin_seen(client, betrieb, order: dict, vin: str, also: list[str], shown: list[str]):
    return client.post(
        f"/v1/service-orders/{order['id']}/vin",
        json={"vin": vin, "alsoOrderIds": also, "shownOrderIds": shown},
        headers=headers(betrieb, if_match=order["version"]),
    )


def test_an_order_written_after_the_list_was_shown_is_never_told_apart_unseen(client, db_session, betrieb):
    """ADR-242 T22 (PR-3b review): the screen sends the list it showed; an order of the car written since
    is refused as a changed list — it is neither told apart nor taken along without the desk seeing it."""
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _order_before_vin(client, db_session, betrieb, configuration_id)
    shown = _ok(_other_orders(client, betrieb, order))
    assert shown == []
    meanwhile = _order_before_vin(client, db_session, betrieb, configuration_id)
    configurations = _configurations(db_session)
    vin = unique_vin()

    refused = _enter_vin_seen(client, betrieb, order, vin, [], [])

    assert refused.status_code == 409
    assert _reason(refused) == "service_order_vin_orders_changed"
    assert _read(client, betrieb, meanwhile)["vinMissing"] is True
    assert _read(client, betrieb, order)["vinMissing"] is True
    assert _configurations(db_session) == configurations  # no copy made
    assert db_session.get(VehicleConfiguration, configuration_id).vin is None
    # The list read again shows it; confirmed, it follows.
    listed = [row["id"] for row in _ok(_other_orders(client, betrieb, order))]
    assert listed == [meanwhile["id"]]
    entered = _ok(_enter_vin_seen(client, betrieb, order, vin, listed, listed))
    assert _read(client, betrieb, meanwhile)["vehicleId"] == entered["vehicleId"]


def test_the_arrival_judges_the_list_shown_too(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _order_before_vin(client, db_session, betrieb, configuration_id)
    meanwhile = _order_before_vin(client, db_session, betrieb, configuration_id)

    refused = client.post(
        f"/v1/service-orders/{order['id']}/arrival",
        json={"mileage": 51_000, "vin": unique_vin(), "alsoOrderIds": [], "shownOrderIds": []},
        headers=headers(betrieb, if_match=order["version"]),
    )

    assert _reason(refused) == "service_order_vin_orders_changed"
    assert _read(client, betrieb, order)["stay"] is None
    assert _read(client, betrieb, meanwhile)["vinMissing"] is True
    db_session.expire_all()
    assert db_session.get(VehicleConfiguration, configuration_id).vin is None


# --- criterion 4: a departure's mileage reaches the record too (review hygiene) ---------------------------


def test_a_car_that_already_left_brings_its_departure_mileage_with_its_day(client, db_session, betrieb):
    order = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb))
    left_on = dt.datetime.now(dt.UTC) - dt.timedelta(days=2)
    db_session.execute(
        update(ServiceStay).values(
            departed_at=left_on, departure_kind="cancelled_order", departed_by=betrieb.user_id, departure_mileage=42_120
        )
    )
    db_session.commit()
    vin = unique_vin()

    _ok(_enter_vin(client, betrieb, _read(client, betrieb, order), vin))

    record = _record(db_session, vin)
    [fact] = _messages(db_session, "aftersales.service_stay.vehicle_identified", order["stay"]["id"])
    consume_once(
        db_session,
        message=fact,
        consumer_name="vehicle.odometer_on_vin_entered",
        handler=handle_stay_vehicle_identified_message,
    )
    readings = db_session.scalars(select(VehicleOdometerReading).where(VehicleOdometerReading.vehicle_id == record.id))
    assert sorted((r.value, r.reading_date.isoformat()) for r in readings) == [
        (42_000, fact.payload["arrivedOn"]),
        (42_120, fact.payload["departedOn"]),
    ]


# --- the re-checks under the locks (review of PR-3a, second round) -------------------------------------


def _enter_directly(db_session, betrieb, order: dict, vin: str, also: list[str]):
    from app.aftersales.services import vin_arrival

    return vin_arrival.enter_vin(
        db_session,
        tenant_id=betrieb.id,
        group_id=betrieb.group_id,
        order_id=uuid.UUID(order["id"]),
        expected_version=order["version"],
        vin=vin,
        actor_id=betrieb.user_id,
        also_order_ids=[uuid.UUID(i) for i in also],
    )


def test_an_order_written_for_the_car_while_the_vin_was_entered_is_refused_under_the_locks(
    client, db_session, betrieb, monkeypatch
):
    from app.aftersales.services import vin_arrival
    from app.core.errors import ConflictError

    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _order_before_vin(client, db_session, betrieb, configuration_id)
    same_car = _order_before_vin(client, db_session, betrieb, configuration_id)
    real = vin_arrival.assign_vin_to_record_configuration

    def meanwhile(db, **kwargs):
        _order_before_vin(client, db_session, betrieb, configuration_id)  # a second desk, the same plate
        return real(db, **kwargs)

    monkeypatch.setattr(vin_arrival, "assign_vin_to_record_configuration", meanwhile)
    # The desk ticked every order it saw, so no copy was made; the new one would be told apart under the locks.
    with pytest.raises(ConflictError) as refused:
        _enter_directly(db_session, betrieb, order, unique_vin(), also=[same_car["id"]])

    assert refused.value.details["reason"] == "service_order_vin_orders_changed"
    assert _read(client, betrieb, order)["vinMissing"] is True


def test_a_vin_another_desk_entered_meanwhile_refuses_telling_an_order_apart_and_discards_the_copy(
    client, db_session, betrieb, monkeypatch
):
    from app.aftersales.services import vin_arrival
    from app.core.errors import ConflictError

    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _order_before_vin(client, db_session, betrieb, configuration_id)
    _order_before_vin(client, db_session, betrieb, configuration_id)
    known = _configurations(db_session)
    real = vin_arrival.assign_vin_to_record_configuration
    other_desks_vin = unique_vin()

    def meanwhile(db, **kwargs):
        # The other desk's Vehicle half, all orders following: the VIN lands on the configuration itself.
        real(
            db, tenant_id=betrieb.id, group_id=betrieb.group_id, configuration_id=configuration_id,
            vin=other_desks_vin, actor_id=None,
        )
        return real(db, **kwargs)

    monkeypatch.setattr(vin_arrival, "assign_vin_to_record_configuration", meanwhile)
    with pytest.raises(ConflictError) as refused:
        _enter_directly(db_session, betrieb, order, other_desks_vin, also=[])

    assert refused.value.details["reason"] == "service_order_vin_orders_changed"
    assert _configurations(db_session) == known  # the copy is gone again
    assert _read(client, betrieb, order)["vinMissing"] is True


def test_the_copy_is_never_discarded_once_the_commit_may_have_landed(client, db_session, betrieb, monkeypatch):
    from app.aftersales.services import vin_arrival

    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _order_before_vin(client, db_session, betrieb, configuration_id)
    _order_before_vin(client, db_session, betrieb, configuration_id)
    discarded = []
    monkeypatch.setattr(vin_arrival, "discard_configuration_copy", lambda *a, **k: discarded.append(k))
    real_refresh = db_session.refresh

    def lost_connection(instance, *args, **kwargs):
        if isinstance(instance, ServiceOrder):
            raise ConnectionResetError("the acknowledgement was lost")
        return real_refresh(instance, *args, **kwargs)

    monkeypatch.setattr(db_session, "refresh", lost_connection)
    with pytest.raises(ConnectionResetError):
        _enter_directly(db_session, betrieb, order, unique_vin(), also=[])
    monkeypatch.setattr(db_session, "refresh", real_refresh)

    assert discarded == []
    entered = _read(client, betrieb, order)
    assert entered["vinMissing"] is False
    assert uuid.UUID(entered["vehicleConfigurationId"]) in _configurations(db_session)
