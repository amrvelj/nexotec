"""KAN-950 migration a6d2f9c4b815, run for real on a throwaway Postgres database: the upgrade works
the orders that read `planned` out once with the new rule — no live drop-off or work: `not_planned`;
cancelled before the car came: no status — and leaves every other row as it is; the check takes the
new value and still refuses an unknown one. The downgrade gives all of them `planned` back under the
old check and NOT NULL, and upgrading again reaches the same rows."""

from __future__ import annotations

import datetime as dt
import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.aftersales.models.order_planning import OrderBookingKind, OrderBookingStatus, ServiceOrderBooking
from app.aftersales.models.service_stay import ServiceOrderWorkshopStatus, WorkshopStatus
from app.core.base import utcnow
from tests.aftersales.service_order_support import insert_order
from tests.migration_support import migrated_copy, run_alembic

_BEFORE = "c5e1a7d3f902"  # the aftersales head before KAN-950
_AFTER = "a6d2f9c4b815"

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")

BOOKED, RELEASED = OrderBookingStatus.BOOKED, OrderBookingStatus.RELEASED
DROP_OFF, WORK, PICK_UP = OrderBookingKind.DROP_OFF, OrderBookingKind.WORK, OrderBookingKind.PICK_UP

# name: (status before, cancelled, its bookings, status after)
_CASES: dict[str, tuple[WorkshopStatus, bool, list[tuple[OrderBookingKind, OrderBookingStatus]], str | None]] = {
    "nothing booked": (WorkshopStatus.PLANNED, False, [], "not_planned"),
    "drop-off booked": (WorkshopStatus.PLANNED, False, [(DROP_OFF, BOOKED)], "planned"),
    "work booked": (WorkshopStatus.PLANNED, False, [(WORK, RELEASED), (WORK, BOOKED)], "planned"),
    "pick-up alone": (WorkshopStatus.PLANNED, False, [(PICK_UP, BOOKED)], "not_planned"),
    "all released": (WorkshopStatus.PLANNED, False, [(DROP_OFF, RELEASED), (WORK, RELEASED)], "not_planned"),
    "cancelled, never came": (WorkshopStatus.PLANNED, True, [(DROP_OFF, RELEASED)], None),
    "cancelled, car here": (WorkshopStatus.CAR_HERE, True, [], "car_here"),
    "here without a booking": (WorkshopStatus.CAR_HERE, False, [], "car_here"),
    "handed over": (WorkshopStatus.HANDED_OVER, False, [], "handed_over"),
}


@pytest.fixture
def scratch_url():
    with migrated_copy() as url:  # at the heads (KAN-1017)
        yield url


def _insert(session: Session, name: str) -> uuid.UUID:
    status, _cancelled, bookings, _after = _CASES[name]
    tenant_id, now = uuid.uuid4(), utcnow()
    order_id = insert_order(session, tenant_id=tenant_id, contact_id=uuid.uuid4(), vehicle_id=uuid.uuid4())
    session.add(ServiceOrderWorkshopStatus(tenant_id=tenant_id, service_order_id=order_id, status=status, refreshed_at=now))
    session.add_all(
        ServiceOrderBooking(
            tenant_id=tenant_id, booking_id=uuid.uuid4(), service_order_id=order_id, kind=kind, status=state,
            starts_at=now, ends_at=now + dt.timedelta(hours=1), resources=[], person_count=1, booking_version=1,
        )
        for kind, state in bookings
    )
    session.commit()
    return order_id


def _statuses(engine, orders: dict[str, uuid.UUID]) -> dict[str, str | None]:
    with engine.connect() as conn:
        rows = {row[0]: row[1] for row in conn.execute(
            text("SELECT service_order_id, status FROM service_order_workshop_status")
        )}
    return {name: rows[order_id] for name, order_id in orders.items()}


def test_the_planned_rows_are_worked_out_once_and_a_round_trip_loses_nothing(scratch_url):
    engine = create_engine(scratch_url)
    try:
        # Through today's models at the heads: this revision changes no column they write.
        with Session(engine) as session:
            orders = {name: _insert(session, name) for name in _CASES}
        cancelled = [orders[name] for name, case in _CASES.items() if case[1]]
        with engine.begin() as conn:
            conn.execute(text("UPDATE service_order SET state = 'cancelled' WHERE id = ANY(:ids)"), {"ids": cancelled})
        before = {name: case[0].value for name, case in _CASES.items()}
        after = {name: case[3] for name, case in _CASES.items()}

        run_alembic(scratch_url, "downgrade", f"aftersales@{_BEFORE}").expect_ok()
        assert _statuses(engine, orders) == before
        for refused in ("'not_planned'", "NULL"):
            with engine.begin() as conn, pytest.raises(Exception, match="status"):
                conn.execute(text(f"UPDATE service_order_workshop_status SET status = {refused}"))

        run_alembic(scratch_url, "upgrade", f"aftersales@{_AFTER}").expect_ok()
        assert _statuses(engine, orders) == after
        with engine.begin() as conn, pytest.raises(Exception, match="ck_service_order_workshop_status_status_enum"):
            conn.execute(text("UPDATE service_order_workshop_status SET status = 'parked'"))

        # Down with rows of the new kinds: they read `planned` again, as the previous version knows it.
        run_alembic(scratch_url, "downgrade", f"aftersales@{_BEFORE}").expect_ok()
        assert _statuses(engine, orders) == before
        run_alembic(scratch_url, "upgrade", f"aftersales@{_AFTER}").expect_ok()
        assert _statuses(engine, orders) == after
    finally:
        engine.dispose()
