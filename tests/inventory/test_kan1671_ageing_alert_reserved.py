"""KAN-1671: the nightly ageing alert leaves out a reserved car.

A car a contract holds needs no nudge to sell it. It is judged again at the first check after its
reservation ends, and then tells the highest threshold it reached meanwhile, once.
"""

import uuid

import pytest

from app.inventory.services.ageing_alert import state_crossed_thresholds
from app.inventory.services.reservation import release_without_key, reserve_without_key
from tests.inventory.test_kan926_ageing_alert import _betrieb, _car, _checked_days, _facts, _stand, _thresholds_told


def _reserve(db, item) -> uuid.UUID:
    answer = reserve_without_key(db, tenant_id=item.tenant_id, stock_item_id=item.id, contract_id=uuid.uuid4())
    return uuid.UUID(str(answer["reservationId"]))


def _release(db, item, reservation_id: uuid.UUID) -> None:
    release_without_key(db, tenant_id=item.tenant_id, reservation_id=reservation_id)


def test_a_reserved_car_states_nothing_and_is_not_stamped(db_session):
    betrieb = _betrieb(db_session)
    reserved = _car(db_session, betrieb.id, days=30, checked=29)
    free = _car(db_session, betrieb.id, days=30, checked=29)
    _reserve(db_session, reserved)

    result = state_crossed_thresholds(db_session)

    assert (result.checked, result.stated, result.reserved) == (1, 1, 1)
    assert _facts(db_session, reserved) == []
    assert _checked_days(db_session, reserved) == 29
    assert _thresholds_told(db_session, free) == [30]


@pytest.mark.parametrize("checked", [29, None])  # None: reserved before any check saw it
def test_a_released_car_states_the_highest_threshold_it_reached_meanwhile_once(db_session, checked):
    item = _car(db_session, _betrieb(db_session).id, days=30, checked=checked)
    reservation_id = _reserve(db_session, item)
    for days in (30, 60, 75):
        _stand(db_session, item, days)
        state_crossed_thresholds(db_session)
    assert _facts(db_session, item) == []

    _release(db_session, item, reservation_id)
    state_crossed_thresholds(db_session)
    state_crossed_thresholds(db_session)

    assert _thresholds_told(db_session, item) == [60]
    assert _facts(db_session, item)[0].payload["daysInStock"] == 75
    assert _checked_days(db_session, item) == 75


def test_a_threshold_told_before_the_reservation_is_not_told_again_after_it(db_session):
    item = _car(db_session, _betrieb(db_session).id, days=30, checked=29)
    state_crossed_thresholds(db_session)
    reservation_id = _reserve(db_session, item)
    _stand(db_session, item, 45)
    state_crossed_thresholds(db_session)

    _release(db_session, item, reservation_id)
    state_crossed_thresholds(db_session)

    assert _thresholds_told(db_session, item) == [30]


def test_a_car_reserved_and_released_between_two_nights_is_told_as_any_other(db_session):
    item = _car(db_session, _betrieb(db_session).id, days=29, checked=28)
    state_crossed_thresholds(db_session)

    _release(db_session, item, _reserve(db_session, item))
    _stand(db_session, item, 30)
    result = state_crossed_thresholds(db_session)

    assert (result.checked, result.stated, result.reserved) == (1, 1, 0)
    assert _thresholds_told(db_session, item) == [30]


def test_a_reserved_car_bought_anew_under_a_later_date_counts_from_that_date(db_session):
    """The storno leaves the reservation. The days behind the car before it say nothing about the
    new purchase, so the check lowers its memory although the car is reserved."""

    item = _car(db_session, _betrieb(db_session).id, days=65, checked=65)
    reservation_id = _reserve(db_session, item)
    item.in_stock_at = None  # stornoed: back in the pipeline, still reserved
    db_session.commit()
    state_crossed_thresholds(db_session)
    assert _checked_days(db_session, item) == 65

    for days in (5, 35):
        _stand(db_session, item, days)
        state_crossed_thresholds(db_session)
        assert _checked_days(db_session, item) == 5
    assert _facts(db_session, item) == []

    _release(db_session, item, reservation_id)
    state_crossed_thresholds(db_session)
    assert _thresholds_told(db_session, item) == [30]
