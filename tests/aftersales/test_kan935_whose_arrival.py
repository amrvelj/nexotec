"""KAN-935 (ruling 234): whose arrival it is when «VIN korrigieren» tells two cars apart.

One VIN on two cars: papers mixed up at the desk, or the car the VIN really names came meanwhile. An
arrival belongs to the orders the car was received for, never to an order the desk told apart from it
since. So the car that stays with the wrong VIN keeps or gets back its own arrival as the corrected
one does, no visit goes with an order it was told apart from, and a car that has left is never shown
as in the house again. The plate typed for a car says which of the two an order is proposed for, unless
the desk told that order apart.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, update

from app.aftersales.models.service_order import ServiceOrderState
from app.aftersales.models.service_stay import ServiceStay
from app.aftersales.services import service_order as orders
from app.vehicle.models.configuration import VehicleConfiguration
from tests.aftersales.service_order_support import headers, make_betrieb, make_car_before_vin
from tests.aftersales.test_kan862_order_without_vin import _arrive, _ok, _order_before_vin, _reason
from tests.aftersales.test_kan862_vin_arrives import _enter_vin, _enter_vin_with
from tests.aftersales.test_kan935_orders_that_follow import (
    _arrive_at,
    _hand_over,
    _nothing_came_apart,
    _on,
    _state,
    _stay_facts,
    _typed_twice,
)
from tests.aftersales.test_kan935_vin_correction import (
    _correct,
    _deliver_stay_facts,
    _history,
    _mileages,
    _new_car,
    _order_for,
    _other_car_with_an_order,
    _read,
    _scope,
    _typed_order,
)
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.vin_support import unique_vin

pytestmark = NEEDS_ITS_OWN_CONNECTION

OURS, THEIRS = "ZH 111 111", "BE 222 222"


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _typed(client, db_session, betrieb, plate: str) -> dict:
    return _typed_order(client, db_session, betrieb, plate=plate)


def _two_orders_of_one_car(client, db_session, betrieb) -> tuple[dict, dict]:
    configuration_id = make_car_before_vin(db_session, betrieb, plate=OURS)
    return tuple(_order_before_vin(client, db_session, betrieb, configuration_id) for _ in range(2))


def _listed(client, betrieb, order: dict) -> dict[str, bool]:
    """Order id -> proposed, of the orders the dialog lists."""

    return {row["id"]: row["proposed"] for row in _scope(client, betrieb, order)["orders"]}


def _all_mileages(db_session, betrieb, *vehicle_ids) -> list[list[int]]:
    _deliver_stay_facts(db_session, *{m.aggregate_id for m in _stay_facts(db_session, betrieb)})
    return [_mileages(db_session, vehicle_id) for vehicle_id in vehicle_ids]


def _running(db_session, betrieb) -> set[str]:
    return {
        str(i)
        for i in db_session.scalars(
            select(ServiceStay.id).where(ServiceStay.tenant_id == betrieb.id, ServiceStay.departed_at.is_(None))
        )
    }


# --- two cars in the house with one VIN ------------------------------------------------------------------


def _papers_mixed_up(client, db_session, betrieb) -> tuple[str, dict, dict]:
    """Two customers' cars received this morning; the papers of the second are read for both orders, so the
    second's arrival ended in the first's stay: (the second car's VIN, the first order, the second, each
    as it was received)."""

    vin = unique_vin()
    first = _arrive(client, betrieb, _typed(client, db_session, betrieb, OURS))
    second = _typed(client, db_session, betrieb, THEIRS)
    second = _ok(client.post(
        f"/v1/service-orders/{second['id']}/arrival",
        json={"mileage": 90_000, "keyTag": "B7", "parkingPlace": "Hof 3", "remark": "Kratzer hinten"},
        headers=headers(betrieb, if_match=second["version"]),
    ), 201)
    joined = [_ok(_enter_vin(client, betrieb, order, vin)) for order in (first, second)]
    assert {order["stay"]["id"] for order in joined} == {first["stay"]["id"]}
    return vin, first, second


def test_the_other_car_in_the_house_has_its_own_arrival_again(client, db_session, betrieb):
    vin, first, second = _papers_mixed_up(client, db_session, betrieb)
    register = _order_for(client, db_session, betrieb, _read(client, betrieb, second)["vehicleId"])
    assert _listed(client, betrieb, first) == {second["id"]: False, register["id"]: True}

    corrected = _ok(_correct(client, betrieb, first, unique_vin(), alsoOrderIds=[],
                             shownOrderIds=[second["id"], register["id"]]))

    theirs = _read(client, betrieb, second)
    assert corrected["stay"]["id"] == first["stay"]["id"]
    assert corrected["vehicleId"] != theirs["vehicleId"]
    stay = theirs["stay"]
    assert (stay["id"], stay["arrivalMileage"]) == (second["stay"]["id"], 90_000)
    assert (stay["keyTag"], stay["parkingPlace"], stay["remark"]) == ("B7", "Hof 3", "Kratzer hinten")
    assert (stay["previousMileage"], stay["mileageBelowPrevious"]) == (None, False)  # as it was received
    assert stay["arrivedAt"][:16] == second["stay"]["arrivedAt"][:16]
    assert theirs["workshopStatus"] == second["workshopStatus"]
    # Every order of that car is held by it (decision 61), and its history says so.
    assert _read(client, betrieb, register)["stay"]["id"] == stay["id"]
    row = _history(client, betrieb, second, "service_order_left_stay")
    assert (row["before"], row["after"]["stayId"]) == ({"stayId": first["stay"]["id"]}, stay["id"])
    assert _running(db_session, betrieb) == {first["stay"]["id"], stay["id"]}
    assert _all_mileages(db_session, betrieb, theirs["vehicleId"], corrected["vehicleId"]) == [[90_000], [42_000]]
    assert _on(db_session, second) == [(vin, theirs["vehicleId"])]
    _nothing_came_apart(db_session)
    again = client.post(f"/v1/service-orders/{second['id']}/arrival", json={"mileage": 1},
                        headers=headers(betrieb, if_match=theirs["version"]))
    assert _reason(again) == "service_stay_car_already_here"


def test_each_of_the_two_cars_is_corrected_in_turn(client, db_session, betrieb):
    """The VIN was right for neither: the second correction finds the second car in its own stay."""

    _vin, first, second = _papers_mixed_up(client, db_session, betrieb)
    wrong_id = _read(client, betrieb, first)["vehicleId"]
    ours = _ok(_correct(client, betrieb, first, unique_vin()))
    assert _listed(client, betrieb, second) == {}

    theirs = _ok(_correct(client, betrieb, second, unique_vin()))

    assert (ours["stay"]["id"], theirs["stay"]["id"]) == (first["stay"]["id"], second["stay"]["id"])
    assert _all_mileages(db_session, betrieb, wrong_id, ours["vehicleId"], theirs["vehicleId"]) == [
        [], [42_000], [90_000]
    ]
    _nothing_came_apart(db_session)


# --- the plate says which car an order is proposed for -------------------------------------------------------


def _the_real_car_came_after(client, db_session, betrieb, *, plate: str) -> tuple[str, dict, dict]:
    """Our car stands here with the other's VIN; then a car with `plate` is typed, received and gets it."""

    vin = unique_vin()
    ours = _ok(_enter_vin(client, betrieb, _arrive(client, betrieb, _typed(client, db_session, betrieb, OURS)), vin))
    since = _arrive_at(client, betrieb, _typed(client, db_session, betrieb, plate), 90_000)
    return vin, ours, _ok(_enter_vin(client, betrieb, since, vin))


def test_a_car_typed_with_another_plate_is_listed_and_not_proposed(client, db_session, betrieb):
    vin, ours, theirs = _the_real_car_came_after(client, db_session, betrieb, plate=THEIRS)
    [listed] = _scope(client, betrieb, ours)["orders"]
    assert (listed["id"], listed["proposed"]) == (theirs["id"], False)

    corrected = _ok(_correct(client, betrieb, ours, unique_vin()))  # as proposed

    kept = _read(client, betrieb, theirs)
    assert kept["vehicleId"] == theirs["vehicleId"] != corrected["vehicleId"]
    assert _on(db_session, theirs) == [(vin, theirs["vehicleId"])]
    assert (kept["stay"]["arrivalMileage"], corrected["stay"]["arrivalMileage"]) == (90_000, 42_000)
    assert _all_mileages(db_session, betrieb, theirs["vehicleId"], corrected["vehicleId"]) == [[90_000], [42_000]]
    _nothing_came_apart(db_session)


def test_the_same_plate_however_it_is_spelled_is_this_car_typed_again(client, db_session, betrieb):
    _vin, ours, again = _the_real_car_came_after(client, db_session, betrieb, plate="zh111111")

    assert _listed(client, betrieb, ours) == {again["id"]: True}


def test_a_car_typed_again_in_the_same_stay_is_proposed(client, db_session, betrieb):
    """The VIN was entered with the appointment; at the reception the car is typed again and received there."""

    vin = unique_vin()
    first = _ok(_enter_vin(client, betrieb, _typed(client, db_session, betrieb, OURS), vin))
    again = _arrive(client, betrieb, _typed(client, db_session, betrieb, OURS))
    again = _ok(_enter_vin(client, betrieb, again, vin))
    since = _order_for(client, db_session, betrieb, first["vehicleId"])
    assert _read(client, betrieb, first)["stay"]["id"] == again["stay"]["id"]
    assert _listed(client, betrieb, again) == {first["id"]: True, since["id"]: True}
    assert _listed(client, betrieb, first) == {again["id"]: True, since["id"]: True}

    corrected = _ok(_correct(client, betrieb, first, vin := unique_vin()))  # as proposed

    assert corrected["stay"]["id"] == again["stay"]["id"]
    assert _on(db_session, first, again) == [(vin, corrected["vehicleId"])] * 2
    assert _all_mileages(db_session, betrieb, first["vehicleId"], corrected["vehicleId"]) == [[], [42_000]]
    _nothing_came_apart(db_session)


@pytest.mark.parametrize("received_twice", [False, True])
def test_a_car_typed_twice_moves_whole_from_the_later_order_too(client, db_session, betrieb, received_twice):
    _vin, first, second = _typed_twice(client, db_session, betrieb, received_twice=received_twice)
    assert _listed(client, betrieb, second) == {first["id"]: True}

    corrected = _ok(_correct(client, betrieb, second, unique_vin()))  # as proposed

    assert _read(client, betrieb, first)["vehicleId"] == corrected["vehicleId"]
    assert _running(db_session, betrieb) == {corrected["stay"]["id"]} == {first["stay"]["id"]}
    received = [42_000, 42_005] if received_twice else [42_000]
    assert _all_mileages(db_session, betrieb, first["vehicleId"], corrected["vehicleId"]) == [[], received]
    _nothing_came_apart(db_session)


def test_a_car_the_desk_took_along_once_is_proposed_again_whatever_its_plate(client, db_session, betrieb):
    _vin, ours, since = _the_real_car_came_after(client, db_session, betrieb, plate=THEIRS)
    _ok(_correct(client, betrieb, ours, unique_vin(), alsoOrderIds=[since["id"]], shownOrderIds=[since["id"]]))

    assert _listed(client, betrieb, ours) == {since["id"]: True}
    assert _listed(client, betrieb, since) == {ours["id"]: True}


def test_the_dialog_names_the_plate_each_car_was_typed_with(client, db_session, betrieb):
    """The desk tells the cars apart by it. A car chosen among the vehicles was typed with none."""

    _vin, ours, theirs = _the_real_car_came_after(client, db_session, betrieb, plate=THEIRS)
    register = _order_for(client, db_session, betrieb, ours["vehicleId"])

    scope = _scope(client, betrieb, ours)

    assert scope["plate"] == OURS
    assert {row["id"]: row["plate"] for row in scope["orders"]} == {theirs["id"]: THEIRS, register["id"]: None}


def test_the_other_cars_order_ready_since_a_shared_visit_stops_nothing(client, db_session, betrieb):
    """Both cars left in one stay, both ready for billing. Ours is taken back and returns: the other's
    order stops the correction only when the desk says it is this car's."""

    _vin, ours, theirs = _the_real_car_came_after(client, db_session, betrieb, plate=THEIRS)
    _hand_over(client, db_session, betrieb, ours, theirs, mileage=42_010)
    _state(db_session, ServiceOrderState.ACCEPTED, ours)
    ours = _arrive_at(client, betrieb, ours, 42_050)
    assert _listed(client, betrieb, ours) == {theirs["id"]: False}
    ticked = {"alsoOrderIds": [theirs["id"]], "shownOrderIds": [theirs["id"]]}
    assert _reason(_correct(client, betrieb, ours, unique_vin(), **ticked)) == (
        "service_order_vin_correction_ready_for_billing"
    )

    corrected = _ok(_correct(client, betrieb, ours, unique_vin()))

    assert _read(client, betrieb, theirs)["vehicleId"] == theirs["vehicleId"]
    assert _all_mileages(db_session, betrieb, theirs["vehicleId"], corrected["vehicleId"]) == [
        [90_000], [42_000, 42_010, 42_050]
    ]
    _nothing_came_apart(db_session)


def test_the_other_cars_earlier_visits_are_not_listed(client, db_session, betrieb):
    """A regular customer's car, typed by its own plate each time: only a visit of a car with our plate can
    have been ours."""

    vin = unique_vin()
    visits = {}
    for plate in (THEIRS, OURS, THEIRS):
        order = _arrive_at(client, betrieb, _typed(client, db_session, betrieb, plate), 10_000)
        visits[_ok(_enter_vin(client, betrieb, order, vin))["id"]] = plate
        _hand_over(client, db_session, betrieb, order, mileage=10_005)
    ours = _ok(_enter_vin(client, betrieb, _arrive(client, betrieb, _typed(client, db_session, betrieb, OURS)), vin))

    listed = _listed(client, betrieb, ours)

    assert [visits[order_id] for order_id in listed] == [OURS]
    assert set(listed.values()) == {False}


# --- an order told apart has no part in the arrival it was told apart from -----------------------------------


def test_a_mileage_read_on_the_other_car_does_not_go_with_the_order_told_apart(client, db_session, betrieb):
    first, second = _two_orders_of_one_car(client, db_session, betrieb)
    vin, theirs = _other_car_with_an_order(client, db_session, betrieb)
    theirs = _arrive_at(client, betrieb, theirs, 41_000)
    first = _arrive(client, betrieb, first)  # written on both orders
    first = _ok(_enter_vin_with(client, betrieb, first, vin, []))  # the second is another car's
    second = _arrive_at(client, betrieb, second, 7_000)
    second = _ok(client.post(
        f"/v1/service-orders/{second['id']}/vin", json={"vin": unique_vin(), **_new_car(client, betrieb, OURS)},
        headers=headers(betrieb, if_match=second["version"]),
    ))  # both cars typed with one plate: it goes to the second

    corrected = _ok(_correct(client, betrieb, second, unique_vin()))

    assert corrected["stay"]["id"] == second["stay"]["id"]
    assert _read(client, betrieb, first)["stay"]["id"] == theirs["stay"]["id"]
    assert _all_mileages(db_session, betrieb, theirs["vehicleId"], second["vehicleId"], corrected["vehicleId"]) == [
        [41_000, 42_000], [], [7_000]
    ]


def _told_apart_and_given_the_same_vin(client, db_session, betrieb) -> tuple[dict, dict]:
    first, second = _two_orders_of_one_car(client, db_session, betrieb)
    first = _ok(_enter_vin_with(client, betrieb, _arrive(client, betrieb, first), vin := unique_vin(), []))
    second = _ok(_enter_vin(client, betrieb, _read(client, betrieb, second), vin))
    assert first["vehicleConfigurationId"] != second["vehicleConfigurationId"]
    assert first["stay"]["id"] == second["stay"]["id"]
    return first, second


def test_the_stay_of_the_car_it_was_told_apart_from_is_left_to_that_car(client, db_session, betrieb):
    first, second = _told_apart_and_given_the_same_vin(client, db_session, betrieb)

    corrected = _ok(_correct(client, betrieb, second, unique_vin()))

    assert corrected["stay"] is None  # the second car never came by itself
    assert _read(client, betrieb, first)["stay"]["id"] == first["stay"]["id"]
    assert _all_mileages(db_session, betrieb, first["vehicleId"], corrected["vehicleId"]) == [[42_000], []]
    _nothing_came_apart(db_session)


def test_a_past_visit_of_the_car_it_was_told_apart_from_stays_with_that_car(client, db_session, betrieb):
    first, second = _told_apart_and_given_the_same_vin(client, db_session, betrieb)
    _hand_over(client, db_session, betrieb, first, second, mileage=42_010)
    _state(db_session, ServiceOrderState.ACCEPTED, second)
    second = _arrive_at(client, betrieb, second, 42_050)

    corrected = _ok(_correct(client, betrieb, second, unique_vin()))

    assert _read(client, betrieb, first)["vehicleId"] == first["vehicleId"]
    assert _all_mileages(db_session, betrieb, first["vehicleId"], corrected["vehicleId"]) == [
        [42_000, 42_010], [42_050]
    ]
    _nothing_came_apart(db_session)


@pytest.mark.parametrize("in_the_house", ["the car's own stay", "the other car's stay"])
def test_an_order_told_apart_is_not_proposed_although_its_plate_is_the_same(client, db_session, betrieb, in_the_house):
    """Two orders of one typed car, and the desk said at the entry that the second is another car: so is the
    order opened for that one since."""

    first, second = _two_orders_of_one_car(client, db_session, betrieb)
    vin, theirs = _other_car_with_an_order(client, db_session, betrieb)
    if in_the_house == "the other car's stay":  # the entry ends our stay in it
        theirs = _arrive_at(client, betrieb, theirs, 90_000)
    first = _ok(_enter_vin_with(client, betrieb, _arrive(client, betrieb, first), vin, []))
    third = _typed_order(client, db_session, betrieb, second["vehicleConfigurationId"], plate=OURS)
    second = _ok(_enter_vin(client, betrieb, _read(client, betrieb, second), vin))
    assert first["stay"]["id"] == second["stay"]["id"] == _read(client, betrieb, third)["stay"]["id"]

    assert _listed(client, betrieb, first) == {theirs["id"]: False, second["id"]: False, third["id"]: False}
    assert _listed(client, betrieb, second) == {theirs["id"]: False, first["id"]: False, third["id"]: True}


def test_an_order_told_apart_by_a_correction_is_not_proposed_either(client, db_session, betrieb):
    vin, first, second = _typed_twice(client, db_session, betrieb)
    _ok(_correct(client, betrieb, first, unique_vin(), alsoOrderIds=[], shownOrderIds=[second["id"]]))
    _ok(_correct(client, betrieb, first, vin))  # there and back: the open order of that record joins our stay
    assert _read(client, betrieb, second)["stay"]["id"] == first["stay"]["id"]

    assert _listed(client, betrieb, first) == {second["id"]: False}
    assert _listed(client, betrieb, second) == {first["id"]: False}


# --- the order the car was received on is not this car's any more ---------------------------------------------


def _received_on_an_order_left_out(client, db_session, betrieb, *, cancelled: bool = False) -> tuple[dict, dict]:
    """The car is received on the first order, the second is opened for the car in the house and gets the
    VIN without the first (another car's, or cancelled): the stay goes with the second (ADR-242 T16)."""

    configuration_id = make_car_before_vin(db_session, betrieb, plate=OURS)
    first = _arrive(client, betrieb, _order_before_vin(client, db_session, betrieb, configuration_id))
    second = _order_before_vin(client, db_session, betrieb, configuration_id)
    if cancelled:
        _state(db_session, ServiceOrderState.CANCELLED, first)
    second = _ok(_enter_vin_with(client, betrieb, _read(client, betrieb, second), unique_vin(), []))
    assert second["stay"]["id"] == first["stay"]["id"]
    return first, second


@pytest.mark.parametrize("cancelled", [False, True], ids=["told apart", "cancelled"])
def test_the_stay_an_order_joined_after_the_arrival_goes_with_it(client, db_session, betrieb, cancelled):
    first, second = _received_on_an_order_left_out(client, db_session, betrieb, cancelled=cancelled)
    assert _listed(client, betrieb, second) == {}

    corrected = _ok(_correct(client, betrieb, second, unique_vin()))

    assert corrected["stay"] and corrected["stay"]["id"] == first["stay"]["id"]
    assert corrected["workshopStatus"] == second["workshopStatus"]
    assert _running(db_session, betrieb) == {first["stay"]["id"]}
    assert _all_mileages(db_session, betrieb, second["vehicleId"], corrected["vehicleId"]) == [[], [42_000]]
    _nothing_came_apart(db_session)


def test_a_past_visit_an_order_joined_after_the_arrival_goes_with_it(client, db_session, betrieb):
    _first, second = _received_on_an_order_left_out(client, db_session, betrieb)
    _hand_over(client, db_session, betrieb, second, mileage=42_010)
    _state(db_session, ServiceOrderState.ACCEPTED, second)
    second = _arrive_at(client, betrieb, second, 42_050)

    corrected = _ok(_correct(client, betrieb, second, unique_vin()))

    assert corrected["stay"]["id"] == second["stay"]["id"]
    assert _all_mileages(db_session, betrieb, second["vehicleId"], corrected["vehicleId"]) == [
        [], [42_000, 42_010, 42_050]
    ]
    _nothing_came_apart(db_session)


def test_after_it_the_car_is_corrected_again_and_the_real_one_received(client, db_session, betrieb):
    """No stay without an order stays behind on the wrong record."""

    first, second = _received_on_an_order_left_out(client, db_session, betrieb)
    _ok(_correct(client, betrieb, second, unique_vin()))

    again = _ok(_correct(client, betrieb, second, unique_vin()))
    real = _order_for(client, db_session, betrieb, second["vehicleId"])
    assert real["stay"] is None
    real = _arrive_at(client, betrieb, real, 90_000)

    assert _running(db_session, betrieb) == {again["stay"]["id"], real["stay"]["id"]}
    assert again["stay"]["id"] == first["stay"]["id"]
    assert _all_mileages(db_session, betrieb, real["vehicleId"], again["vehicleId"]) == [[90_000], [42_000]]
    _nothing_came_apart(db_session)


# --- a car that has left is not in the house again -------------------------------------------------------------


def test_a_car_that_left_with_the_other_ones_stay_is_not_here_again(client, db_session, betrieb):
    """Ours was received into the other's stay and left with it; the other comes back alone."""

    vin, theirs = _other_car_with_an_order(client, db_session, betrieb)
    theirs = _arrive_at(client, betrieb, theirs, 90_000)
    ours = _arrive(client, betrieb, _typed(client, db_session, betrieb, OURS))
    ours = _ok(_enter_vin(client, betrieb, ours, vin))
    _hand_over(client, db_session, betrieb, theirs, ours, mileage=90_010)
    _state(db_session, ServiceOrderState.ACCEPTED, ours, theirs)
    theirs = _arrive_at(client, betrieb, theirs, 90_500)
    assert _read(client, betrieb, ours)["stay"]["id"] == theirs["stay"]["id"]

    corrected = _ok(_correct(client, betrieb, ours, unique_vin()))

    assert corrected["stay"]["departedAt"] is not None  # the visit it was handed over with
    assert _running(db_session, betrieb) == {theirs["stay"]["id"]}
    assert _all_mileages(db_session, betrieb, theirs["vehicleId"], corrected["vehicleId"]) == [
        [90_000, 90_010, 90_500], [42_000]
    ]


def test_a_car_received_twice_and_handed_over_once_is_not_here_again(client, db_session, betrieb):
    vin, theirs = _other_car_with_an_order(client, db_session, betrieb)
    _state(db_session, ServiceOrderState.READY_FOR_BILLING, theirs)  # not held by our visit
    first = _arrive(client, betrieb, _typed(client, db_session, betrieb, OURS))
    first = _ok(_enter_vin(client, betrieb, first, vin))
    second = _arrive_at(client, betrieb, _typed(client, db_session, betrieb, OURS), 42_005)
    second = _ok(_enter_vin(client, betrieb, second, vin))
    _hand_over(client, db_session, betrieb, first, second, mileage=42_010)
    _state(db_session, ServiceOrderState.ACCEPTED, first, second, theirs)
    theirs = _arrive_at(client, betrieb, theirs, 90_000)

    corrected = _ok(_correct(client, betrieb, first, unique_vin(), alsoOrderIds=[second["id"]]))

    assert _running(db_session, betrieb) == {theirs["stay"]["id"]}
    followed = _read(client, betrieb, second)
    assert followed["vehicleId"] == corrected["vehicleId"] != theirs["vehicleId"]
    assert _all_mileages(db_session, betrieb, theirs["vehicleId"], corrected["vehicleId"]) == [
        [90_000], [42_000, 42_005, 42_010]
    ]
    _nothing_came_apart(db_session)


def test_the_other_car_that_left_is_not_here_again_either(client, db_session, betrieb):
    """The two cars with one VIN left with one stay; ours returns, its stay holds the other's open order."""

    _vin, first, second = _papers_mixed_up(client, db_session, betrieb)
    _hand_over(client, db_session, betrieb, first, second, mileage=42_010)
    _state(db_session, ServiceOrderState.ACCEPTED, first, second)
    first = _arrive_at(client, betrieb, first, 42_050)
    assert _read(client, betrieb, second)["stay"]["id"] == first["stay"]["id"]

    corrected = _ok(_correct(client, betrieb, first, unique_vin(), alsoOrderIds=[]))

    assert _running(db_session, betrieb) == {corrected["stay"]["id"]} == {first["stay"]["id"]}
    left = _read(client, betrieb, second)
    assert left["vehicleId"] != corrected["vehicleId"]
    assert left["workshopStatus"] == "handed_over"


# --- a history from before the arrival named the order it was received on ----------------------------------------


@pytest.fixture()
def older_history(monkeypatch):
    real = orders.record_order_change

    def without_the_key(db, order, **kwargs):
        if kwargs.get("after"):
            kwargs["after"] = {key: value for key, value in kwargs["after"].items() if key != "receivedOnOrderId"}
        return real(db, order, **kwargs)

    monkeypatch.setattr(orders, "record_order_change", without_the_key)


def test_an_older_past_visit_of_both_cars_stays_with_the_record(client, db_session, betrieb, older_history):
    """Nothing tells whose it was: the other car's order was there too and stays, so the visit does."""

    vin, theirs = _other_car_with_an_order(client, db_session, betrieb)
    ours = _ok(_enter_vin(client, betrieb, _typed(client, db_session, betrieb, OURS), vin))
    theirs = _arrive_at(client, betrieb, theirs, 90_000)
    _hand_over(client, db_session, betrieb, theirs, ours, mileage=90_010)
    _state(db_session, ServiceOrderState.ACCEPTED, ours)
    ours = _arrive_at(client, betrieb, ours, 42_000)

    corrected = _ok(_correct(client, betrieb, ours, unique_vin()))

    assert corrected["stay"]["id"] == ours["stay"]["id"]
    assert _read(client, betrieb, theirs)["vehicleId"] == theirs["vehicleId"]
    assert _all_mileages(db_session, betrieb, theirs["vehicleId"], corrected["vehicleId"]) == [
        [90_000, 90_010], [42_000]
    ]


def test_an_older_past_visit_follows_when_all_its_orders_do(client, db_session, betrieb, older_history):
    ours = _ok(_enter_vin(client, betrieb, _typed(client, db_session, betrieb, OURS), unique_vin()))
    since = _order_for(client, db_session, betrieb, ours["vehicleId"])
    since = _arrive_at(client, betrieb, since, 42_000)
    _hand_over(client, db_session, betrieb, since, ours, mileage=42_010)
    _state(db_session, ServiceOrderState.ACCEPTED, ours, since)
    ours = _arrive_at(client, betrieb, ours, 42_050)
    assert _listed(client, betrieb, ours) == {since["id"]: True}

    corrected = _ok(_correct(client, betrieb, ours, unique_vin()))

    assert _all_mileages(db_session, betrieb, ours["vehicleId"], corrected["vehicleId"]) == [
        [], [42_000, 42_010, 42_050]
    ]


def test_an_older_running_stay_is_the_car_the_vin_is_corrected_for(client, db_session, betrieb, older_history):
    """The car in the house is the one the desk corrects."""

    vin, theirs = _other_car_with_an_order(client, db_session, betrieb)
    ours = _ok(_enter_vin(client, betrieb, _typed(client, db_session, betrieb, OURS), vin))
    ours = _arrive(client, betrieb, ours)
    assert _read(client, betrieb, theirs)["stay"]["id"] == ours["stay"]["id"]

    corrected = _ok(_correct(client, betrieb, ours, unique_vin()))

    assert corrected["stay"]["id"] == ours["stay"]["id"]
    assert _read(client, betrieb, theirs)["stay"] is None
    assert _all_mileages(db_session, betrieb, theirs["vehicleId"], corrected["vehicleId"]) == [[], [42_000]]


# --- a refusal on a further car names its orders -------------------------------------------------------------------


def _set_on_its_configuration(db_session, order: dict, **values) -> None:
    db_session.execute(update(VehicleConfiguration)
                       .where(VehicleConfiguration.id == uuid.UUID(order["vehicleConfigurationId"])).values(**values))
    db_session.commit()


def test_a_chassis_number_one_of_the_cars_cannot_have_names_its_order(client, db_session, betrieb):
    vin, ours, again = _the_real_car_came_after(client, db_session, betrieb, plate=OURS)
    _set_on_its_configuration(db_session, ours, first_registration_date=dt.date(1970, 5, 1))

    refused = _correct(client, betrieb, ours, "1190441001")

    assert (refused.status_code, _reason(refused)) == (422, "chassis_number_requires_pre_1981_registration")
    assert refused.json()["error"]["details"]["carOfOrderNumbers"] == [again["orderNumber"]]
    assert again["orderNumber"] in refused.json()["error"]["message"]
    assert _on(db_session, ours, again) == [(vin, ours["vehicleId"])] * 2
    # The order's own car: the dialog is that order's, nothing else to name.
    _set_on_its_configuration(db_session, ours, first_registration_date=None)
    assert "carOfOrderNumbers" not in _correct(client, betrieb, ours, "1190441001").json()["error"]["details"]


def test_a_chassis_number_that_names_two_records_is_refused(client, db_session, betrieb):
    """A chassis number is one car's only together with its make: typed with another make, the further car
    would be linked to another record than its order."""

    vin, ours, again = _the_real_car_came_after(client, db_session, betrieb, plate=OURS)
    for order, make in ((ours, "Volkswagen"), (again, "Subaru")):
        _set_on_its_configuration(
            db_session, order, first_registration_date=dt.date(1970, 5, 1), brand_display_name=make
        )

    refused = _correct(client, betrieb, ours, "1190441001")

    assert (refused.status_code, _reason(refused)) == (409, "service_order_vin_correction_other_make")
    assert refused.json()["error"]["details"]["orderNumbers"] == [again["orderNumber"]]
    assert _on(db_session, ours, again) == [(vin, ours["vehicleId"])] * 2
    _ok(_correct(client, betrieb, ours, "1190441001", alsoOrderIds=[], shownOrderIds=[again["id"]]))
    _nothing_came_apart(db_session)
