"""KAN-942 (ADR-441): a car with its record is named «Kontrollschild · Marke Modell» in the workshop.

«VIN eintragen» and «Fahrzeug ist da» ask about a plate that is on another car of the group and take the
desk's answer; the order and its stay keep the name when the plate changes later, by the register's fact
and by the nightly refresh; the VIN stays searchable beside the name.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, update

from app.aftersales.consumers import (
    PLATE_CONSUMERS,
    VEHICLE_MERGED_CONSUMER,
    handle_plate_fact_message,
    handle_vehicle_merged_message,
)
from app.aftersales.models.service_order import ServiceOrder
from app.aftersales.models.service_stay import ServiceStay
from app.aftersales.services import vin_arrival
from app.aftersales.services.order_references import refresh_order_labels
from app.core.consumer import consume_once
from app.core.outbox_model import OutboxMessage
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services.merge import MERGED_EVENT, merge_vehicles
from app.vehicle.services.plate import end_plate, swiss_today
from tests.aftersales.service_order_support import (
    create_order,
    headers,
    make_betrieb,
    make_car_before_vin,
    make_contact,
    make_vehicle,
)
from tests.plate_support import seed_plate
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.vin_support import unique_vin

pytestmark = NEEDS_ITS_OWN_CONNECTION

PLATE = "ZH 942001"


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _before_vin(client, db_session, betrieb) -> dict:
    configuration_id = make_car_before_vin(db_session, betrieb, plate="ZH 942 001")
    contact = make_contact(db_session, betrieb)
    return _ok(create_order(client, betrieb, contact.id, None, vehicleConfigurationId=str(configuration_id)), 201)


def _with_record(client, db_session, betrieb) -> dict:
    contact = make_contact(db_session, betrieb)
    return _ok(create_order(client, betrieb, contact.id, make_vehicle(db_session)), 201)


def _post(client, betrieb, order: dict, step: str, **body):
    return client.post(
        f"/v1/service-orders/{order['id']}/{step}", json=body, headers=headers(betrieb, if_match=order["version"])
    )


def _read(client, betrieb, order: dict) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))


def _held(db_session, betrieb) -> VehiclePlate:
    return seed_plate(db_session, vehicle_id=make_vehicle(db_session), group_id=betrieb.group_id, plate=PLATE)


def _holder(response) -> dict:
    assert response.status_code == 409, response.text
    details = response.json()["error"]["details"]
    assert details["reason"] == "plate_current_on_other_vehicle"
    [holder] = details["holders"]
    return holder


def _deliver_plate_facts(db_session) -> int:
    messages = db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type.in_(PLATE_CONSUMERS)).order_by(OutboxMessage.created_at)
    ).all()
    for message in messages:
        consume_once(
            db_session, message=message, consumer_name=PLATE_CONSUMERS[message.event_type],
            handler=handle_plate_fact_message,
        )
    db_session.commit()
    db_session.expire_all()
    return len(messages)


def test_the_question_leaves_the_order_as_it_was_and_yes_is_the_known_cars_vin(client, db_session, betrieb):
    order = _before_vin(client, db_session, betrieb)
    held = _held(db_session, betrieb)  # recorded elsewhere after the order was saved
    vin = unique_vin()

    holder = _holder(_post(client, betrieb, order, "vin", vin=vin))

    assert (holder["vehicleId"], holder["version"]) == (str(held.vehicle_id), held.version)
    after = _read(client, betrieb, order)
    assert (after["version"], after["vinMissing"]) == (order["version"], True)
    assert db_session.scalars(select(VehicleMdm).where(VehicleMdm.vin == vin)).all() == []

    # «Ja, dieses Fahrzeug»: the order takes the known car by its VIN; its plate stands.
    entered = _ok(_post(client, betrieb, order, "vin", vin=holder["vin"]))
    assert (entered["vehicleId"], entered["vehiclePlate"]) == (str(held.vehicle_id), PLATE)
    # Its record is not matched to the catalogue: the configuration's name for the car stands in.
    assert entered["vehicleLabel"] == f"{PLATE} · Volkswagen Golf 1.5 TSI Life"
    db_session.refresh(held)
    assert held.valid_to is None


def test_no_a_new_car_takes_the_plate_and_the_other_car_is_renamed(client, db_session, betrieb):
    known = _with_record(client, db_session, betrieb)
    order = _before_vin(client, db_session, betrieb)
    known_vin = known["vehicleVin"]
    held = seed_plate(
        db_session, vehicle_id=uuid.UUID(known["vehicleId"]), group_id=betrieb.group_id, plate=PLATE
    )
    _deliver_plate_facts(db_session)
    assert _read(client, betrieb, known)["vehicleLabel"] == f"{PLATE} · {known_vin}"

    entered = _ok(
        _post(client, betrieb, order, "vin", vin=unique_vin(),
              plateMoveFrom=[{"plateId": str(held.id), "version": held.version}])
    )

    assert (entered["vehicleLabel"], entered["vehiclePlate"]) == (f"{PLATE} · Volkswagen Golf", PLATE)
    _deliver_plate_facts(db_session)
    assert _read(client, betrieb, known)["vehicleLabel"] == known_vin  # the car lost its plate


@pytest.mark.parametrize("told_apart", [False, True])
def test_an_order_changed_meanwhile_leaves_the_plate_moved_and_the_vin_again_asks_nothing(
    client, db_session, betrieb, monkeypatch, told_apart
):
    """The register's half stands on its own (ADR-441): the desk said which car carries the plate, and
    that holds although the workshop's half was refused — with the VIN on a copy, discarded again, too."""

    order = _before_vin(client, db_session, betrieb)
    also = {}
    if told_apart:
        contact = make_contact(db_session, betrieb)
        body = {"vehicleConfigurationId": order["vehicleConfigurationId"]}
        _ok(create_order(client, betrieb, contact.id, None, **body), 201)
        also = {"alsoOrderIds": []}
    held = _held(db_session, betrieb)
    vin = unique_vin()
    real = vin_arrival.assign_vin_to_record_configuration

    def meanwhile(db, **kwargs):
        assigned = real(db, **kwargs)
        # Another desk saves the order between the two halves.
        db.execute(
            update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(order["id"])).values(version=ServiceOrder.version + 1)
        )
        db.commit()
        return assigned

    monkeypatch.setattr(vin_arrival, "assign_vin_to_record_configuration", meanwhile)
    refused = _post(client, betrieb, order, "vin", vin=vin, **also,
                    plateMoveFrom=[{"plateId": str(held.id), "version": held.version}])
    monkeypatch.undo()

    assert refused.status_code == 409, refused.text
    order = _read(client, betrieb, order)
    assert order["vinMissing"] is True
    db_session.expire_all()
    record = db_session.scalars(select(VehicleMdm).where(VehicleMdm.vin == vin)).one()
    yesterday = swiss_today() - dt.timedelta(days=1)

    def register():
        db_session.expire_all()
        rows = db_session.scalars(select(VehiclePlate).where(VehiclePlate.group_id == betrieb.group_id))
        return {(row.vehicle_id, row.valid_to) for row in rows}

    assert register() == {(held.vehicle_id, yesterday), (record.id, None)}

    entered = _ok(_post(client, betrieb, order, "vin", vin=vin, **also))

    assert (entered["vehicleId"], entered["vehiclePlate"]) == (str(record.id), PLATE)
    assert register() == {(held.vehicle_id, yesterday), (record.id, None)}


def test_a_wechselschild_names_both_cars(client, db_session, betrieb):
    known = _with_record(client, db_session, betrieb)
    order = _before_vin(client, db_session, betrieb)
    held = seed_plate(
        db_session, vehicle_id=uuid.UUID(known["vehicleId"]), group_id=betrieb.group_id, plate=PLATE
    )

    entered = _ok(
        _post(client, betrieb, order, "vin", vin=unique_vin(),
              plateWechselschildWith={"plateId": str(held.id), "version": held.version})
    )
    _deliver_plate_facts(db_session)

    assert entered["vehiclePlate"] == _read(client, betrieb, known)["vehiclePlate"] == PLATE
    found = _ok(client.get("/v1/service-orders", params={"q": "zh 942 001"}, headers=headers(betrieb)))["items"]
    assert {row["id"] for row in found} == {order["id"], known["id"]}


def test_the_car_received_with_its_vin_is_asked_the_same_question(client, db_session, betrieb):
    order = _before_vin(client, db_session, betrieb)
    held = _held(db_session, betrieb)  # recorded elsewhere after the order was saved
    vin = unique_vin()

    holder = _holder(_post(client, betrieb, order, "arrival", mileage=42_000, vin=vin))
    assert _read(client, betrieb, order)["stay"] is None  # nothing was written, the arrival neither

    arrived = _ok(
        _post(client, betrieb, order, "arrival", mileage=42_000, vin=vin,
              plateMoveFrom=[{"plateId": holder["plateId"], "version": holder["version"]}]),
        201,
    )

    assert (arrived["vehicleLabel"], arrived["vehicleVin"]) == (f"{PLATE} · Volkswagen Golf", vin)
    db_session.expire_all()
    stay = db_session.get(ServiceStay, uuid.UUID(arrived["stay"]["id"]))
    assert stay.vehicle_label == arrived["vehicleLabel"]
    assert db_session.get(VehiclePlate, held.id).valid_to == swiss_today() - dt.timedelta(days=1)


def test_a_plate_the_register_does_not_take_leaves_the_car_its_make_model_and_vin(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate="M-AB 1234")
    contact = make_contact(db_session, betrieb)
    order = _ok(create_order(client, betrieb, contact.id, None, vehicleConfigurationId=str(configuration_id)), 201)
    vin = unique_vin()

    entered = _ok(_post(client, betrieb, order, "vin", vin=vin))

    assert (entered["vehicleLabel"], entered["vehiclePlate"]) == (f"Volkswagen Golf · {vin}", None)


def test_a_new_order_for_a_car_with_a_plate_is_named_by_it_and_keeps_the_vin(client, db_session, betrieb):
    held = _held(db_session, betrieb)
    vin = db_session.get(VehicleMdm, held.vehicle_id).vin
    contact = make_contact(db_session, betrieb)

    order = _ok(create_order(client, betrieb, contact.id, held.vehicle_id), 201)

    assert (order["vehicleLabel"], order["vehicleVin"]) == (f"{PLATE} · {vin}", vin)
    for typed in (vin.lower(), vin[-6:], "942 001"):
        found = _ok(client.get("/v1/service-orders", params={"q": typed}, headers=headers(betrieb)))["items"]
        assert [row["id"] for row in found] == [order["id"]], typed
    assert _ok(client.get("/v1/service-orders", params={"q": "ZH 942 002"}, headers=headers(betrieb)))["items"] == []


def test_the_registers_fact_renames_orders_and_stays_once_without_a_version(client, db_session, betrieb):
    order = _with_record(client, db_session, betrieb)
    order = _ok(_post(client, betrieb, order, "arrival", mileage=42_000), 201)
    held = seed_plate(
        db_session, vehicle_id=uuid.UUID(order["vehicleId"]), group_id=betrieb.group_id, plate=PLATE
    )

    assert _deliver_plate_facts(db_session) == 1

    after = _read(client, betrieb, order)
    assert (after["vehicleLabel"], after["version"]) == (f"{PLATE} · {order['vehicleVin']}", order["version"])
    assert db_session.get(ServiceStay, uuid.UUID(order["stay"]["id"])).vehicle_label == after["vehicleLabel"]

    end_plate(
        db_session, row=db_session.get(VehiclePlate, held.id), expected_version=held.version,
        valid_to=swiss_today() - dt.timedelta(days=1), actor_id=None, tenant_id=betrieb.id,
    )
    db_session.commit()
    _deliver_plate_facts(db_session)
    assert _read(client, betrieb, order)["vehicleLabel"] == order["vehicleVin"]


@pytest.mark.parametrize("one_on_the_duplicate", [False, True])
def test_a_merge_that_brings_the_plate_renames_the_rows_already_on_the_survivor(
    client, db_session, betrieb, one_on_the_duplicate
):
    """The merge moves the duplicate's plate and states no plate fact: the order and the running stay
    already on the survivor take their name from the merge's own fact, whether or not another order
    moves with it, and the plate finds them that day, not after the nightly refresh."""

    order = _with_record(client, db_session, betrieb)
    order = _ok(_post(client, betrieb, order, "arrival", mileage=42_000), 201)
    survivor_id = uuid.UUID(order["vehicleId"])
    if one_on_the_duplicate:
        other = _with_record(client, db_session, betrieb)
        duplicate_id = uuid.UUID(other["vehicleId"])
    else:
        duplicate_id = make_vehicle(db_session)
    seed_plate(db_session, vehicle_id=duplicate_id, group_id=betrieb.group_id, plate=PLATE)

    merge_vehicles(db_session, survivor_id=survivor_id, duplicate_id=duplicate_id, actor_id=uuid.uuid4())
    db_session.commit()
    message = db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == MERGED_EVENT, OutboxMessage.aggregate_id == duplicate_id)
    ).one()
    consume_once(
        db_session, message=message, consumer_name=VEHICLE_MERGED_CONSUMER, handler=handle_vehicle_merged_message
    )
    db_session.commit()
    db_session.expire_all()

    after = _read(client, betrieb, order)
    assert (after["vehicleLabel"], after["version"]) == (f"{PLATE} · {order['vehicleVin']}", order["version"])
    assert db_session.get(ServiceStay, uuid.UUID(order["stay"]["id"])).vehicle_label == after["vehicleLabel"]
    found = _ok(client.get("/v1/service-orders", params={"q": "ZH942001"}, headers=headers(betrieb)))["items"]
    assert len(found) == (2 if one_on_the_duplicate else 1)


def test_another_groups_plate_never_names_the_car(client, db_session, betrieb):
    order = _with_record(client, db_session, betrieb)
    seed_plate(db_session, vehicle_id=uuid.UUID(order["vehicleId"]), group_id=uuid.uuid4(), plate=PLATE)

    _deliver_plate_facts(db_session)

    assert _read(client, betrieb, order)["vehicleLabel"] == order["vehicleVin"]


def test_the_nightly_refresh_renames_an_order_from_before_this_change(client, db_session, betrieb):
    order = _with_record(client, db_session, betrieb)
    vin = order["vehicleVin"]
    seed_plate(db_session, vehicle_id=uuid.UUID(order["vehicleId"]), group_id=betrieb.group_id, plate=PLATE)
    row = db_session.get(ServiceOrder, uuid.UUID(order["id"]))
    row.vehicle_label, row.vehicle_vin = f"Volkswagen Golf · {vin}", None
    db_session.commit()

    refresh_order_labels(db_session)

    after = _read(client, betrieb, order)
    assert (after["vehicleLabel"], after["vehicleVin"]) == (f"{PLATE} · {vin}", vin)
