"""KAN-862 PR-2b (ADR-242, ruling 185): a workshop order for a car before its VIN — the backend.

The order and its stay name the configuration in mode `record` the configurator's «find the car»
step made (plate required, VIN missing, no vehicle-mdm record); «VIN fehlt» on the order and in the
list; the car received without its VIN; the plate first everywhere (Anto, 2026-12-02); no clock
before the VIN; the workshop a configuration host like Stock (the taken fact, the purge's reader,
reconciliation). Criteria 1 (backend), 2 (backend), 4.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.aftersales import reconciliation
from app.aftersales.models.service_order import ServiceOrder
from app.aftersales.models.service_stay import ServiceStay
from app.aftersales.public import referenced_configuration_ids
from app.aftersales.services.order_references import refresh_order_labels
from app.core.auth import AccessRole
from app.core.consumer import consume_once
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import ReferenceCheck, StateCheck, find_orphans, find_rows_in_state
from app.vehicle.consumers import (
    handle_configuration_taken_message,
    handle_stay_arrived_message,
    handle_stay_departed_message,
)
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.vehicle_history import VehicleOdometerReading
from tests.aftersales.service_order_support import (
    add_job,
    add_position,
    create_order,
    headers,
    labour_by_time,
    make_betrieb,
    make_car_before_vin,
    make_contact,
    make_vehicle,
)
from tests.identity_support import create_user
from tests.vin_support import unique_vin

PLATE = "ZH 862 001"


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _reason(response) -> str:
    return response.json()["error"]["details"]["reason"]


def _order_before_vin(client, db_session, betrieb, configuration_id: uuid.UUID | None = None) -> dict:
    configuration_id = configuration_id or make_car_before_vin(db_session, betrieb, plate=PLATE)
    contact = make_contact(db_session, betrieb)
    return _ok(create_order(client, betrieb, contact.id, None, vehicleConfigurationId=str(configuration_id)), 201)


def _arrive(client, betrieb, order: dict) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _messages(db_session, event_type: str, aggregate_id) -> list[OutboxMessage]:
    return list(db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == event_type,
                                    OutboxMessage.aggregate_id == uuid.UUID(str(aggregate_id)))
    ))


# --- criterion 1 (backend): the order names the car before its VIN ---------------------------------


def test_an_order_names_a_car_before_its_vin_plate_first_and_marks_the_vin_missing(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _order_before_vin(client, db_session, betrieb, configuration_id)

    assert order["vehicleId"] is None
    assert order["vehicleConfigurationId"] == str(configuration_id)
    assert order["vinMissing"] is True
    # Anto, 2026-12-02: Aftersales works with the plate — the car's name leads with it.
    assert order["vehicleLabel"].startswith(f"{PLATE} · ")
    assert order["vehicleMileage"] is None
    # The order's facts: created with no record, and the host's own «configuration attached».
    created = _messages(db_session, "aftersales.service_order.created", order["id"])
    attached = _messages(db_session, "aftersales.service_order.configuration_attached", order["id"])
    assert [m.payload["vehicleId"] for m in created] == [None]
    assert [m.payload["configurationId"] for m in attached] == [str(configuration_id)]


def test_an_order_for_a_car_with_its_record_is_unchanged(client, db_session, betrieb):
    contact = make_contact(db_session, betrieb)
    order = _ok(create_order(client, betrieb, contact.id, make_vehicle(db_session)), 201)

    assert order["vinMissing"] is False
    assert order["vehicleConfigurationId"] is None
    assert _messages(db_session, "aftersales.service_order.configuration_attached", order["id"]) == []


def test_the_car_is_named_once(client, db_session, betrieb):
    contact = make_contact(db_session, betrieb)
    configuration_id = make_car_before_vin(db_session, betrieb)

    response = create_order(client, betrieb, contact.id, make_vehicle(db_session),
                            vehicleConfigurationId=str(configuration_id))

    assert response.status_code == 422
    assert _reason(response) == "service_order_car_twice"


def test_a_car_is_still_required(client, db_session, betrieb):
    contact = make_contact(db_session, betrieb)

    response = create_order(client, betrieb, contact.id, None)

    assert response.status_code == 422
    assert _reason(response) == "service_order_vehicle_not_identified"


def test_a_typed_configuration_is_refused_where_the_betrieb_identifies_through_auto_i_dat(
    client, db_session, betrieb, monkeypatch
):
    from tests.identapi_support import connected

    connected(db_session, monkeypatch, tenant_id=betrieb.id)
    contact = make_contact(db_session, betrieb)
    configuration_id = make_car_before_vin(db_session, betrieb, source="manual")

    response = create_order(client, betrieb, contact.id, None, vehicleConfigurationId=str(configuration_id))

    assert response.status_code == 422
    assert _reason(response) == "service_order_configuration_not_identified"
    options = _ok(client.get("/v1/service-orders/car-before-vin", headers=headers(betrieb)))
    assert options == {"typedCarAllowed": False}


def test_a_betrieb_without_auto_i_dat_may_type_the_car_plate_required(client, db_session, betrieb):
    """Anto, 2026-12-03 (KAN-862): «find the car» identifies nothing without a vehicle-data
    connection, so such a Betrieb types the car — brand, model and type, and its plate."""
    options = _ok(client.get("/v1/service-orders/car-before-vin", headers=headers(betrieb)))
    assert options == {"typedCarAllowed": True}
    contact = make_contact(db_session, betrieb)

    order = _ok(create_order(client, betrieb, contact.id, None, vehicleConfigurationId=str(
        make_car_before_vin(db_session, betrieb, source="manual", plate="ZH 862 101")
    )), 201)
    without_plate = create_order(client, betrieb, contact.id, None, vehicleConfigurationId=str(
        make_car_before_vin(db_session, betrieb, source="manual", plate=None)
    ))

    assert order["vinMissing"] is True
    assert order["vehicleLabel"] == "ZH 862 101 · Subaru Justy G3X"
    assert without_plate.status_code == 422
    assert _reason(without_plate) == "service_order_plate_required"


def test_the_plate_is_required(client, db_session, betrieb):
    contact = make_contact(db_session, betrieb)
    configuration_id = make_car_before_vin(db_session, betrieb, plate=None)

    response = create_order(client, betrieb, contact.id, None, vehicleConfigurationId=str(configuration_id))

    assert response.status_code == 422
    assert _reason(response) == "service_order_plate_required"


def test_a_configuration_with_its_vin_is_chosen_among_the_vehicles(client, db_session, betrieb):
    contact = make_contact(db_session, betrieb)
    configuration_id = make_car_before_vin(db_session, betrieb)
    db_session.execute(update(VehicleConfiguration).where(VehicleConfiguration.id == configuration_id)
                       .values(vin=unique_vin()))
    db_session.commit()

    response = create_order(client, betrieb, contact.id, None, vehicleConfigurationId=str(configuration_id))

    assert response.status_code == 422
    assert _reason(response) == "service_order_configuration_has_vin"


def test_a_build_configuration_is_refused(client, db_session, betrieb):
    contact = make_contact(db_session, betrieb)
    configuration_id = make_car_before_vin(db_session, betrieb)
    db_session.execute(update(VehicleConfiguration).where(VehicleConfiguration.id == configuration_id)
                       .values(mode="build"))
    db_session.commit()

    response = create_order(client, betrieb, contact.id, None, vehicleConfigurationId=str(configuration_id))

    assert response.status_code == 422
    assert _reason(response) == "configuration_mode_not_allowed"


def test_another_betriebs_configuration_is_not_found(client, db_session, betrieb):
    other = make_betrieb(client, db_session)
    contact = make_contact(db_session, betrieb)
    configuration_id = make_car_before_vin(db_session, other)

    response = create_order(client, betrieb, contact.id, None, vehicleConfigurationId=str(configuration_id))

    assert response.status_code == 404


def test_a_configuration_a_stock_car_holds_is_refused(client, db_session, betrieb):
    from app.inventory.services.stock_item import attach_configuration
    from tests.vehicle.test_vehicle_configuration_retention import _pipeline_item

    contact = make_contact(db_session, betrieb)
    configuration_id = make_car_before_vin(db_session, betrieb)
    item = _pipeline_item(db_session, betrieb.id, None)
    attach_configuration(db_session, item=item, configuration_id=configuration_id, actor_id=uuid.uuid4())

    response = create_order(client, betrieb, contact.id, None, vehicleConfigurationId=str(configuration_id))

    assert response.status_code == 422
    assert _reason(response) == "service_order_configuration_held"


def test_an_order_names_a_car_by_exactly_one_of_record_and_configuration_in_the_database(
    client, db_session, betrieb
):
    order = _order_before_vin(client, db_session, betrieb)
    with pytest.raises(IntegrityError):
        db_session.execute(update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(order["id"]))
                           .values(vehicle_configuration_id=None))
        db_session.flush()
    db_session.rollback()


# --- criterion 2 (backend): «VIN fehlt» in the list, filterable --------------------------------------


def test_vin_missing_is_a_default_column_of_the_list_and_filters(client, db_session, betrieb):
    without = _order_before_vin(client, db_session, betrieb)
    contact = make_contact(db_session, betrieb)
    with_record = _ok(create_order(client, betrieb, contact.id, make_vehicle(db_session)), 201)

    schema = _ok(client.get("/v1/service-orders/grid-schema", headers=headers(betrieb)))
    column = next(c for c in schema["fields"] if c["field"] == "vinMissing")
    assert column["defaultVisible"] is True

    def listed(*filters: str) -> dict[str, bool]:
        page = _ok(client.get("/v1/service-orders", params=[("filter", f) for f in filters], headers=headers(betrieb)))
        return {item["id"]: item["vinMissing"] for item in page["items"]}

    assert listed() == {without["id"]: True, with_record["id"]: False}
    assert listed("vinMissing:is:true") == {without["id"]: True}
    assert listed("vinMissing:is:false") == {with_record["id"]: False}


# --- criterion 4: received without its VIN -----------------------------------------------------------


def test_the_car_is_received_without_its_vin_and_vehicle_records_no_mileage(client, db_session, betrieb):
    order = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb))

    stay = order["stay"]
    assert (stay["arrivalMileage"], stay["previousMileage"]) == (42_000, None)
    # KAN-1653: the order shows what was typed at its arrival; Vehicle still holds no reading (below).
    assert order["vehicleMileage"] == 42_000
    row = db_session.scalar(select(ServiceStay).where(ServiceStay.id == uuid.UUID(stay["id"])))
    assert (row.vehicle_id, str(row.vehicle_configuration_id)) == (None, order["vehicleConfigurationId"])
    assert row.vehicle_label.startswith(f"{PLATE} · ")
    [arrived] = _messages(db_session, "aftersales.service_stay.arrived", stay["id"])
    assert arrived.payload["vehicleId"] is None
    assert arrived.payload["vehicleConfigurationId"] == order["vehicleConfigurationId"]
    # Vehicle has no record to read the mileage onto: its consumer records nothing (PR-3 carries it).
    consume_once(db_session, message=arrived, consumer_name="vehicle.odometer_from_service_visit",
                 handler=handle_stay_arrived_message)
    assert db_session.scalars(select(VehicleOdometerReading)).all() == []


def test_a_car_before_its_vin_leaves_and_vehicle_records_nothing(client, db_session, betrieb):
    """KAN-817's one departure writer finds the stay by the configuration («Fahrzeug geht: festhalten»
    on a cancelled order; the handover waits for «Rechnungsbereit», PR-4)."""
    order = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb))
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/cancel", json={"reason": "Kunde zieht zurück"},
                            headers=headers(betrieb, if_match=order["version"])))
    left = dt.datetime.now(dt.UTC)

    response = client.post(f"/v1/service-orders/{order['id']}/cancelled-departure",
                           json={"takenByName": "Chiara Lombardi", "departedAt": left.isoformat()},
                           headers=headers(betrieb, if_match=order["version"]))

    assert response.status_code == 201, response.text
    stay = db_session.get(ServiceStay, uuid.UUID(order["stay"]["id"]))
    db_session.refresh(stay)
    assert stay.departed_at is not None
    [departed] = _messages(db_session, "aftersales.service_stay.departed", stay.id)
    assert departed.payload["vehicleId"] is None
    consume_once(db_session, message=departed, consumer_name="vehicle.odometer_from_service_departure",
                 handler=handle_stay_departed_message)
    assert db_session.scalars(select(VehicleOdometerReading)).all() == []


def test_a_second_order_for_the_car_in_the_house_joins_its_stay(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    first = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb, configuration_id))

    second = _order_before_vin(client, db_session, betrieb, configuration_id)

    assert second["stay"]["id"] == first["stay"]["id"]
    assert {o["orderNumber"] for o in second["stay"]["orders"]} == {first["orderNumber"], second["orderNumber"]}


def test_one_running_stay_per_car_before_its_vin_is_also_the_database_s(client, db_session, betrieb):
    order = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb))
    stay = db_session.get(ServiceStay, uuid.UUID(order["stay"]["id"]))
    second = ServiceStay(
        tenant_id=stay.tenant_id, location_id=stay.location_id, location_label=stay.location_label,
        location_label_refreshed_at=stay.location_label_refreshed_at, vehicle_id=None,
        vehicle_configuration_id=stay.vehicle_configuration_id, vehicle_label=stay.vehicle_label,
        vehicle_label_refreshed_at=stay.vehicle_label_refreshed_at, arrived_at=stay.arrived_at,
        arrived_by=stay.arrived_by, arrival_channel=stay.arrival_channel, arrival_mileage=1,
    )
    db_session.add(second)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_work_is_booked_for_a_car_before_its_vin_under_its_configuration(client, db_session, betrieb):
    from app.planning.models.booking import Booking
    from tests.aftersales.planner_support import make_planner

    planner = make_planner(client, db_session, betrieb)
    order = add_job(client, betrieb, _order_before_vin(client, db_session, betrieb))
    job_id = order["jobs"][0]["id"]
    day = dt.datetime.now(dt.UTC).date() + dt.timedelta(days=3)
    starts = dt.datetime.combine(day, dt.time(8, 0), tzinfo=dt.UTC).isoformat()
    ends = dt.datetime.combine(day, dt.time(9, 0), tzinfo=dt.UTC).isoformat()

    response = client.post(
        f"/v1/service-orders/{order['id']}/jobs/{job_id}/bookings",
        json={"workplaceId": str(planner.lift_1), "personIds": [str(planner.lea)], "startsAt": starts,
              "endsAt": ends, "confirmedWarnings": []},
        headers=headers(betrieb, if_match=order["version"]),
    )

    assert response.status_code == 201, response.text
    booking = db_session.scalar(select(Booking).where(Booking.job_id == uuid.UUID(job_id)))
    # ADR-242 (T3): the planner's opaque car is the configuration until PR-3 moves it to the record.
    assert str(booking.vehicle_id) == order["vehicleConfigurationId"]
    assert booking.vehicle_label.startswith(f"{PLATE} · ")


def test_the_desk_finds_the_car_in_the_house_by_its_exact_plate(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb, configuration_id))
    # A car of the house with its record, and one before its VIN not yet received, are not offered.
    contact = make_contact(db_session, betrieb)
    _arrive(client, betrieb, _ok(create_order(client, betrieb, contact.id, make_vehicle(db_session)), 201))
    _order_before_vin(client, db_session, betrieb, make_car_before_vin(db_session, betrieb, plate="ZH 862 999"))
    other = make_betrieb(client, db_session)
    _arrive(client, other, _order_before_vin(client, db_session, other,
                                             make_car_before_vin(db_session, other, plate=PLATE)))

    def found(plate: str) -> list[dict]:
        return _ok(client.get("/v1/service-orders/car-in-house", params={"plate": plate}, headers=headers(betrieb)))

    [car] = found("zh862001")
    assert car["vehicleConfigurationId"] == str(configuration_id)
    assert car["plate"] == PLATE
    assert car["stayId"] == order["stay"]["id"]
    assert car["orders"] == [{"id": order["id"], "orderNumber": order["orderNumber"], "state": "draft"}]
    assert found("ZH 862") == []
    assert found("ZH 862 999") == []


# --- criterion 5, as far as PR-2b reaches: no clock before the VIN -----------------------------------


def _technician(client, betrieb) -> uuid.UUID:
    user = create_user(client, str(betrieb.id), firstName="Marco", lastName="Mechaniker", role="technician",
                       accessRoles=["technician"], isDealerManager=False)
    return uuid.UUID(user["id"])


def _accepted_and_here(client, db_session, betrieb) -> dict:
    order = add_job(client, betrieb, _order_before_vin(client, db_session, betrieb))
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1.5")), 201)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                            json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "accepted"}]},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    return _arrive(client, betrieb, order)


def test_no_clock_starts_on_a_car_whose_vin_is_missing(client, db_session, betrieb):
    order = _accepted_and_here(client, db_session, betrieb)
    tech = _technician(client, betrieb)
    position_id = order["jobs"][0]["positions"][0]["id"]

    response = client.post(f"/v1/technician/positions/{position_id}/clock", json={},
                           headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech))

    assert response.status_code == 409
    assert _reason(response) == "service_order_vin_missing"


def test_no_position_is_reported_done_on_a_car_whose_vin_is_missing(client, db_session, betrieb):
    order = _accepted_and_here(client, db_session, betrieb)
    tech = _technician(client, betrieb)
    position_id = order["jobs"][0]["positions"][0]["id"]

    response = client.post(f"/v1/technician/positions/{position_id}/done", json={},
                           headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech, if_match=order["version"]))

    assert response.status_code == 409
    assert _reason(response) == "service_order_vin_missing"
    position = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))["jobs"][0]["positions"][0]
    assert position["state"] == "open"


def test_rechnungsbereit_is_stopped_while_the_vin_is_missing(client, db_session, betrieb):
    order = _accepted_and_here(client, db_session, betrieb)
    billing = _ok(client.get(f"/v1/service-orders/{order['id']}/billing", headers=headers(betrieb)))
    # The review lists it first, beside what else stops the order (the work is not done).
    assert billing["stops"][0]["reason"] == "service_order_billing_vin_missing"

    refused = client.post(f"/v1/service-orders/{order['id']}/ready-for-billing", json={},
                          headers=headers(betrieb, if_match=billing["version"]))

    assert refused.status_code == 409
    details = refused.json()["error"]["details"]
    assert details["reason"] == "service_order_not_ready_for_billing"
    assert "service_order_billing_vin_missing" in {stop["reason"] for stop in details["stops"]}


def test_an_order_for_a_car_with_its_record_has_no_vin_stop(client, db_session, betrieb):
    contact = make_contact(db_session, betrieb)
    order = _ok(create_order(client, betrieb, contact.id, make_vehicle(db_session)), 201)

    billing = _ok(client.get(f"/v1/service-orders/{order['id']}/billing", headers=headers(betrieb)))

    assert "service_order_billing_vin_missing" not in {stop["reason"] for stop in billing["stops"]}


def test_the_phone_shows_and_finds_the_car_by_its_plate(client, db_session, betrieb):
    order = _accepted_and_here(client, db_session, betrieb)
    tech = _technician(client, betrieb)
    tech_headers = headers(betrieb, AccessRole.TECHNICIAN, user_id=tech)

    [card] = _ok(client.get("/v1/technician/jobs", params={"q": "zh 862 0"}, headers=tech_headers))
    assert (card["vehicleId"], card["plate"], card["orderNumber"]) == (None, PLATE, order["orderNumber"])
    job = _ok(client.get(f"/v1/technician/jobs/{card['jobId']}", headers=tech_headers))
    assert (job["vehicleId"], job["plate"]) == (None, PLATE)
    assert _ok(client.get("/v1/technician/jobs", params={"q": "BE 1"}, headers=tech_headers)) == []


# --- the plate first, kept current ------------------------------------------------------------------


def test_the_nightly_refresh_takes_the_configurations_new_plate(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb, configuration_id))
    db_session.execute(update(VehicleConfiguration).where(VehicleConfiguration.id == configuration_id)
                       .values(licence_plate="ZH 862 002"))
    db_session.commit()

    refresh_order_labels(db_session)

    db_session.expire_all()
    row = db_session.get(ServiceOrder, uuid.UUID(order["id"]))
    stay = db_session.get(ServiceStay, uuid.UUID(order["stay"]["id"]))
    assert row.vehicle_label.startswith("ZH 862 002 · ")
    assert stay.vehicle_label == row.vehicle_label


# --- the workshop as a configuration host -------------------------------------------------------------


def test_the_purge_learns_the_workshop_holds_the_configuration(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb)
    unheld = make_car_before_vin(db_session, betrieb)
    _order_before_vin(client, db_session, betrieb, configuration_id)

    assert referenced_configuration_ids(db_session, [configuration_id, unheld]) == {configuration_id}


def _findings(db_session) -> set[str]:
    labels = set()
    for check in reconciliation.CHECKS:
        if isinstance(check, ReferenceCheck) and find_orphans(db_session, check):
            labels.add(check.label)
        if isinstance(check, StateCheck) and find_rows_in_state(db_session, check):
            labels.add(check.label)
    return labels


def test_reconciliation_watches_the_configuration_and_its_taken_stamp(client, db_session, betrieb):
    order = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb))
    [attached] = _messages(db_session, "aftersales.service_order.configuration_attached", order["id"])
    untaken = "service_order.vehicle_configuration_id names a configuration vehicle has not stamped as taken"
    an_hour_ago = dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)
    db_session.execute(update(ServiceOrder).values(updated_at=an_hour_ago))
    db_session.commit()

    assert _findings(db_session) == {untaken}

    consume_once(db_session, message=attached, consumer_name="vehicle.configuration_taken_by_service_order",
                 handler=handle_configuration_taken_message)
    assert _findings(db_session) == set()

    db_session.execute(update(ServiceOrder).values(vehicle_configuration_id=uuid.uuid4()))
    db_session.execute(update(ServiceStay).values(vehicle_configuration_id=uuid.uuid4()))
    db_session.commit()
    assert {
        "service_order.vehicle_configuration_id -> vehicle_configuration.id",
        "service_stay.vehicle_configuration_id -> vehicle_configuration.id",
    } <= _findings(db_session)


# --- KAN-916: the configurator PATCH keeps the car's identity the workshop holds --------------------


def _patch_configuration(client, db_session, betrieb, configuration_id, body: dict, *roles: AccessRole, manager=False):
    version = db_session.get(VehicleConfiguration, configuration_id).version
    db_session.expire_all()
    return client.patch(f"/v1/configurations/{configuration_id}", json=body,
                        headers=headers(betrieb, *roles, manager=manager, if_match=version))


@pytest.mark.parametrize("plate", [None, "", "   "])
def test_kan916_the_plate_of_a_car_the_workshop_holds_is_not_emptied(client, db_session, betrieb, plate):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    _order_before_vin(client, db_session, betrieb, configuration_id)

    response = _patch_configuration(client, db_session, betrieb, configuration_id, {"licencePlate": plate})

    assert response.status_code == 422, response.text
    assert _reason(response) == "configuration_plate_required"
    db_session.expire_all()
    assert db_session.get(VehicleConfiguration, configuration_id).licence_plate == PLATE


def test_kan916_no_vin_is_typed_on_a_car_the_workshop_holds_whoever_writes(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    _order_before_vin(client, db_session, betrieb, configuration_id)

    for roles, manager in (((AccessRole.AFTERSALES,), False), ((), True)):
        response = _patch_configuration(client, db_session, betrieb, configuration_id, {"vin": unique_vin()},
                                        *roles, manager=manager)
        assert response.status_code == 409, response.text
        assert _reason(response) == "configuration_vin_through_workshop"
    db_session.expire_all()
    assert db_session.get(VehicleConfiguration, configuration_id).vin is None
    # The order stays «VIN fehlt», and a second order for the same car is still possible.
    assert _order_before_vin(client, db_session, betrieb, configuration_id)["vinMissing"] is True


def test_kan935_once_the_vin_is_in_the_fence_names_the_correction(client, db_session, betrieb):
    """The refusal said the VIN «is entered on the workshop order» for a car that has one already, a door
    that refuses it. It names «VIN korrigieren» now (Anto, 2026-12-10, ruling 234)."""

    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _order_before_vin(client, db_session, betrieb, configuration_id)
    vin = unique_vin()
    _ok(client.post(f"/v1/service-orders/{order['id']}/vin", json={"vin": vin},
                    headers=headers(betrieb, if_match=order["version"])))

    for typed in (unique_vin(), None):
        response = _patch_configuration(client, db_session, betrieb, configuration_id, {"vin": typed}, manager=True)
        assert response.status_code == 409, response.text
        assert _reason(response) == "configuration_vin_corrected_in_workshop"
        assert "without its VIN" not in response.json()["error"]["message"]
    emptied = _patch_configuration(client, db_session, betrieb, configuration_id, {"licencePlate": None})
    assert _reason(emptied) == "configuration_plate_required"
    assert "without its VIN" not in emptied.json()["error"]["message"]
    db_session.expire_all()
    assert db_session.get(VehicleConfiguration, configuration_id).vin == vin


def test_kan916_the_plate_of_a_car_the_workshop_holds_may_change_and_other_fields_stay_open(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    _order_before_vin(client, db_session, betrieb, configuration_id)

    changed = _ok(_patch_configuration(client, db_session, betrieb, configuration_id,
                                       {"licencePlate": "ZH 916 002", "mileageKm": 51_000, "vin": None}))

    assert changed["licencePlate"] == "ZH 916 002"
    assert changed["mileageKm"] == 51_000


def test_kan916_a_configuration_no_workshop_order_holds_is_unchanged(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)

    emptied = _ok(_patch_configuration(client, db_session, betrieb, configuration_id, {"licencePlate": None}))
    assert emptied["licencePlate"] is None
    vin = unique_vin()
    typed = _ok(_patch_configuration(client, db_session, betrieb, configuration_id, {"vin": vin}))
    assert typed["vin"] == vin
