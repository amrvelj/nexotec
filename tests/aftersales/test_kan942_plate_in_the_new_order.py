"""KAN-942 slice B (Anto, 2026-12-24; ADR-441): «Neuer Auftrag» asks whose plate it is.

A plate the group's register knows on another car is answered before the order is saved: «Ja, dieses
Fahrzeug» names that car; «Nein, neues Fahrzeug» ends its plate once the order is saved, and a new car
with its record takes it at once; «Wechselschild» leaves it on both, a car before its VIN joining the
pair when its VIN is entered. Nobody is asked twice.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import func, select

from app.aftersales.models.service_order import ServiceOrder
from app.core.audit_model import AuditEvent
from app.core.consumer import consume_once
from app.core.outbox_model import OutboxMessage
from app.vehicle.consumers import handle_order_plate_answered_message
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.plate import PlateSource, VehiclePlate
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services import plate as plate_service
from app.vehicle.services.plate import current_plates, end_plate, swiss_today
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
A_DAY = dt.timedelta(days=1)
EVENT = "aftersales.service_order.plate_answered"


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


@pytest.fixture()
def contact(db_session, betrieb):
    return make_contact(db_session, betrieb)


@pytest.fixture()
def held(db_session, betrieb) -> VehiclePlate:
    return _held(db_session, betrieb)


def _held(db_session, betrieb, **validity) -> VehiclePlate:
    return seed_plate(
        db_session, vehicle_id=make_vehicle(db_session), group_id=betrieb.group_id, plate=PLATE, **validity
    )


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _reason(response, status: int) -> str:
    assert response.status_code == status, response.text
    return response.json()["error"]["details"]["reason"]


def _ref(row: VehiclePlate) -> dict:
    return {"plateId": str(row.id), "version": row.version}


def _before_vin(db_session, betrieb, plate: str = "zh 942.001") -> str:
    return str(make_car_before_vin(db_session, betrieb, plate=plate))


def _known(client, betrieb, plate: str, **params) -> list[dict]:
    return _ok(client.get("/v1/service-orders/known-cars", params={"plate": plate, **params}, headers=headers(betrieb)))


def _deliver(db_session) -> int:
    messages = db_session.scalars(select(OutboxMessage).where(OutboxMessage.event_type == EVENT)).all()
    for message in messages:
        consume_once(
            db_session, message=message, consumer_name="vehicle.plate_on_order_answered",
            handler=handle_order_plate_answered_message,
        )
    db_session.commit()
    db_session.expire_all()
    return len(messages)


def _enter_vin(client, betrieb, order: dict, vin: str, **body):
    return client.post(
        f"/v1/service-orders/{order['id']}/vin", json={"vin": vin, **body},
        headers=headers(betrieb, if_match=order["version"]),
    )


def _plates_of(db_session, vehicle_id) -> list[VehiclePlate]:
    return list(db_session.scalars(select(VehiclePlate).where(VehiclePlate.vehicle_id == uuid.UUID(str(vehicle_id)))))


def _orders(db_session, betrieb) -> int:
    return db_session.scalar(select(func.count()).select_from(ServiceOrder).where(ServiceOrder.tenant_id == betrieb.id))


# --- what the screen asks about ---------------------------------------------------------------


@pytest.mark.parametrize("typed", ["ZH 942001", "zh942001", "ZH 942 001", "zh-942.001"])
def test_the_known_car_is_named_by_the_exact_plate_however_it_is_spaced(client, db_session, betrieb, held, typed):
    [car] = _known(client, betrieb, typed)

    vehicle = db_session.get(VehicleMdm, held.vehicle_id)
    assert (car["plateId"], car["version"], car["plate"]) == (str(held.id), held.version, PLATE)
    assert (car["vehicleId"], car["vin"], car["vehicleNumber"]) == (
        str(vehicle.id), vehicle.vin, vehicle.vehicle_number
    )
    assert (car["validFrom"], car["make"], car["model"]) == ("2020-01-01", None, None)


@pytest.mark.parametrize("typed", ["ZH 94200", "ZH", "942001", "ZH 9420011", "M-AB 1234", "%"])
def test_a_part_of_a_plate_or_another_text_names_no_car(client, betrieb, held, typed):
    assert _known(client, betrieb, typed) == []


def test_another_groups_register_is_never_asked(client, db_session, betrieb):
    seed_plate(db_session, vehicle_id=make_vehicle(db_session), group_id=uuid.uuid4(), plate=PLATE)

    assert _known(client, betrieb, PLATE) == []


def test_another_betriebs_configuration_is_not_found(client, db_session, betrieb, held):
    other = make_betrieb(client, db_session)
    response = client.get(
        "/v1/service-orders/known-cars",
        params={"plate": PLATE, "vehicleConfigurationId": _before_vin(db_session, other)},
        headers=headers(betrieb),
    )
    assert response.status_code == 404


# --- the order ---------------------------------------------------------------------------------


def test_an_unanswered_plate_saves_no_order_and_names_the_car(client, db_session, betrieb, contact, held):
    response = create_order(client, betrieb, contact.id, None, vehicleConfigurationId=_before_vin(db_session, betrieb))

    assert _reason(response, 409) == "plate_current_on_other_vehicle"
    [holder] = response.json()["error"]["details"]["holders"]
    assert (holder["plateId"], holder["vehicleId"]) == (str(held.id), str(held.vehicle_id))
    assert _orders(db_session, betrieb) == 0


def test_no_a_new_car_before_its_vin_ends_the_other_cars_plate_and_the_vin_asks_nothing(
    client, db_session, betrieb, contact, held
):
    order = _ok(
        create_order(client, betrieb, contact.id, None, vehicleConfigurationId=_before_vin(db_session, betrieb),
                     plateMoveFrom=[_ref(held)]),
        201,
    )
    [fact] = db_session.scalars(select(OutboxMessage).where(OutboxMessage.event_type == EVENT)).all()
    assert "942001" not in str(fact.payload["plateAnswer"])  # the assignment, never the plate (ADR-039)

    assert _deliver(db_session) == 1

    ended = db_session.get(VehiclePlate, held.id)
    assert ended.valid_to == swiss_today() - A_DAY
    audit = db_session.scalar(
        select(AuditEvent).where(AuditEvent.entity_id == held.id, AuditEvent.action == "plate_ended")
    )
    assert (audit.actor_id, audit.tenant_id) == (betrieb.user_id, betrieb.id)
    assert _known(client, betrieb, PLATE) == []

    entered = _ok(_enter_vin(client, betrieb, order, unique_vin()))
    assert (entered["vehicleLabel"], entered["vehiclePlate"]) == (f"{PLATE} · Volkswagen Golf", PLATE)
    [plate] = _plates_of(db_session, entered["vehicleId"])
    assert plate.source is PlateSource.WORKSHOP_BEFORE_VIN


def test_a_plate_recorded_today_ends_tonight_and_nobody_is_asked_again(client, db_session, betrieb, contact):
    held = _held(db_session, betrieb, valid_from=swiss_today())
    order = _ok(
        create_order(client, betrieb, contact.id, None, vehicleConfigurationId=_before_vin(db_session, betrieb),
                     plateMoveFrom=[_ref(held)]),
        201,
    )
    _deliver(db_session)

    assert db_session.get(VehiclePlate, held.id).valid_to == swiss_today()
    assert _known(client, betrieb, PLATE) == []
    entered = _ok(_enter_vin(client, betrieb, order, unique_vin()))
    [plate] = _plates_of(db_session, entered["vehicleId"])
    assert (plate.valid_from, plate.valid_to) == (swiss_today() + A_DAY, None)


def test_the_same_car_typed_twice_in_a_day_still_carries_its_plate_tomorrow(
    client, db_session, betrieb, contact, monkeypatch
):
    """KAN-1664: the desk took the car for another one («Nein, neues Fahrzeug») and its VIN says it is the
    one that carries the plate since today. The answer ended the plate with today, so it is the car's
    again from tomorrow; the assignment that ended stays in the register as it is."""

    first = _ok(
        create_order(client, betrieb, contact.id, None, vehicleConfigurationId=_before_vin(db_session, betrieb)), 201
    )
    vin = unique_vin()
    car = _ok(_enter_vin(client, betrieb, first, vin))["vehicleId"]
    [recorded] = _plates_of(db_session, car)
    second = _ok(
        create_order(client, betrieb, contact.id, None, vehicleConfigurationId=_before_vin(db_session, betrieb),
                     plateMoveFrom=[_ref(recorded)]),
        201,
    )
    _deliver(db_session)

    entered = _ok(_enter_vin(client, betrieb, second, vin))

    assert (entered["vehicleId"], entered["vehiclePlate"]) == (car, PLATE)
    db_session.expire_all()
    today, tomorrow = swiss_today(), swiss_today() + A_DAY
    days = sorted((row.valid_from, row.valid_to) for row in _plates_of(db_session, car))
    assert days == [(today, today), (tomorrow, None)]
    group_id, car_id = betrieb.group_id, uuid.UUID(car)
    now = plate_service._clock()
    for later in range(3):
        monkeypatch.setattr(plate_service, "_clock", lambda days=later: now + days * A_DAY)
        assert current_plates(db_session, group_id=group_id, vehicle_ids=[car_id]) == {car_id: PLATE}, later


def test_a_wechselschild_waits_on_the_configuration_and_the_vin_forms_the_pair(
    client, db_session, betrieb, contact, held
):
    configuration_id = _before_vin(db_session, betrieb)
    order = _ok(
        create_order(client, betrieb, contact.id, None, vehicleConfigurationId=configuration_id,
                     plateWechselschildWith=_ref(held)),
        201,
    )
    _deliver(db_session)

    kept = db_session.get(VehiclePlate, held.id)
    assert (kept.valid_to, kept.is_interchangeable) == (None, False)
    assert db_session.get(VehicleConfiguration, uuid.UUID(configuration_id)).plate_shared_with_id == held.id
    # Asked for the car the answer is about: nothing left to ask. For any other new car it is a question.
    assert _known(client, betrieb, PLATE, vehicleConfigurationId=configuration_id) == []
    assert len(_known(client, betrieb, PLATE)) == 1
    # A second order for the same car is not asked either.
    _ok(create_order(client, betrieb, contact.id, None, vehicleConfigurationId=configuration_id), 201)

    entered = _ok(_enter_vin(client, betrieb, order, unique_vin()))
    db_session.expire_all()
    [plate] = _plates_of(db_session, entered["vehicleId"])
    kept = db_session.get(VehiclePlate, held.id)
    assert plate.plate_group_id == kept.plate_group_id is not None
    assert (plate.is_interchangeable, kept.is_interchangeable, kept.valid_to) == (True, True, None)
    assert entered["vehicleLabel"] == f"{PLATE} · Volkswagen Golf"


def test_the_copy_taken_when_another_order_turns_out_another_car_keeps_the_answer(
    client, db_session, betrieb, contact, held
):
    """ADR-242 T16: an unticked order keeps the configuration, the car the VIN names takes a copy."""

    configuration_id = _before_vin(db_session, betrieb)
    order = _ok(
        create_order(client, betrieb, contact.id, None, vehicleConfigurationId=configuration_id,
                     plateWechselschildWith=_ref(held)),
        201,
    )
    _deliver(db_session)
    _ok(create_order(client, betrieb, contact.id, None, vehicleConfigurationId=configuration_id), 201)

    entered = _ok(_enter_vin(client, betrieb, order, unique_vin(), alsoOrderIds=[]))

    assert entered["vehicleConfigurationId"] != configuration_id
    db_session.expire_all()
    [plate] = _plates_of(db_session, entered["vehicleId"])
    assert plate.plate_group_id == db_session.get(VehiclePlate, held.id).plate_group_id is not None


def test_a_wechselschild_the_register_no_longer_bears_out_is_asked_about_at_the_vin(
    client, db_session, betrieb, contact, held
):
    order = _ok(
        create_order(client, betrieb, contact.id, None, vehicleConfigurationId=_before_vin(db_session, betrieb),
                     plateWechselschildWith=_ref(held)),
        201,
    )
    _deliver(db_session)
    db_session.refresh(held)
    seed_plate(
        db_session, vehicle_id=make_vehicle(db_session), group_id=betrieb.group_id, plate=PLATE, wechselschild_with=held
    )

    response = _enter_vin(client, betrieb, order, unique_vin())

    assert _reason(response, 409) == "plate_current_on_other_vehicle"
    assert len(response.json()["error"]["details"]["holders"]) == 2


@pytest.mark.parametrize("answer", ["move", "wechselschild"])
def test_a_new_car_with_its_record_takes_the_plate_and_its_name_at_once(
    client, db_session, betrieb, contact, held, answer
):
    vehicle_id = make_vehicle(db_session)
    vin = db_session.get(VehicleMdm, vehicle_id).vin
    body = {"plateMoveFrom": [_ref(held)]} if answer == "move" else {"plateWechselschildWith": _ref(held)}

    order = _ok(create_order(client, betrieb, contact.id, vehicle_id, **body), 201)
    assert order["vehicleLabel"] == f"{PLATE} · {vin}"
    _deliver(db_session)

    [plate] = _plates_of(db_session, vehicle_id)
    assert (plate.plate, plate.valid_from, plate.source) == (PLATE, swiss_today(), PlateSource.REGISTER)
    other = db_session.get(VehiclePlate, held.id)
    if answer == "move":
        assert other.valid_to == swiss_today() - A_DAY
    else:
        assert (other.valid_to, other.plate_group_id) == (None, plate.plate_group_id)
    read = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    assert read["vehiclePlate"] == PLATE


@pytest.mark.parametrize("answer", ["move", "wechselschild"])
@pytest.mark.parametrize("ended", [2, 1, 0], ids=["ended_before", "ended_yesterday", "leaves_today"])
def test_a_plate_that_became_free_between_the_answer_and_the_save_still_goes_to_the_new_car(
    client, db_session, betrieb, contact, ended, answer
):
    """Both answers say the new car carries the plate: that the other car's assignment ended meanwhile
    leaves nothing to end or to join there, and the order never names a plate the register has not got."""

    today = swiss_today()
    held = _held(db_session, betrieb, valid_from=today - ended * A_DAY, valid_to=today - ended * A_DAY)
    vehicle_id = make_vehicle(db_session)
    vin = db_session.get(VehicleMdm, vehicle_id).vin

    body = {"plateMoveFrom": [_ref(held)]} if answer == "move" else {"plateWechselschildWith": _ref(held)}
    order = _ok(create_order(client, betrieb, contact.id, vehicle_id, **body), 201)
    assert _deliver(db_session) == 1

    [plate] = _plates_of(db_session, vehicle_id)
    # A plate that leaves the other car today starts here tomorrow, and names the order from then.
    starts = today if ended else today + A_DAY
    assert (plate.plate, plate.valid_from, plate.valid_to) == (PLATE, starts, None)
    assert (plate.is_interchangeable, plate.plate_group_id) == (False, None)
    assert order["vehicleLabel"] == (f"{PLATE} · {vin}" if ended else vin)
    assert db_session.get(VehiclePlate, held.id).valid_to == today - ended * A_DAY


def _end(db_session, betrieb, row: VehiclePlate, day: dt.date) -> None:
    """«Beenden» on the other car, as the screen does it: the assignment's version rises."""

    end_plate(
        db_session, row=row, valid_to=day, expected_version=row.version, actor_id=None, tenant_id=betrieb.id
    )
    db_session.commit()


@pytest.mark.parametrize("answer", ["move", "wechselschild"])
@pytest.mark.parametrize("ended", [2, 1])
def test_a_plate_ended_on_the_other_car_before_the_fact_arrives_is_the_new_cars_alone(
    client, db_session, betrieb, contact, held, ended, answer
):
    """The order is saved and the other car's assignment ends before the worker applies the answer:
    nothing left to end or to join, so the plate is the new car's, not a dead letter."""

    vehicle_id = make_vehicle(db_session)
    body = {"plateMoveFrom": [_ref(held)]} if answer == "move" else {"plateWechselschildWith": _ref(held)}
    _ok(create_order(client, betrieb, contact.id, vehicle_id, **body), 201)
    last_day = swiss_today() - ended * A_DAY
    _end(db_session, betrieb, held, last_day)

    assert _deliver(db_session) == 1

    [plate] = _plates_of(db_session, vehicle_id)
    assert (plate.plate, plate.valid_from, plate.valid_to) == (PLATE, swiss_today(), None)
    assert (plate.is_interchangeable, plate.plate_group_id) == (False, None)
    assert db_session.get(VehiclePlate, held.id).valid_to == last_day


@pytest.mark.parametrize("answer", ["move", "wechselschild"])
@pytest.mark.parametrize("late", [0, 1], ids=["the_same_day", "a_day_later"])
def test_an_answer_holds_for_the_orders_day_when_the_other_car_loses_the_plate_that_day(
    client, db_session, betrieb, contact, held, late, answer
):
    """The other car still carries the plate on the order's day, its last: both answers do what they
    say, also when the worker applies them a day later."""

    vehicle_id = make_vehicle(db_session)
    body = {"plateMoveFrom": [_ref(held)]} if answer == "move" else {"plateWechselschildWith": _ref(held)}
    _ok(create_order(client, betrieb, contact.id, vehicle_id, **body), 201)
    day = swiss_today() - late * A_DAY
    message = db_session.scalar(select(OutboxMessage).where(OutboxMessage.event_type == EVENT))
    message.payload = {**message.payload, "orderDate": day.isoformat()}
    _end(db_session, betrieb, held, day)

    assert _deliver(db_session) == 1

    [plate] = _plates_of(db_session, vehicle_id)
    other = db_session.get(VehiclePlate, held.id)
    assert (plate.plate, plate.valid_from, plate.valid_to) == (PLATE, day, None)
    if answer == "move":
        assert (other.valid_to, plate.plate_group_id) == (day - A_DAY, None)
    else:
        assert other.valid_to == day
        assert plate.plate_group_id is not None
        assert plate.plate_group_id == other.plate_group_id


def test_a_wechselschild_before_the_vin_with_a_plate_that_ended_meanwhile_is_the_new_cars_alone(
    client, db_session, betrieb, contact
):
    held = _held(db_session, betrieb, valid_to=swiss_today() - A_DAY)

    order = _ok(
        create_order(client, betrieb, contact.id, None, vehicleConfigurationId=_before_vin(db_session, betrieb),
                     plateWechselschildWith=_ref(held)),
        201,
    )
    assert _deliver(db_session) == 0

    entered = _ok(_enter_vin(client, betrieb, order, unique_vin()))
    [plate] = _plates_of(db_session, entered["vehicleId"])
    assert (plate.plate, plate.valid_from, plate.plate_group_id) == (PLATE, swiss_today(), None)


def test_an_answer_the_register_already_bears_out_states_nothing(client, db_session, betrieb, contact):
    """The plate was recorded on the new car itself meanwhile: named by it, nothing left to write."""

    held = _held(db_session, betrieb, valid_to=swiss_today() - A_DAY)
    vehicle_id = make_vehicle(db_session)
    seed_plate(db_session, vehicle_id=vehicle_id, group_id=betrieb.group_id, plate=PLATE, valid_from=swiss_today())

    order = _ok(create_order(client, betrieb, contact.id, vehicle_id, plateMoveFrom=[_ref(held)]), 201)

    assert order["vehicleLabel"].startswith(f"{PLATE} · ")
    assert _deliver(db_session) == 0


def test_the_known_car_needs_no_answer_and_its_plate_stands(client, db_session, betrieb, contact, held):
    order = _ok(create_order(client, betrieb, contact.id, held.vehicle_id), 201)

    assert order["vehicleLabel"].startswith(f"{PLATE} · ")
    assert _deliver(db_session) == 0


def test_an_order_refused_for_another_reason_changes_no_plate(client, db_session, betrieb, held):
    blocked = make_contact(db_session, betrieb, blocked_reason="Betreibung offen")

    response = create_order(
        client, betrieb, blocked.id, None, vehicleConfigurationId=_before_vin(db_session, betrieb),
        plateMoveFrom=[_ref(held)],
    )

    assert _reason(response, 409) == "service_order_contact_blocked"
    assert _deliver(db_session) == 0
    assert db_session.get(VehiclePlate, held.id).valid_to is None


def test_an_answer_about_another_assignment_is_refused(client, db_session, betrieb, contact, held):
    other = seed_plate(
        db_session, vehicle_id=make_vehicle(db_session), group_id=betrieb.group_id, plate="ZH 942002"
    )
    configuration_id = _before_vin(db_session, betrieb)

    wrong = create_order(client, betrieb, contact.id, None, vehicleConfigurationId=configuration_id,
                         plateMoveFrom=[_ref(other)])
    assert _reason(wrong, 409) == "plate_current_on_other_vehicle"
    stale = create_order(client, betrieb, contact.id, None, vehicleConfigurationId=configuration_id,
                         plateMoveFrom=[{**_ref(held), "version": held.version + 1}])
    assert stale.status_code == 409, stale.text
    both = create_order(client, betrieb, contact.id, None, vehicleConfigurationId=configuration_id,
                        plateMoveFrom=[_ref(held)], plateWechselschildWith=_ref(held))
    assert _reason(both, 422) == "plate_move_and_wechselschild"
    assert _orders(db_session, betrieb) == 0


def test_an_answer_naming_a_free_plates_or_another_groups_assignment_touches_nothing(
    client, db_session, betrieb, contact, held
):
    """The typed plate is on no car: ids sent beside it are compared with nothing, so none is stated."""

    free = _before_vin(db_session, betrieb, plate="ZH 942999")
    _ok(create_order(client, betrieb, contact.id, None, vehicleConfigurationId=free, plateMoveFrom=[_ref(held)]), 201)
    assert _deliver(db_session) == 0

    foreign = seed_plate(db_session, vehicle_id=make_vehicle(db_session), group_id=uuid.uuid4(), plate=PLATE)
    response = create_order(client, betrieb, contact.id, make_vehicle(db_session), plateMoveFrom=[_ref(foreign)])
    assert response.status_code == 404, response.text
    assert db_session.get(VehiclePlate, held.id).valid_to is None


def test_a_vin_entered_before_the_answer_arrives_settles_the_plate_itself(client, db_session, betrieb, contact, held):
    order = _ok(
        create_order(client, betrieb, contact.id, None, vehicleConfigurationId=_before_vin(db_session, betrieb),
                     plateMoveFrom=[_ref(held)]),
        201,
    )
    # The worker has not delivered yet: the desk is asked at the VIN and says Wechselschild now.
    entered = _ok(_enter_vin(client, betrieb, order, unique_vin(), plateWechselschildWith=_ref(held)))

    _deliver(db_session)

    assert db_session.get(VehiclePlate, held.id).valid_to is None
    assert len(_plates_of(db_session, entered["vehicleId"])) == 1


def test_a_plate_the_register_does_not_take_is_never_a_question(client, db_session, betrieb, contact, held):
    _ok(
        create_order(client, betrieb, contact.id, None,
                     vehicleConfigurationId=_before_vin(db_session, betrieb, plate="M-AB 1234")),
        201,
    )
