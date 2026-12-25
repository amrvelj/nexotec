"""KAN-935 (Anto, 2026-12-10, ruling 234): «VIN korrigieren» on the workshop order.

A VIN entered wrongly in the workshop is corrected by the role aftersales or the dealer manager, with
a reason, while the car is in the house and nothing on its orders is ready for billing. The orders,
the stay, the planner's bookings and the mileages move to the corrected car; the other car keeps its
own. Vehicle's half first, on its own sessions, and taken back when the workshop's fails (ADR-047).
"""

import datetime as dt
import hashlib
import uuid

import pytest
from sqlalchemy import select, text, update

from app.aftersales import reconciliation
from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
from app.aftersales.models.service_stay import ServiceOrderStay, ServiceStay
from app.aftersales.services import vin_correction
from app.core.auth import AccessRole
from app.core.base import utcnow
from app.core.errors import ConflictError
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import StateCheck, find_rows_in_state
from app.planning.consumers import handle_order_vehicle_identified_message
from app.planning.models.booking import Booking
from app.vehicle.consumers import handle_stay_arrived_message, handle_stay_vehicle_identified_message
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.vehicle_history import VehicleOdometerReading
from app.vehicle.models.vehicle_mdm import VehicleMdm
from tests.aftersales.service_order_support import (
    create_order,
    headers,
    make_betrieb,
    make_car_before_vin,
    make_contact,
    make_vehicle,
)
from tests.aftersales.test_kan862_order_without_vin import PLATE, _arrive, _ok, _order_before_vin, _reason
from tests.aftersales.test_kan862_vin_arrives import _enter_vin, _record
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.vin_support import unique_vin

pytestmark = NEEDS_ITS_OWN_CONNECTION

REASON = "VIN vom falschen Ausweis abgetippt"


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _read(client, betrieb, order: dict) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))


def _correct(client, betrieb, order: dict, vin: str, *, as_: dict | None = None, **body):
    current = _read(client, betrieb, order)
    return client.post(
        f"/v1/service-orders/{order['id']}/vin-correction",
        json={"newVin": vin, "reason": REASON, **body},
        headers=as_ or headers(betrieb, if_match=current["version"]),
    )


def _scope(client, betrieb, order: dict) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order['id']}/vin-correction", headers=headers(betrieb)))


def _wrongly_entered(client, db_session, betrieb, vin: str | None = None, *, arrive_first: bool = True) -> dict:
    """An order for a car in the house whose VIN was entered — wrongly, as it turns out."""

    order = _order_before_vin(client, db_session, betrieb)
    if arrive_first:
        order = _arrive(client, betrieb, order)
    order = _ok(_enter_vin(client, betrieb, order, vin or unique_vin()))
    return order if arrive_first else _arrive(client, betrieb, order)


def _order_for(client, db_session, betrieb, vehicle_id) -> dict:
    return _ok(create_order(client, betrieb, make_contact(db_session, betrieb).id, uuid.UUID(str(vehicle_id))), 201)


def _facts(db_session, *aggregate_ids) -> list[OutboxMessage]:
    ids = [uuid.UUID(str(i)) for i in aggregate_ids]
    return list(db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.aggregate_id.in_(ids)).order_by(OutboxMessage.id)
    ))


_STAY_HANDLERS = {
    "aftersales.service_stay.arrived": handle_stay_arrived_message,
    "aftersales.service_stay.vehicle_identified": handle_stay_vehicle_identified_message,
}


def _deliver_stay_facts(db_session, *stay_ids, backwards: bool = False) -> None:
    messages = _facts(db_session, *stay_ids)
    for message in reversed(messages) if backwards else messages:
        _STAY_HANDLERS[message.event_type](db_session, message)
    db_session.commit()


def _mileages(db_session, vehicle_id) -> list[int]:
    return sorted(db_session.scalars(
        select(VehicleOdometerReading.value).where(VehicleOdometerReading.vehicle_id == uuid.UUID(str(vehicle_id)))
    ))


def _history(client, betrieb, order: dict, action: str) -> dict:
    items = _ok(client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)))["items"]
    [row] = [row for row in items if row["action"] == action]
    return row


# --- the car's orders, stay and mileages move ----------------------------------------------------------


@pytest.mark.parametrize("arrive_first", [True, False], ids=["received before the VIN", "received after the VIN"])
@pytest.mark.parametrize("backwards", [False, True], ids=["facts in order", "facts backwards"])
def test_the_order_the_stay_and_the_mileage_move_to_the_corrected_car(
    client, db_session, betrieb, arrive_first, backwards
):
    wrong_vin, vin = unique_vin(), unique_vin()
    order = _wrongly_entered(client, db_session, betrieb, wrong_vin, arrive_first=arrive_first)
    wrong_id = order["vehicleId"]

    corrected = _ok(_correct(client, betrieb, order, f" {vin.lower()} "))

    record = _record(db_session, vin)
    assert corrected["vehicleId"] == str(record.id) != wrong_id
    assert corrected["vehicleConfigurationId"] == order["vehicleConfigurationId"]
    assert corrected["vehicleLabel"].endswith(vin)
    assert corrected["version"] == order["version"] + 1
    assert (corrected["stay"]["id"], corrected["stay"]["arrivalMileage"]) == (order["stay"]["id"], 42_000)
    stay = db_session.get(ServiceStay, uuid.UUID(order["stay"]["id"]))
    assert (stay.vehicle_id, stay.vehicle_label) == (record.id, corrected["vehicleLabel"])
    configuration = db_session.get(VehicleConfiguration, uuid.UUID(order["vehicleConfigurationId"]))
    assert (configuration.vin, configuration.vehicle_id) == (vin, record.id)
    assert db_session.get(VehicleMdm, uuid.UUID(wrong_id)).vin == wrong_vin  # another car's: untouched
    _deliver_stay_facts(db_session, stay.id, backwards=backwards)
    assert _mileages(db_session, record.id) == [42_000]
    assert _mileages(db_session, wrong_id) == []


def test_the_history_and_the_fact_say_what_was_corrected(client, db_session, betrieb):
    order = _wrongly_entered(client, db_session, betrieb)

    corrected = _ok(_correct(client, betrieb, order, unique_vin()))

    row = _history(client, betrieb, order, "service_order_vin_corrected")
    assert row["reason"] == REASON
    assert row["before"]["vehicleLabel"] == order["vehicleLabel"]
    assert row["after"]["vehicleLabel"] == corrected["vehicleLabel"]
    fact = [m for m in _facts(db_session, order["id"]) if m.event_type.endswith("vehicle_identified")][-1]
    assert fact.payload["vehicleId"] == corrected["vehicleId"]
    assert fact.payload["fromCarId"] == order["vehicleId"]
    # Every car the order named: the configuration before its VIN, and the wrong record.
    assert fact.payload["formerCarIds"] == sorted([order["vehicleConfigurationId"], order["vehicleId"]])


def test_only_a_corrected_vin_names_the_former_cars(client, db_session, betrieb):
    """ADR-202: one payload shape; the two keys are null on every other fact."""

    order = _wrongly_entered(client, db_session, betrieb)
    for fact in _facts(db_session, order["id"]):
        assert fact.payload["formerCarIds"] is None
    for fact in _facts(db_session, order["stay"]["id"]):
        assert fact.payload["correctedFromVehicleId"] is None


def test_every_order_naming_the_car_follows(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    first = _order_before_vin(client, db_session, betrieb, configuration_id)
    second = _order_before_vin(client, db_session, betrieb, configuration_id)
    first = _ok(_enter_vin(client, betrieb, _arrive(client, betrieb, first), unique_vin()))
    [listed] = _scope(client, betrieb, first)["orders"]
    assert (listed["id"], listed["alwaysFollows"], listed["proposed"]) == (second["id"], True, True)

    corrected = _ok(_correct(client, betrieb, first, unique_vin(), alsoOrderIds=[], shownOrderIds=[second["id"]]))

    other = _read(client, betrieb, second)
    assert other["vehicleId"] == corrected["vehicleId"]
    assert other["stay"]["id"] == corrected["stay"]["id"]
    row = _history(client, betrieb, second, "service_order_vin_corrected")
    assert (row["after"]["vinCorrectedOn"], row["reason"]) == (first["orderNumber"], REASON)


def test_a_second_correction_moves_on_from_the_first(client, db_session, betrieb):
    order = _wrongly_entered(client, db_session, betrieb)
    first = _ok(_correct(client, betrieb, order, unique_vin()))

    second = _ok(_correct(client, betrieb, order, unique_vin()))

    _deliver_stay_facts(db_session, order["stay"]["id"], backwards=True)
    assert [_mileages(db_session, o["vehicleId"]) for o in (order, first, second)] == [[], [], [42_000]]


# --- the planner's bookings ------------------------------------------------------------------------------


@pytest.mark.parametrize("there_and_back", [False, True], ids=["corrected once", "corrected there and back"])
@pytest.mark.parametrize("backwards", [False, True], ids=["facts in order", "facts backwards"])
def test_the_bookings_move_to_the_corrected_car(client, db_session, betrieb, backwards, there_and_back):
    from app.planning.models.booking import BookingKind, BookingStatus

    order = _order_before_vin(client, db_session, betrieb)
    now = utcnow()
    booking = Booking(
        tenant_id=betrieb.id, kind=BookingKind.DROP_OFF, status=BookingStatus.BOOKED,
        starts_at=now + dt.timedelta(days=2), ends_at=now + dt.timedelta(days=2, minutes=30),
        reference_type="aftersales.order", reference_id=uuid.UUID(order["id"]), reference_label=order["orderNumber"],
        reference_label_refreshed_at=now, vehicle_id=uuid.UUID(order["vehicleConfigurationId"]),
        vehicle_label=order["vehicleLabel"], vehicle_label_refreshed_at=now,
    )
    db_session.add(booking)
    db_session.commit()
    vin = unique_vin()
    order = _ok(_enter_vin(client, betrieb, _arrive(client, betrieb, order), vin))
    corrected = _ok(_correct(client, betrieb, order, unique_vin()))
    if there_and_back:  # the VIN entered first was right after all: the late fact names that car as left
        corrected = _ok(_correct(client, betrieb, order, vin))
        assert corrected["vehicleId"] == order["vehicleId"]
    facts = [m for m in _facts(db_session, order["id"]) if m.event_type.endswith("vehicle_identified")]
    assert len(facts) == (3 if there_and_back else 2)

    for fact in reversed(facts) if backwards else facts:
        handle_order_vehicle_identified_message(db_session, fact)
    db_session.commit()

    db_session.refresh(booking)
    assert (str(booking.vehicle_id), booking.vehicle_label) == (corrected["vehicleId"], corrected["vehicleLabel"])


# --- the other car's orders are told apart -----------------------------------------------------------------


def _other_car_with_an_order(client, db_session, betrieb) -> tuple[str, dict]:
    """A customer's car of the register with an open order here: (its VIN, the order)."""

    vehicle_id = make_vehicle(db_session)
    return db_session.get(VehicleMdm, vehicle_id).vin, _order_for(client, db_session, betrieb, vehicle_id)


def test_the_other_cars_order_keeps_its_record_and_leaves_the_stay(client, db_session, betrieb):
    wrong_vin, theirs = _other_car_with_an_order(client, db_session, betrieb)
    order = _wrongly_entered(client, db_session, betrieb, wrong_vin)  # decision 61 held theirs by our stay
    assert _read(client, betrieb, theirs)["stay"]["id"] == order["stay"]["id"]
    # Opened in the house for the car on the desk: it names the record, and is this car's.
    since = _order_for(client, db_session, betrieb, order["vehicleId"])
    listed = {row["id"]: (row["alwaysFollows"], row["proposed"]) for row in _scope(client, betrieb, order)["orders"]}
    assert listed == {theirs["id"]: (False, False), since["id"]: (False, True)}

    corrected = _ok(_correct(client, betrieb, order, unique_vin()))  # the proposal, unticked by nobody

    told_apart, followed = _read(client, betrieb, theirs), _read(client, betrieb, since)
    assert (told_apart["vehicleId"], told_apart["stay"]) == (theirs["vehicleId"], None)
    assert _history(client, betrieb, theirs, "service_order_left_stay")["after"] == {
        "toldApartFrom": order["orderNumber"],
        "vinCorrectedOn": order["orderNumber"],
    }
    assert followed["vehicleId"] == corrected["vehicleId"]
    assert followed["stay"]["id"] == corrected["stay"]["id"] == order["stay"]["id"]


def test_the_desk_may_tick_the_other_way(client, db_session, betrieb):
    wrong_vin, theirs = _other_car_with_an_order(client, db_session, betrieb)
    order = _wrongly_entered(client, db_session, betrieb, wrong_vin)
    since = _order_for(client, db_session, betrieb, order["vehicleId"])

    corrected = _ok(_correct(client, betrieb, order, unique_vin(), alsoOrderIds=[theirs["id"]],
                             shownOrderIds=[theirs["id"], since["id"]]))

    assert _read(client, betrieb, theirs)["vehicleId"] == corrected["vehicleId"]
    assert _read(client, betrieb, since)["vehicleId"] == order["vehicleId"]


@pytest.mark.parametrize("body", [
    {"shownOrderIds": []},
    {"alsoOrderIds": [str(uuid.uuid4())]},
], ids=["the screen showed another list", "a tick on an order that is not listed"])
def test_another_list_of_orders_is_refused_and_nothing_is_written(client, db_session, betrieb, body):
    wrong_vin, _theirs = _other_car_with_an_order(client, db_session, betrieb)
    order = _wrongly_entered(client, db_session, betrieb, wrong_vin)

    refused = _correct(client, betrieb, order, unique_vin(), **body)

    assert (refused.status_code, _reason(refused)) == (409, "service_order_vin_orders_changed")
    db_session.expire_all()
    assert db_session.get(VehicleConfiguration, uuid.UUID(order["vehicleConfigurationId"])).vin == wrong_vin


@pytest.mark.parametrize("corrected_car_is_here", [False, True])
def test_orders_that_joined_the_other_cars_stay_leave_it_with_their_own_arrival(
    client, db_session, betrieb, corrected_car_is_here
):
    """The wrong VIN named a car really in the house: the entry ended this car's stay in that one's.
    The correction leaves the other car's stay alone and sets this car's arrival up again."""

    wrong_vin, theirs = _other_car_with_an_order(client, db_session, betrieb)
    theirs = _arrive(client, betrieb, theirs)
    order = _order_before_vin(client, db_session, betrieb)
    received = _ok(client.post(
        f"/v1/service-orders/{order['id']}/arrival",
        json={"mileage": 7_000, "keyTag": "A7", "parkingPlace": "Hof 3", "remark": "Kratzer hinten"},
        headers=headers(betrieb, if_match=order["version"]),
    ), 201)
    order = _ok(_enter_vin(client, betrieb, received, wrong_vin))
    assert order["stay"]["id"] == theirs["stay"]["id"] != received["stay"]["id"]
    right_vin, right = _other_car_with_an_order(client, db_session, betrieb)
    if corrected_car_is_here:
        right = _arrive(client, betrieb, right)

    corrected = _ok(_correct(client, betrieb, order, right_vin))

    kept = _read(client, betrieb, theirs)
    assert (kept["vehicleId"], kept["stay"]["id"]) == (theirs["vehicleId"], theirs["stay"]["id"])
    assert corrected["vehicleId"] == right["vehicleId"]
    right = _read(client, betrieb, right)
    assert right["stay"]["id"] == corrected["stay"]["id"]  # one car, one stay (decision 61)
    if not corrected_car_is_here:
        stay = corrected["stay"]
        assert stay["id"] == received["stay"]["id"]
        assert (stay["arrivalMileage"], stay["keyTag"], stay["parkingPlace"]) == (7_000, "A7", "Hof 3")
        assert stay["arrivedAt"][:16] == received["stay"]["arrivedAt"][:16]
    _deliver_stay_facts(db_session, received["stay"]["id"], theirs["stay"]["id"])
    assert _mileages(db_session, theirs["vehicleId"]) == [42_000]
    assert 7_000 in _mileages(db_session, corrected["vehicleId"])
    running = db_session.scalars(
        select(ServiceStay.id).where(ServiceStay.tenant_id == betrieb.id, ServiceStay.departed_at.is_(None))
    ).all()
    assert len(running) == 2  # two cars in the house, one stay each


def test_an_order_whose_car_never_came_leaves_the_other_cars_stay(client, db_session, betrieb):
    wrong_vin, theirs = _other_car_with_an_order(client, db_session, betrieb)
    theirs = _arrive(client, betrieb, theirs)
    order = _ok(_enter_vin(client, betrieb, _order_before_vin(client, db_session, betrieb), wrong_vin))

    corrected = _ok(_correct(client, betrieb, order, unique_vin()))

    assert corrected["stay"] is None
    assert _read(client, betrieb, theirs)["stay"]["id"] == theirs["stay"]["id"]


def _their_car_arrives_after_the_wrong_entry(client, db_session, betrieb) -> tuple[dict, dict]:
    """The wrong VIN is another customer's, and that customer comes: received on their own order, the
    car's stay holds ours too (decision 61). (our order, theirs)."""

    wrong_vin, theirs = _other_car_with_an_order(client, db_session, betrieb)
    order = _ok(_enter_vin(client, betrieb, _order_before_vin(client, db_session, betrieb), wrong_vin))
    theirs = _arrive(client, betrieb, theirs)
    assert _read(client, betrieb, order)["stay"]["id"] == theirs["stay"]["id"]
    return order, theirs


def test_the_other_car_received_after_the_wrong_entry_keeps_its_stay(client, db_session, betrieb):
    order, theirs = _their_car_arrives_after_the_wrong_entry(client, db_session, betrieb)

    corrected = _ok(_correct(client, betrieb, order, unique_vin()))  # the proposal

    kept = _read(client, betrieb, theirs)
    assert (kept["vehicleId"], kept["stay"]["id"]) == (theirs["vehicleId"], theirs["stay"]["id"])
    assert corrected["stay"] is None  # our car never came
    _deliver_stay_facts(db_session, theirs["stay"]["id"])
    assert _mileages(db_session, theirs["vehicleId"]) == [42_000]
    assert _mileages(db_session, corrected["vehicleId"]) == []

    # Our car comes and its VIN is corrected again: their stay is still theirs, though our history names it.
    ours = _arrive(client, betrieb, _read(client, betrieb, order))
    again = _ok(_correct(client, betrieb, order, unique_vin()))
    assert again["stay"]["id"] == ours["stay"]["id"] != theirs["stay"]["id"]
    assert _read(client, betrieb, theirs)["stay"]["id"] == theirs["stay"]["id"]


def test_an_order_opened_with_the_other_car_in_the_house_is_proposed_as_its_own(client, db_session, betrieb):
    """As when that car had come before the wrong entry; the desk may still tick it."""

    order, theirs = _their_car_arrives_after_the_wrong_entry(client, db_session, betrieb)
    since = _order_for(client, db_session, betrieb, theirs["vehicleId"])

    listed = {row["id"]: row["proposed"] for row in _scope(client, betrieb, order)["orders"]}
    assert listed == {theirs["id"]: False, since["id"]: False}
    corrected = _ok(_correct(client, betrieb, order, unique_vin(), alsoOrderIds=[since["id"]], shownOrderIds=list(listed)))

    ticked, kept = _read(client, betrieb, since), _read(client, betrieb, theirs)
    assert (ticked["vehicleId"], ticked["stay"]) == (corrected["vehicleId"], None)
    assert (kept["vehicleId"], kept["stay"]["id"]) == (theirs["vehicleId"], theirs["stay"]["id"])


def test_the_other_cars_order_ticked_takes_its_arrival_along(client, db_session, betrieb):
    """The desk says the order the car was received on is this car's: then so is the arrival."""

    order, theirs = _their_car_arrives_after_the_wrong_entry(client, db_session, betrieb)
    wrong_id, stay_id = theirs["vehicleId"], theirs["stay"]["id"]

    corrected = _ok(_correct(client, betrieb, order, unique_vin(), alsoOrderIds=[theirs["id"]],
                             shownOrderIds=[theirs["id"]]))

    ticked = _read(client, betrieb, theirs)
    assert ticked["vehicleId"] == corrected["vehicleId"] != wrong_id
    assert ticked["stay"]["id"] == corrected["stay"]["id"] == stay_id
    _deliver_stay_facts(db_session, stay_id)
    assert (_mileages(db_session, wrong_id), _mileages(db_session, corrected["vehicleId"])) == ([], [42_000])


def test_this_car_received_on_an_order_opened_after_the_entry_follows_again_and_again(client, db_session, betrieb):
    order = _ok(_enter_vin(client, betrieb, _order_before_vin(client, db_session, betrieb), unique_vin()))
    since = _arrive(client, betrieb, _order_for(client, db_session, betrieb, order["vehicleId"]))

    for _ in range(2):  # the second correction knows the order from the first
        [listed] = _scope(client, betrieb, order)["orders"]
        assert (listed["id"], listed["alwaysFollows"], listed["proposed"]) == (since["id"], False, True)
        corrected = _ok(_correct(client, betrieb, order, unique_vin()))
        followed = _read(client, betrieb, since)
        assert followed["vehicleId"] == corrected["vehicleId"]
        assert followed["stay"]["id"] == corrected["stay"]["id"] == since["stay"]["id"]

    _deliver_stay_facts(db_session, since["stay"]["id"])
    assert _mileages(db_session, corrected["vehicleId"]) == [42_000]


def test_the_stay_joins_the_one_the_corrected_car_has_here(client, db_session, betrieb):
    order = _wrongly_entered(client, db_session, betrieb)
    right_vin, right = _other_car_with_an_order(client, db_session, betrieb)
    right = _arrive(client, betrieb, right)

    corrected = _ok(_correct(client, betrieb, order, right_vin))

    assert corrected["stay"]["id"] == right["stay"]["id"]
    db_session.expire_all()
    assert db_session.get(ServiceStay, uuid.UUID(order["stay"]["id"])) is None
    held = db_session.scalars(
        select(ServiceOrderStay.service_order_id).where(ServiceOrderStay.stay_id == uuid.UUID(right["stay"]["id"]))
    ).all()
    assert {str(i) for i in held} == {order["id"], right["id"]}
    _deliver_stay_facts(db_session, order["stay"]["id"])
    assert _mileages(db_session, order["vehicleId"]) == []


# --- when it is refused ----------------------------------------------------------------------------------------


def test_a_car_not_in_the_house_is_refused(client, db_session, betrieb):
    order = _ok(_enter_vin(client, betrieb, _order_before_vin(client, db_session, betrieb), unique_vin()))

    refused = _correct(client, betrieb, order, unique_vin())

    assert (refused.status_code, _reason(refused)) == (409, "service_order_vin_correction_car_not_here")


def test_an_order_of_the_car_ready_for_billing_is_refused_by_number(client, db_session, betrieb):
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _order_before_vin(client, db_session, betrieb, configuration_id)
    ready = _order_before_vin(client, db_session, betrieb, configuration_id)
    order = _ok(_enter_vin(client, betrieb, _arrive(client, betrieb, order), unique_vin()))
    db_session.execute(update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(ready["id"]))
                       .values(state=ServiceOrderState.READY_FOR_BILLING))
    db_session.commit()

    refused = _correct(client, betrieb, order, unique_vin())

    assert (refused.status_code, _reason(refused)) == (409, "service_order_vin_correction_ready_for_billing")
    assert refused.json()["error"]["details"]["orderNumbers"] == [ready["orderNumber"]]
    # …and on that order itself, as every change of a frozen order.
    assert _reason(_correct(client, betrieb, ready, unique_vin())) == "service_order_frozen"


def test_a_car_without_a_vin_and_one_chosen_among_the_vehicles_are_refused(client, db_session, betrieb):
    before_vin = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb))
    _vin, chosen = _other_car_with_an_order(client, db_session, betrieb)
    chosen = _arrive(client, betrieb, chosen)

    assert _reason(_correct(client, betrieb, before_vin, unique_vin())) == "service_order_vin_correction_no_vin"
    assert _reason(_correct(client, betrieb, chosen, unique_vin())) == "service_order_vin_not_entered_here"
    assert _scope(client, betrieb, chosen) == {"vin": None, "orders": []}


def test_vehicles_own_refusals_reach_the_desk(client, db_session, betrieb):
    from app.vehicle.models.stock_holding import VehicleStockHolding

    vin = unique_vin()
    order = _wrongly_entered(client, db_session, betrieb, vin)
    stocked = make_vehicle(db_session)
    db_session.add(VehicleStockHolding(tenant_id=betrieb.id, stock_item_id=uuid.uuid4(), stock_number="L-7",
                                       vehicle_id=stocked))
    db_session.commit()
    stocked_vin = db_session.get(VehicleMdm, stocked).vin

    assert _scope(client, betrieb, order)["vin"] == vin
    assert _reason(_correct(client, betrieb, order, vin)) == "vin_unchanged"
    assert _reason(_correct(client, betrieb, order, "WVWZZZ1KZAW-0000")) == "vin_invalid"
    assert _reason(_correct(client, betrieb, order, stocked_vin)) == "vin_already_in_stock"
    assert _read(client, betrieb, order)["version"] == order["version"]


@pytest.mark.parametrize("reason", ["", "   ", "x" * 501])
def test_a_reason_is_required(client, db_session, betrieb, reason):
    order = _wrongly_entered(client, db_session, betrieb)

    assert _correct(client, betrieb, order, unique_vin(), reason=reason).status_code == 422


def test_the_role_aftersales_and_the_manager_correct_nobody_else_does(client, db_session, betrieb):
    order = _wrongly_entered(client, db_session, betrieb)
    version = order["version"]

    for role in (AccessRole.PARTS, AccessRole.FINANCE, AccessRole.SALES, AccessRole.TECHNICIAN):
        refused = _correct(client, betrieb, order, unique_vin(), as_=headers(betrieb, role, if_match=version))
        assert refused.status_code == 403, role
    _ok(_correct(client, betrieb, order, unique_vin(), as_=headers(betrieb, manager=True, if_match=version)))


def test_another_betriebs_order_is_a_404_and_if_match_is_judged(client, db_session, betrieb):
    order = _wrongly_entered(client, db_session, betrieb)
    stranger = make_betrieb(client, db_session)
    url = f"/v1/service-orders/{order['id']}/vin-correction"
    body = {"newVin": unique_vin(), "reason": REASON}

    assert client.get(url, headers=headers(stranger)).status_code == 404
    assert client.post(url, json=body, headers=headers(stranger, if_match=order["version"])).status_code == 404
    assert client.post(url, json=body, headers=headers(betrieb, if_match=order["version"] - 1)).status_code == 409
    assert client.post(url, json=body, headers=headers(betrieb)).status_code in (400, 428)
    assert _read(client, betrieb, order)["vehicleId"] == order["vehicleId"]


def test_the_same_key_corrects_once(client, db_session, betrieb):
    order = _wrongly_entered(client, db_session, betrieb)
    body = {"newVin": unique_vin(), "reason": REASON}
    sent = {**headers(betrieb, if_match=order["version"]), "Idempotency-Key": str(uuid.uuid4())}

    first, again = (client.post(f"/v1/service-orders/{order['id']}/vin-correction", json=body, headers=sent)
                    for _ in range(2))

    assert (first.status_code, again.status_code) == (200, 200)
    assert first.json() == again.json()
    assert _read(client, betrieb, order)["version"] == order["version"] + 1


# --- two halves (ADR-047) ------------------------------------------------------------------------------------------


def _directly(db_session, betrieb, order: dict, vin: str):
    return vin_correction.correct_vin(
        db_session, tenant_id=betrieb.id, order_id=uuid.UUID(order["id"]), expected_version=order["version"],
        new_vin=vin, reason=REASON, actor_id=betrieb.user_id,
    )


def _configuration(db_session, order: dict) -> VehicleConfiguration:
    db_session.expire_all()
    return db_session.get(VehicleConfiguration, uuid.UUID(order["vehicleConfigurationId"]))


def _came_apart(db_session) -> set[str]:
    return {
        check.label
        for check in reconciliation.CHECKS
        if isinstance(check, StateCheck)
        and "another car than its configuration" in check.label
        and find_rows_in_state(db_session, check)
    }


@pytest.mark.parametrize("fails_at", ["the workshop's half", "the commit"])
def test_vehicles_half_is_taken_back_when_the_workshops_fails(client, db_session, betrieb, monkeypatch, fails_at):
    wrong_vin = unique_vin()
    order = _wrongly_entered(client, db_session, betrieb, wrong_vin)

    def fail(*args, **kwargs):
        raise RuntimeError("the database went away")

    if fails_at == "the commit":
        monkeypatch.setattr(db_session, "commit", fail)
    else:
        monkeypatch.setattr(vin_correction, "_move_stays", fail)
    with pytest.raises(RuntimeError, match="the database went away"):
        _directly(db_session, betrieb, order, unique_vin())
    monkeypatch.undo()

    configuration = _configuration(db_session, order)
    assert (configuration.vin, str(configuration.vehicle_id)) == (wrong_vin, order["vehicleId"])
    assert _read(client, betrieb, order)["vehicleId"] == order["vehicleId"]
    assert not [m for m in _facts(db_session, order["id"], order["stay"]["id"])
                if m.payload.get("formerCarIds") or m.payload.get("correctedFromVehicleId")]


def test_a_commit_that_landed_is_not_taken_back(client, db_session, betrieb, monkeypatch):
    order, vin = _wrongly_entered(client, db_session, betrieb), unique_vin()
    real = db_session.commit

    def landed_but_unanswered():
        real()
        raise RuntimeError("the answer was lost")

    monkeypatch.setattr(db_session, "commit", landed_but_unanswered)
    with pytest.raises(RuntimeError, match="the answer was lost"):
        _directly(db_session, betrieb, order, vin)
    monkeypatch.undo()

    assert _configuration(db_session, order).vin == vin
    assert _read(client, betrieb, order)["vehicleId"] == str(_record(db_session, vin).id)


def test_halves_that_came_apart_are_reported_and_the_same_vin_finishes_them(client, db_session, betrieb, monkeypatch):
    order, vin = _wrongly_entered(client, db_session, betrieb), unique_vin()

    def fail(*args, **kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(vin_correction, "_move_stays", fail)
    monkeypatch.setattr(vin_correction, "revert_record_configuration_vin_correction", fail)
    with pytest.raises(RuntimeError):  # the first error is the one reported
        _directly(db_session, betrieb, order, vin)
    monkeypatch.undo()
    assert _configuration(db_session, order).vin == vin
    assert _came_apart(db_session) == set()  # within the grace: the workshop's half may be running
    db_session.execute(
        update(VehicleConfiguration).where(VehicleConfiguration.id == uuid.UUID(order["vehicleConfigurationId"]))
        .values(updated_at=utcnow() - dt.timedelta(hours=2))
    )
    db_session.commit()
    assert _came_apart(db_session) == {
        "service_order names another car than its configuration",
        "service_stay names another car than its configuration",
    }
    refused = _correct(client, betrieb, order, unique_vin())
    assert _reason(refused) == "configuration_vin_correction_unfinished"
    assert refused.json()["error"]["details"]["vin"] == vin

    _ok(_correct(client, betrieb, order, vin))

    assert _came_apart(db_session) == set()


def test_a_past_visit_left_with_the_other_car_is_no_alarm(client, db_session, betrieb):
    """A past stay that also held an order that does not move stays as it was (`_move_stays`): that is
    how the correction ends it, not a half that came apart, and nobody could finish it."""

    order = _wrongly_entered(client, db_session, betrieb)
    second = _order_for(client, db_session, betrieb, order["vehicleId"])
    past_id = uuid.UUID(order["stay"]["id"])

    def state(value: ServiceOrderState, *rows: dict) -> None:
        db_session.execute(update(ServiceOrder).where(ServiceOrder.id.in_([uuid.UUID(row["id"]) for row in rows]))
                           .values(state=value))
        db_session.commit()

    state(ServiceOrderState.READY_FOR_BILLING, order, second)
    _ok(client.post(
        f"/v1/service-orders/{order['id']}/handover",
        json={"takenBy": "other", "takenByName": "Lisa", "keyHandedOver": True, "mileage": 42_100},
        headers=headers(betrieb, if_match=_read(client, betrieb, order)["version"]),
    ), 201)
    state(ServiceOrderState.ACCEPTED, order)  # «Rechnungsbereit» taken back, and the car returns on it
    order = _arrive(client, betrieb, _read(client, betrieb, order))

    corrected = _ok(_correct(client, betrieb, order, unique_vin()))

    db_session.execute(
        update(VehicleConfiguration).where(VehicleConfiguration.id == uuid.UUID(order["vehicleConfigurationId"]))
        .values(updated_at=utcnow() - dt.timedelta(hours=2))
    )
    db_session.commit()
    past = db_session.get(ServiceStay, past_id, populate_existing=True)
    assert past.departed_at is not None
    assert str(past.vehicle_id) == order["vehicleId"] != corrected["vehicleId"]
    assert _came_apart(db_session) == set()


def test_the_correction_holds_the_entrys_lock_while_vehicle_works(client, db_session, betrieb, engine, monkeypatch):
    """KAN-938: one entry or correction per car at a time."""

    order = _wrongly_entered(client, db_session, betrieb)
    digest = hashlib.sha256(f"aftersales.vin_entry:{order['vehicleConfigurationId']}".encode()).digest()
    key = int.from_bytes(digest[:8], "big", signed=True)

    def free() -> bool:
        with engine.connect() as other:
            got = other.execute(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": key}).scalar_one()
            other.rollback()
        return bool(got)

    seen: list[bool] = []
    real, real_stays = vin_correction.correct_record_configuration_vin, vin_correction._move_stays

    def watched(db, **kwargs):
        seen.append(free())
        return real(db, **kwargs)

    def watched_stays(db, **kwargs):
        seen.append(free())
        return real_stays(db, **kwargs)

    monkeypatch.setattr(vin_correction, "correct_record_configuration_vin", watched)
    monkeypatch.setattr(vin_correction, "_move_stays", watched_stays)
    _directly(db_session, betrieb, order, unique_vin())

    assert seen == [False, False]
    assert free() is True


def test_a_version_that_moved_while_vehicle_worked_is_refused_and_taken_back(
    client, db_session, betrieb, engine, monkeypatch
):
    wrong_vin = unique_vin()
    order = _wrongly_entered(client, db_session, betrieb, wrong_vin)
    real = vin_correction.correct_record_configuration_vin

    def meanwhile(db, **kwargs):
        with engine.begin() as other:
            other.execute(update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(order["id"]))
                          .values(version=ServiceOrder.version + 1))
        return real(db, **kwargs)

    monkeypatch.setattr(vin_correction, "correct_record_configuration_vin", meanwhile)
    with pytest.raises(ConflictError):
        _directly(db_session, betrieb, order, unique_vin())

    assert _configuration(db_session, order).vin == wrong_vin
