"""KAN-926 (PRD-Stock FR-I-14, D-A-40; Anto, 2026-12-11, Q1 A): a car that reached one of its
Betrieb's ageing thresholds reaches the Betrieb's managers as an in-app `administration`
notification. Stock's nightly check states the fact (`tests/inventory/test_kan926_ageing_alert.py`);
platform's consumer raises `administration.stock_ageing` for each active manager and nobody else. The
family is switchable: a manager who switched it off gets nothing.
"""

import uuid

import pytest
from sqlalchemy import select

from app.core.outbox_model import OutboxMessage
from app.inventory.services.ageing_alert import AGEING_THRESHOLD_CROSSED_EVENT, state_crossed_thresholds
from app.platform.consumers import handle_stock_ageing_threshold_crossed_message
from app.platform.identity.models.dealership_membership import DealershipMembership
from app.platform.identity.models.notification import (
    Notification,
    NotificationFamily,
    NotificationTiming,
    UserNotificationPreference,
)
from app.platform.identity.models.user import UserStatus
from tests.integration.test_integration_expiry_administration_notification import _user
from tests.inventory.test_kan926_ageing_alert import _betrieb, _car


def _fact(db_session, dealership_id, *, label="VW Golf VIII") -> OutboxMessage:
    """The real producer's fact: a car that has stood 61 days."""

    item = _car(db_session, dealership_id, days=61, checked=59, label=label)
    state_crossed_thresholds(db_session)
    return db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == AGEING_THRESHOLD_CROSSED_EVENT, OutboxMessage.aggregate_id == item.id
        )
    ).one()


def _rows(db_session, message: OutboxMessage) -> list[Notification]:
    return list(db_session.scalars(select(Notification).where(Notification.subject_id == message.aggregate_id)))


def test_each_active_manager_is_told_with_the_car_and_the_days(db_session):
    betrieb, sister = _betrieb(db_session), _betrieb(db_session)
    manager = _user(db_session, betrieb.id, manager=True)
    _user(db_session, betrieb.id, manager=False)  # a colleague, not a manager
    _user(db_session, betrieb.id, manager=True, status=UserStatus.SUSPENDED)
    _user(db_session, sister.id, manager=True)
    member = _user(db_session, sister.id, manager=False)
    db_session.add(DealershipMembership(user_id=member.id, dealership_id=betrieb.id, is_dealer_manager=True))
    db_session.commit()
    message = _fact(db_session, betrieb.id)

    handle_stock_ageing_threshold_crossed_message(db_session, message)
    db_session.commit()

    rows = _rows(db_session, message)
    assert {row.user_id for row in rows} == {manager.id, member.id}
    for row in rows:
        assert row.event_code == "administration.stock_ageing"
        assert row.dealership_id == betrieb.id
        assert (row.subject_type, row.link) == ("stock_item", f"/stock/{message.aggregate_id}")
        assert row.params == {
            "vehicle": "VW Golf VIII", "stockNumber": message.payload["stockNumber"], "days": 61, "threshold": 60,
        }
        assert row.delivered_at is not None  # immediate by default


@pytest.mark.parametrize(("timing", "written"), [(NotificationTiming.OFF, 0), (NotificationTiming.DIGEST, 1)])
def test_a_manager_may_switch_it_off_or_hold_it_for_the_digest(db_session, timing, written):
    """Anto, 2026-12-11: the recipients can switch these notifications off."""

    betrieb = _betrieb(db_session)
    manager = _user(db_session, betrieb.id, manager=True)
    db_session.add(
        UserNotificationPreference(
            user_id=manager.id, family=NotificationFamily.ADMINISTRATION, timing=timing, in_app=True, push=True
        )
    )
    db_session.commit()
    message = _fact(db_session, betrieb.id)

    handle_stock_ageing_threshold_crossed_message(db_session, message)
    db_session.commit()

    rows = _rows(db_session, message)
    assert len(rows) == written
    assert all(row.delivered_at is None for row in rows)


def test_a_long_vehicle_name_is_cut_to_the_parameter_bound(db_session):
    betrieb = _betrieb(db_session)
    _user(db_session, betrieb.id, manager=True)
    message = _fact(db_session, betrieb.id, label="x" * 150)

    handle_stock_ageing_threshold_crossed_message(db_session, message)
    db_session.commit()

    (row,) = _rows(db_session, message)
    assert row.params["vehicle"] == "x" * 63 + "…"


def test_a_fact_naming_no_betrieb_is_refused(db_session):
    message = OutboxMessage(
        id=uuid.uuid4(), event_type=AGEING_THRESHOLD_CROSSED_EVENT, tenant_id=None, producer="inventory",
        aggregate_type="stock_item", aggregate_id=uuid.uuid4(), payload={},
    )
    with pytest.raises(ValueError, match="names no business"):
        handle_stock_ageing_threshold_crossed_message(db_session, message)
