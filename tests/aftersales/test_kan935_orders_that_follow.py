"""KAN-935 (ruling 234): the further orders «VIN korrigieren» takes along, and what comes with them.

An order that identified its car itself — the car was typed twice, and both got the same wrong VIN —
has its own configuration corrected with it: Vehicle's half runs for each configuration, and all of
them are taken back when one part fails (ADR-047). An order of a past visit of this car, opened since
the VIN was entered, is listed and proposed, stops the correction by its number while it is ready for
billing, and takes that visit and its mileages along. An older order of the other car does neither.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, update

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
from app.aftersales.models.service_stay import ServiceStay
from app.aftersales.services import vin_correction
from app.core.base import utcnow
from app.vehicle.models.configuration import VehicleConfiguration
from tests.aftersales.service_order_support import headers, make_betrieb, make_car_before_vin
from tests.aftersales.test_kan862_order_without_vin import PLATE, _arrive, _ok, _order_before_vin, _reason
from tests.aftersales.test_kan862_vin_arrives import _enter_vin
from tests.aftersales.test_kan935_vin_correction import (
    _came_apart,
    _configuration,
    _correct,
    _deliver_stay_facts,
    _directly,
    _entry_lock_is_free,
    _mileages,
    _order_for,
    _other_car_with_an_order,
    _read,
    _scope,
    _typed_order,
    _wrongly_entered,
)
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.vin_support import unique_vin

pytestmark = NEEDS_ITS_OWN_CONNECTION


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _arrive_at(client, betrieb, order: dict, mileage: int) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": mileage},
                           headers=headers(betrieb, if_match=_read(client, betrieb, order)["version"])), 201)


def _state(db_session, value: ServiceOrderState, *orders: dict) -> None:
    """«Rechnungsbereit» and back, without the positions, clocks and package they need."""

    db_session.execute(update(ServiceOrder).where(ServiceOrder.id.in_([uuid.UUID(o["id"]) for o in orders]))
                       .values(state=value))
    db_session.commit()


def _hand_over(client, db_session, betrieb, order: dict, *others: dict, mileage: int) -> None:
    _state(db_session, ServiceOrderState.READY_FOR_BILLING, order, *others)
    _ok(client.post(
        f"/v1/service-orders/{order['id']}/handover",
        json={"takenBy": "other", "takenByName": "Lisa", "keyHandedOver": True, "mileage": mileage},
        headers=headers(betrieb, if_match=_read(client, betrieb, order)["version"]),
    ), 201)


def _nothing_came_apart(db_session) -> None:
    db_session.execute(update(VehicleConfiguration).values(updated_at=utcnow() - dt.timedelta(hours=2)))
    db_session.commit()
    assert _came_apart(db_session) == set()


def _on(db_session, *orders: dict) -> list[tuple[str | None, str | None]]:
    """(VIN, record) of each order's configuration."""

    rows = [_configuration(db_session, order) for order in orders]
    return [(row.vin, str(row.vehicle_id)) for row in rows]


# --- the car typed twice: an order with its own configuration ------------------------------------------------


def _typed_twice(client, db_session, betrieb, *, received_twice: bool = False) -> tuple[str, dict, dict]:
    """(the wrong VIN, the order it was entered on first, a later order that typed the car again and got
    the same VIN)."""

    wrong_vin = unique_vin()
    first = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb))
    if received_twice:
        second = _arrive_at(client, betrieb, _order_before_vin(client, db_session, betrieb), 42_005)
        first = _ok(_enter_vin(client, betrieb, first, wrong_vin))
    else:
        first = _ok(_enter_vin(client, betrieb, first, wrong_vin))
        second = _typed_order(client, db_session, betrieb)
    second = _ok(_enter_vin(client, betrieb, second, wrong_vin))
    assert first["vehicleConfigurationId"] != second["vehicleConfigurationId"]
    assert (first["vehicleId"], first["stay"]["id"]) == (second["vehicleId"], second["stay"]["id"])
    return wrong_vin, first, second


def test_the_order_that_typed_the_car_again_has_its_configuration_corrected_with_it(client, db_session, betrieb):
    _vin, first, second = _typed_twice(client, db_session, betrieb)
    [listed] = _scope(client, betrieb, first)["orders"]
    assert (listed["id"], listed["alwaysFollows"], listed["proposed"]) == (second["id"], False, True)
    assert listed["vehicleConfigurationId"] == second["vehicleConfigurationId"]

    vin = unique_vin()
    corrected = _ok(_correct(client, betrieb, first, vin))

    followed = _read(client, betrieb, second)
    assert followed["vehicleId"] == corrected["vehicleId"] != first["vehicleId"]
    assert followed["stay"]["id"] == corrected["stay"]["id"]
    assert _on(db_session, first, second) == [(vin, corrected["vehicleId"])] * 2
    _nothing_came_apart(db_session)

    # …and from the second order, which knows the first from this correction.
    [listed] = _scope(client, betrieb, second)["orders"]
    assert (listed["id"], listed["proposed"]) == (first["id"], True)
    again = _ok(_correct(client, betrieb, second, vin := unique_vin()))
    assert _read(client, betrieb, first)["vehicleId"] == again["vehicleId"]
    assert _on(db_session, first, second) == [(vin, again["vehicleId"])] * 2
    _nothing_came_apart(db_session)


def test_left_with_the_other_car_it_keeps_its_configuration_and_is_corrected_on_its_own(client, db_session, betrieb):
    wrong_vin, first, second = _typed_twice(client, db_session, betrieb)

    _ok(_correct(client, betrieb, first, unique_vin(), alsoOrderIds=[], shownOrderIds=[second["id"]]))

    apart = _read(client, betrieb, second)
    assert (apart["vehicleId"], apart["stay"]) == (second["vehicleId"], None)
    assert _on(db_session, second) == [(wrong_vin, second["vehicleId"])]
    _nothing_came_apart(db_session)
    _arrive(client, betrieb, apart)
    own = _ok(_correct(client, betrieb, second, vin := unique_vin()))
    assert _on(db_session, second) == [(vin, own["vehicleId"])]
    _nothing_came_apart(db_session)


def test_the_orders_of_one_further_configuration_follow_together(client, db_session, betrieb):
    first = _wrongly_entered(client, db_session, betrieb, wrong_vin := unique_vin())
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    second = _typed_order(client, db_session, betrieb, configuration_id)
    third = _typed_order(client, db_session, betrieb, configuration_id)
    _ok(_enter_vin(client, betrieb, second, wrong_vin))
    shown = [row["id"] for row in _scope(client, betrieb, first)["orders"]]
    assert shown == [second["id"], third["id"]]

    refused = _correct(client, betrieb, first, unique_vin(), alsoOrderIds=[second["id"]], shownOrderIds=shown)

    assert (refused.status_code, _reason(refused)) == (409, "service_order_vin_correction_orders_together")
    assert refused.json()["error"]["details"]["orderNumbers"] == [second["orderNumber"], third["orderNumber"]]
    assert _on(db_session, first)[0][0] == wrong_vin

    corrected = _ok(_correct(client, betrieb, first, unique_vin(), alsoOrderIds=shown, shownOrderIds=shown))
    assert {_read(client, betrieb, order)["vehicleId"] for order in (second, third)} == {corrected["vehicleId"]}
    _nothing_came_apart(db_session)


@pytest.mark.parametrize("in_the_house", ["this car's stay", "the other car's stay"])
def test_the_mileages_of_a_car_received_twice_both_move(client, db_session, betrieb, in_the_house):
    """Typed twice and received twice: the VIN made the two stays one, and the ended one's mileage is on
    the wrong car too."""

    if in_the_house == "this car's stay":
        _vin, first, second = _typed_twice(client, db_session, betrieb, received_twice=True)
    else:
        wrong_vin, theirs = _other_car_with_an_order(client, db_session, betrieb)
        theirs = _arrive_at(client, betrieb, theirs, 90_000)
        first = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb))
        second = _arrive_at(client, betrieb, _order_before_vin(client, db_session, betrieb), 42_005)
        for order in (first, second):
            _ok(_enter_vin(client, betrieb, order, wrong_vin))
        first = _read(client, betrieb, first)
        assert first["stay"]["id"] == theirs["stay"]["id"]
    stays = {m.aggregate_id for m in _stay_facts(db_session, betrieb)}
    assert len(stays) == (2 if in_the_house == "this car's stay" else 3)

    listed = [row["id"] for row in _scope(client, betrieb, first)["orders"]]
    corrected = _ok(_correct(client, betrieb, first, unique_vin(), alsoOrderIds=[second["id"]], shownOrderIds=listed))

    assert _read(client, betrieb, second)["stay"]["id"] == corrected["stay"]["id"]
    _deliver_stay_facts(db_session, *stays)
    assert _mileages(db_session, corrected["vehicleId"]) == [42_000, 42_005]
    assert _mileages(db_session, first["vehicleId"]) == ([] if in_the_house == "this car's stay" else [90_000])


def _stay_facts(db_session, betrieb):
    from app.core.outbox_model import OutboxMessage

    return db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.tenant_id == betrieb.id, OutboxMessage.aggregate_type == "service_stay")
    ).all()


@pytest.mark.parametrize("fails_at", ["Vehicle's half of the second", "the workshop's half"])
def test_every_configuration_is_taken_back_when_a_part_fails(client, db_session, betrieb, monkeypatch, fails_at):
    wrong_vin, first, second = _typed_twice(client, db_session, betrieb)
    real, calls = vin_correction.correct_record_configuration_vin, []

    def fail(*args, **kwargs):
        raise RuntimeError("the database went away")

    def second_fails(db, **kwargs):
        calls.append(kwargs["configuration_id"])
        return fail() if len(calls) == 2 else real(db, **kwargs)

    if fails_at == "the workshop's half":
        monkeypatch.setattr(vin_correction, "_move_stays", fail)
    else:
        monkeypatch.setattr(vin_correction, "correct_record_configuration_vin", second_fails)
    with pytest.raises(RuntimeError, match="the database went away"):
        _directly(db_session, betrieb, first, unique_vin())
    monkeypatch.undo()

    assert _on(db_session, first, second) == [(wrong_vin, first["vehicleId"])] * 2
    assert {_read(client, betrieb, order)["vehicleId"] for order in (first, second)} == {first["vehicleId"]}
    _nothing_came_apart(db_session)


def test_one_configuration_that_cannot_be_taken_back_does_not_keep_the_other(client, db_session, betrieb, monkeypatch):
    wrong_vin, first, second = _typed_twice(client, db_session, betrieb)
    vin, real = unique_vin(), vin_correction.revert_record_configuration_vin_correction
    stuck = min(uuid.UUID(order["vehicleConfigurationId"]) for order in (first, second))

    def fail(*args, **kwargs):
        raise RuntimeError("down")

    def one_fails(db, **kwargs):
        return fail() if kwargs["corrected"].configuration_id == stuck else real(db, **kwargs)

    monkeypatch.setattr(vin_correction, "_move_stays", fail)
    monkeypatch.setattr(vin_correction, "revert_record_configuration_vin_correction", one_fails)
    with pytest.raises(RuntimeError):
        _directly(db_session, betrieb, first, vin)
    monkeypatch.undo()

    assert sorted(on for on, _record in _on(db_session, first, second)) == sorted([wrong_vin, vin])
    corrected = _ok(_correct(client, betrieb, first, vin))
    assert _on(db_session, first, second) == [(vin, corrected["vehicleId"])] * 2
    _nothing_came_apart(db_session)


def test_halves_that_came_apart_are_finished_for_every_configuration(client, db_session, betrieb, monkeypatch):
    _vin, first, second = _typed_twice(client, db_session, betrieb)
    vin = unique_vin()

    def fail(*args, **kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(vin_correction, "_move_stays", fail)
    monkeypatch.setattr(vin_correction, "revert_record_configuration_vin_correction", fail)
    with pytest.raises(RuntimeError):
        _directly(db_session, betrieb, first, vin)
    monkeypatch.undo()
    db_session.execute(update(VehicleConfiguration).values(updated_at=utcnow() - dt.timedelta(hours=2)))
    db_session.commit()
    assert len(_came_apart(db_session)) == 2

    corrected = _ok(_correct(client, betrieb, first, vin))

    assert _on(db_session, first, second) == [(vin, corrected["vehicleId"])] * 2
    _nothing_came_apart(db_session)


def test_the_entry_locks_of_both_configurations_are_held_while_vehicle_works(
    client, db_session, betrieb, engine, monkeypatch
):
    """KAN-938: another desk's correction on either order waits."""

    _vin, first, second = _typed_twice(client, db_session, betrieb)
    real, seen = vin_correction.correct_record_configuration_vin, []

    def watched(db, **kwargs):
        seen.append([_entry_lock_is_free(engine, order) for order in (first, second)])
        return real(db, **kwargs)

    monkeypatch.setattr(vin_correction, "correct_record_configuration_vin", watched)
    _directly(db_session, betrieb, first, unique_vin())

    assert seen == [[False, False]] * 2


# --- the orders of a past visit ------------------------------------------------------------------------------


def _shared_visit_then_back(client, db_session, betrieb) -> tuple[dict, dict, str]:
    """Two orders of one visit are ready for billing and the car leaves; the first is taken back and the
    car returns on it. (the first, the second — opened since the wrong VIN —, the first visit's id)."""

    first = _wrongly_entered(client, db_session, betrieb)
    second = _order_for(client, db_session, betrieb, first["vehicleId"])
    past_id = first["stay"]["id"]
    _hand_over(client, db_session, betrieb, first, second, mileage=42_010)
    _state(db_session, ServiceOrderState.ACCEPTED, first)
    return _arrive_at(client, betrieb, first, 42_050), second, past_id


@pytest.mark.parametrize("ticked", [None, True, False])
def test_the_second_order_of_a_past_visit_stops_the_correction_by_its_number(client, db_session, betrieb, ticked):
    first, second, _past_id = _shared_visit_then_back(client, db_session, betrieb)
    [listed] = _scope(client, betrieb, first)["orders"]
    assert (listed["id"], listed["state"]) == (second["id"], "ready_for_billing")
    assert (listed["alwaysFollows"], listed["proposed"]) == (False, True)

    desk = {} if ticked is None else {"alsoOrderIds": [second["id"]] * ticked, "shownOrderIds": [second["id"]]}
    refused = _correct(client, betrieb, first, unique_vin(), **desk)

    assert (refused.status_code, _reason(refused)) == (409, "service_order_vin_correction_ready_for_billing")
    assert refused.json()["error"]["details"]["orderNumbers"] == [second["orderNumber"]]
    assert _read(client, betrieb, first)["vehicleId"] == first["vehicleId"]


@pytest.mark.parametrize("backwards", [False, True], ids=["facts in order", "facts backwards"])
def test_the_past_visit_and_its_mileages_follow_with_its_order(client, db_session, betrieb, backwards):
    first, second, past_id = _shared_visit_then_back(client, db_session, betrieb)
    _state(db_session, ServiceOrderState.ACCEPTED, second)  # taken back too, as the refusal asks

    corrected = _ok(_correct(client, betrieb, first, unique_vin()))

    followed = _read(client, betrieb, second)
    assert followed["vehicleId"] == corrected["vehicleId"] != first["vehicleId"]
    assert followed["stay"]["id"] == corrected["stay"]["id"] == first["stay"]["id"]  # open again: held (decision 61)
    past = db_session.get(ServiceStay, uuid.UUID(past_id), populate_existing=True)
    assert (str(past.vehicle_id), past.vehicle_label) == (corrected["vehicleId"], corrected["vehicleLabel"])
    assert past.departed_at is not None
    _deliver_stay_facts(db_session, past_id, first["stay"]["id"], backwards=backwards)
    assert _mileages(db_session, corrected["vehicleId"]) == [42_000, 42_010, 42_050]
    assert _mileages(db_session, first["vehicleId"]) == []
    _nothing_came_apart(db_session)


def test_an_older_order_of_the_other_car_neither_blocks_nor_moves(client, db_session, betrieb):
    """Decision 61 held it by this car's visit, and it was handed over with it. It stays the other car's, and
    loses only what was never that car's: the plate and the mileage typed at the visit."""

    wrong_vin, theirs = _other_car_with_an_order(client, db_session, betrieb)
    first = _wrongly_entered(client, db_session, betrieb, wrong_vin)
    past_id = first["stay"]["id"]
    _hand_over(client, db_session, betrieb, first, theirs, mileage=42_010)
    _state(db_session, ServiceOrderState.ACCEPTED, first)
    first = _arrive_at(client, betrieb, first, 42_050)
    theirs = _read(client, betrieb, theirs)
    assert (theirs["stay"]["id"], theirs["workshopStatus"]) == (past_id, "handed_over")
    assert _scope(client, betrieb, first)["orders"] == []

    corrected = _ok(_correct(client, betrieb, first, unique_vin()))

    # KAN-1630: the plate typed for this car was never theirs, and the register no longer says so. KAN-1653: nor
    # was the mileage of its visit, which the order had from the stay it shared.
    assert (theirs["vehiclePlate"] is not None, theirs["vehicleMileage"]) == (True, 42_010)
    assert _read(client, betrieb, theirs) == {**theirs, "vehiclePlate": None, "vehicleMileage": None}
    _deliver_stay_facts(db_session, past_id, first["stay"]["id"])
    assert _mileages(db_session, corrected["vehicleId"]) == [42_000, 42_010, 42_050]
    assert _mileages(db_session, theirs["vehicleId"]) == []
    _nothing_came_apart(db_session)


def _own_visit_in_between(client, db_session, betrieb) -> tuple[dict, dict, str]:
    """The first order is ready and its car gone; the car comes again on a new order, opened for the wrong
    record, and leaves; then the first is taken back and the car returns on it."""

    first = _wrongly_entered(client, db_session, betrieb)
    _hand_over(client, db_session, betrieb, first, mileage=42_010)
    second = _arrive_at(client, betrieb, _order_for(client, db_session, betrieb, first["vehicleId"]), 43_000)
    _hand_over(client, db_session, betrieb, second, mileage=43_010)
    _state(db_session, ServiceOrderState.ACCEPTED, first)
    return _arrive_at(client, betrieb, first, 44_000), second, second["stay"]["id"]


def test_a_visit_received_on_an_order_opened_since_is_this_cars_too(client, db_session, betrieb):
    first, second, _visit_id = _own_visit_in_between(client, db_session, betrieb)
    [listed] = _scope(client, betrieb, first)["orders"]
    assert (listed["id"], listed["proposed"]) == (second["id"], True)
    refused = _correct(client, betrieb, first, unique_vin())
    assert refused.json()["error"]["details"]["orderNumbers"] == [second["orderNumber"]]
    _state(db_session, ServiceOrderState.ACCEPTED, second)

    corrected = _ok(_correct(client, betrieb, first, unique_vin()))

    assert _read(client, betrieb, second)["vehicleId"] == corrected["vehicleId"]
    _deliver_stay_facts(db_session, *{m.aggregate_id for m in _stay_facts(db_session, betrieb)})
    assert _mileages(db_session, corrected["vehicleId"]) == [42_000, 42_010, 43_000, 43_010, 44_000]
    assert _mileages(db_session, first["vehicleId"]) == []


def test_the_desk_may_say_that_visit_was_the_other_cars(client, db_session, betrieb):
    """Nothing ties the visit to this car but the record: unticked, the order and its visit are the other
    car's, and its «Rechnungsbereit» is not this car's either."""

    first, second, visit_id = _own_visit_in_between(client, db_session, betrieb)

    corrected = _ok(_correct(client, betrieb, first, unique_vin(), alsoOrderIds=[], shownOrderIds=[second["id"]]))

    left = _read(client, betrieb, second)
    assert (left["vehicleId"], left["state"]) == (first["vehicleId"], "ready_for_billing")
    assert left["stay"]["id"] == visit_id
    _deliver_stay_facts(db_session, *{m.aggregate_id for m in _stay_facts(db_session, betrieb)})
    assert _mileages(db_session, corrected["vehicleId"]) == [42_000, 42_010, 44_000]
    assert _mileages(db_session, first["vehicleId"]) == [43_000, 43_010]


def test_a_past_visit_the_other_car_was_received_for_is_not_this_cars(client, db_session, betrieb):
    """The wrong VIN is another customer's car, which came and went on its own order since; what was opened
    for it while it was here is its own."""

    wrong_vin, theirs = _other_car_with_an_order(client, db_session, betrieb)
    first = _wrongly_entered(client, db_session, betrieb, wrong_vin)
    _hand_over(client, db_session, betrieb, first, theirs, mileage=42_010)
    _state(db_session, ServiceOrderState.ACCEPTED, theirs)
    theirs = _arrive_at(client, betrieb, theirs, 90_000)
    since = _order_for(client, db_session, betrieb, theirs["vehicleId"])
    _hand_over(client, db_session, betrieb, theirs, since, mileage=90_010)
    _state(db_session, ServiceOrderState.ACCEPTED, first)
    first = _arrive_at(client, betrieb, first, 42_050)
    assert _scope(client, betrieb, first)["orders"] == []

    corrected = _ok(_correct(client, betrieb, first, unique_vin()))

    _deliver_stay_facts(db_session, *{m.aggregate_id for m in _stay_facts(db_session, betrieb)})
    assert _mileages(db_session, corrected["vehicleId"]) == [42_000, 42_010, 42_050]
    assert _mileages(db_session, theirs["vehicleId"]) == [90_000, 90_010]


def test_the_visit_of_the_car_typed_again_is_shown_for_the_desk_to_say(client, db_session, betrieb):
    """Received for its own configuration it may be this car or the other: listed, not proposed. Ticked,
    its configuration, its order and its visit follow."""

    first = _wrongly_entered(client, db_session, betrieb, wrong_vin := unique_vin())
    _hand_over(client, db_session, betrieb, first, mileage=42_010)
    second = _arrive_at(client, betrieb, _typed_order(client, db_session, betrieb), 43_000)
    second = _ok(_enter_vin(client, betrieb, second, wrong_vin))
    _hand_over(client, db_session, betrieb, second, mileage=43_010)
    _state(db_session, ServiceOrderState.ACCEPTED, first)
    first = _arrive_at(client, betrieb, first, 44_000)
    [listed] = _scope(client, betrieb, first)["orders"]
    assert (listed["id"], listed["proposed"]) == (second["id"], False)
    ticked = {"alsoOrderIds": [second["id"]], "shownOrderIds": [second["id"]]}
    assert _reason(_correct(client, betrieb, first, unique_vin(), **ticked)) == (
        "service_order_vin_correction_ready_for_billing"
    )
    _state(db_session, ServiceOrderState.ACCEPTED, second)

    corrected = _ok(_correct(client, betrieb, first, vin := unique_vin(), **ticked))

    assert _on(db_session, first, second) == [(vin, corrected["vehicleId"])] * 2
    _deliver_stay_facts(db_session, *{m.aggregate_id for m in _stay_facts(db_session, betrieb)})
    assert _mileages(db_session, corrected["vehicleId"]) == [42_000, 42_010, 43_000, 43_010, 44_000]
    assert _mileages(db_session, first["vehicleId"]) == []
    _nothing_came_apart(db_session)


def test_two_cars_typed_before_either_vin_and_handed_over_together(client, db_session, betrieb):
    """The second order is older than the VIN, but it did not name the record then: nothing tells whether
    its car is this one typed twice, so the desk is shown it, and it stays consistent when left."""

    first = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb))
    second = _order_before_vin(client, db_session, betrieb)
    first = _ok(_enter_vin(client, betrieb, first, wrong_vin := unique_vin()))
    second = _ok(_enter_vin(client, betrieb, second, wrong_vin))
    past_id = first["stay"]["id"]
    _hand_over(client, db_session, betrieb, first, second, mileage=42_010)
    _state(db_session, ServiceOrderState.ACCEPTED, first)
    first = _arrive_at(client, betrieb, first, 42_050)
    [listed] = _scope(client, betrieb, first)["orders"]
    assert (listed["id"], listed["proposed"]) == (second["id"], False)
    ticked = {"alsoOrderIds": [second["id"]], "shownOrderIds": [second["id"]]}
    assert _reason(_correct(client, betrieb, first, unique_vin(), **ticked)) == (
        "service_order_vin_correction_ready_for_billing"
    )

    corrected = _ok(_correct(client, betrieb, first, unique_vin()))

    left = _read(client, betrieb, second)
    assert (left["vehicleId"], left["state"], left["stay"]["id"]) == (second["vehicleId"], "ready_for_billing", past_id)
    assert _on(db_session, second) == [(wrong_vin, second["vehicleId"])]
    _deliver_stay_facts(db_session, past_id, first["stay"]["id"])
    assert _mileages(db_session, corrected["vehicleId"]) == [42_000, 42_010, 42_050]
    _nothing_came_apart(db_session)
