"""The planner follows a technician's start (KAN-814 part 2c; decision 43; Anto's
answers of 2026-11-28 and 2026-11-29; ADR-243).

A start of the clock is a fact of the workshop; the planner is told of it so
that his booking of today moves to the real start, or he is put into the plan
(`planning.public.follow_work_start`, which never refuses). The planner is
another context, so the call is never part of the clock's transaction (rule
12). It runs in two steps, as the releases do (`booking_releases`):

1. **Decide** (`decide`), inside the clock's own transaction: on the person's
   **first clock of the job that Europe/Zurich day** (Anto, 2026-11-29: coming
   back to the job later changes nothing in the planner) one
   `service_order_work_follow` row is written, freezing the start and the
   offered time left and the order's car — so a retry sends the planner the
   same body under the same key.
2. **Carry out** (`carry_out`), after the clock's commit, each on a session of
   its own, after the phone has its answer (the route hands it to a
   background task): the planner's answer is stamped on the row in
   Aftersales' own transaction, and the order's projection takes the bookings
   it names. A failure is counted on the row (`attempts`, `last_error`) and
   logged; the clock runs on — the phone never waits on the planner.

**The offered time left** is the job's labour time as offered (every labour
position's time, in hours whatever unit it was typed in; fixed-price labour
typed without a time offers none) less the time clocked on the job so far,
never below nothing; the planner makes an entry at least one grid step long.

**The daily repair** (`repair_pending`, the job `aftersales.work_follows`,
registered after `reconciliation.run_all`; ADR-047 addendum) carries out every
row still pending.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import uuid
from collections.abc import Callable, Sequence
from fractions import Fraction

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.order_planning import ServiceOrderWorkFollow, WorkFollowResult
from app.aftersales.models.service_clock import ServiceOrderClock
from app.aftersales.models.service_order import PositionKind, ServiceOrder, ServiceOrderJob, ServiceOrderPosition
from app.aftersales.services import order_bookings
from app.aftersales.services.appointment import reference_of
from app.aftersales.services.order_money import position_hours
from app.aftersales.services.service_order import live_planner_car_id
from app.core.base import utcnow
from app.core.own_session import own_session_factory
from app.core.relative_dates import session_zone
from app.planning.public import BookingRecord, LabelledId, LabelledJob, WorkStartOutcome, follow_work_start

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], Session]

# A pending row the repair job retries: older than this, so it never races the request
# that decided it.
REPAIR_AFTER = dt.timedelta(minutes=5)
_ERROR_LENGTH = 200
_LABOUR = (PositionKind.LABOUR_FIXED, PositionKind.LABOUR_TIME)


def _local_day(instant: dt.datetime) -> dt.date:
    return instant.astimezone(session_zone()).date()


def is_first_of_day(db: Session, *, clock: ServiceOrderClock) -> bool:
    """Whether `clock` is the person's first on its job that Europe/Zurich day (Anto,
    2026-11-29: only the first start of a job that day moves the booking)."""

    day = _local_day(clock.started_at)
    zone = session_zone()
    day_start = dt.datetime.combine(day, dt.time(0), tzinfo=zone).astimezone(dt.UTC)
    earlier = db.scalar(
        select(ServiceOrderClock.id)
        .where(
            ServiceOrderClock.tenant_id == clock.tenant_id,
            ServiceOrderClock.job_id == clock.job_id,
            ServiceOrderClock.user_id == clock.user_id,
            ServiceOrderClock.id != clock.id,
            ServiceOrderClock.started_at >= day_start,
            ServiceOrderClock.started_at <= clock.started_at,
        )
        .limit(1)
    )
    return earlier is None


def offered_minutes_left(db: Session, *, job: ServiceOrderJob, at: dt.datetime) -> int:
    """The job's offered labour time less the time clocked on it up to `at`, in whole
    minutes rounded up, never below nought (decision 43)."""

    positions = db.scalars(
        select(ServiceOrderPosition).where(
            ServiceOrderPosition.job_id == job.id, ServiceOrderPosition.kind.in_(_LABOUR)
        )
    ).all()
    offered = sum((hours for p in positions if (hours := position_hours(p)) is not None), Fraction(0)) * 60
    clocks = db.scalars(select(ServiceOrderClock).where(ServiceOrderClock.job_id == job.id)).all()
    clocked = sum(
        (
            Fraction(int(((c.stopped_at or at) - c.started_at).total_seconds()), 60)
            for c in clocks
            if c.started_at < at
        ),
        Fraction(0),
    )
    return max(0, math.ceil(offered - clocked))


def decide(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, clock: ServiceOrderClock
) -> ServiceOrderWorkFollow | None:
    """Writes the planner's follow of `clock`, in the clock's transaction (the caller
    commits), when it is the person's first clock of the job that day; else None."""

    if not is_first_of_day(db, clock=clock):
        return None
    # A clock never starts on a car without its VIN (`service_order_vin_missing`, KAN-862).
    assert order.vehicle_id is not None, "a clock runs only on a car with its record"
    row = ServiceOrderWorkFollow(
        tenant_id=order.tenant_id,
        service_order_id=order.id,
        job_id=job.id,
        clock_id=clock.id,
        user_id=clock.user_id,
        vehicle_id=live_planner_car_id(db, order),  # KAN-972: never a merged record
        started_at=clock.started_at,
        offered_minutes_left=offered_minutes_left(db, job=job, at=clock.started_at),
        requested_at=utcnow(),
        attempts=0,
        created_by=clock.user_id,
        updated_by=clock.user_id,
    )
    db.add(row)
    db.flush()
    return row


def _project(session: Session, order: ServiceOrder, records: Sequence[BookingRecord | None]) -> None:
    for record in records:
        if record is None:
            continue
        state = order_bookings.state_of_record(record)
        if state is not None and state.order_id == order.id:
            order_bookings.apply(session, order, state)


def _stamp(
    session: Session, *, row_id: uuid.UUID, outcome: WorkStartOutcome | None, error: str | None
) -> None:
    """Aftersales' own transaction after the planner's: the order's row, then the follow's."""

    row = session.get(ServiceOrderWorkFollow, row_id)
    if row is None:
        return
    order = session.scalar(select(ServiceOrder).where(ServiceOrder.id == row.service_order_id).with_for_update())
    row = session.scalar(
        select(ServiceOrderWorkFollow)
        .where(ServiceOrderWorkFollow.id == row_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None or order is None or row.followed_at is not None:
        session.rollback()
        return
    row.attempts += 1
    if outcome is not None:
        row.followed_at = utcnow()
        row.result = WorkFollowResult(outcome.result.value)
        row.not_planned_because = outcome.not_planned_because.value if outcome.not_planned_because else None
        row.booking_id = outcome.booking.id if outcome.booking is not None else None
        row.last_error = None
        _project(session, order, [outcome.booking, outcome.left, *outcome.marked_for_replanning])
    else:
        row.last_error = (error or "failed")[:_ERROR_LENGTH]
    session.commit()


def _carry_out_one(session: Session, row_id: uuid.UUID) -> bool:
    row = session.get(ServiceOrderWorkFollow, row_id)
    if row is None or row.followed_at is not None:
        session.rollback()
        return True
    order = session.get(ServiceOrder, row.service_order_id)
    job = session.get(ServiceOrderJob, row.job_id)
    assert order is not None and job is not None, "a follow names its order and job"
    tenant_id, user_id, started_at, minutes = row.tenant_id, row.user_id, row.started_at, row.offered_minutes_left
    reference = reference_of(order)
    job_ref = LabelledJob(id=job.id, label=job.name, addition_number=job.addition_number)
    # The car as decided (the label is the order's as it stands: it is not part of the key's body).
    vehicle = LabelledId(id=row.vehicle_id, label=order.vehicle_label)
    session.rollback()
    outcome = follow_work_start(
        session,
        dealership_id=tenant_id,
        user_id=user_id,
        reference=reference,
        job=job_ref,
        vehicle=vehicle,
        started_at=started_at,
        offered_minutes_left=minutes,
        idempotency_key=f"aftersales.work_follow:{row_id}",
    )
    _stamp(session, row_id=row_id, outcome=outcome, error=None)
    return True


def carry_out(session_factory: SessionFactory, row_ids: Sequence[uuid.UUID]) -> int:
    """Tells the planner of each start, each on a session of its own (ADR-047). Never
    raises: a failure is counted on its row for the repair job. Returns how many the
    planner answered."""

    done = 0
    for row_id in row_ids:
        session = session_factory()
        try:
            if _carry_out_one(session, row_id):
                done += 1
        except Exception as exc:  # noqa: BLE001 — the clock runs on; the repair job retries it
            session.rollback()
            logger.warning(
                "aftersales_work_follow_failed",
                extra={"workFollowId": str(row_id), "error": type(exc).__name__},
            )
            try:
                _stamp(session, row_id=row_id, outcome=None, error=f"{type(exc).__name__}: {exc}")
            except Exception:  # noqa: BLE001 — counting the failure must not hide the first one
                session.rollback()
        finally:
            session.close()
    return done


def repair_pending(session_factory: SessionFactory) -> tuple[int, int]:
    """The daily repair (`aftersales.work_follows`): carries out every follow still
    pending after `REPAIR_AFTER`. Returns (followed, pending before)."""

    session = session_factory()
    try:
        cutoff = utcnow() - REPAIR_AFTER
        ids = list(
            session.scalars(
                select(ServiceOrderWorkFollow.id)
                .where(ServiceOrderWorkFollow.followed_at.is_(None), ServiceOrderWorkFollow.requested_at < cutoff)
                .order_by(ServiceOrderWorkFollow.requested_at, ServiceOrderWorkFollow.id)
            )
        )
    finally:
        session.close()
    return carry_out(session_factory, ids), len(ids)


def run_daily_repair(db: Session) -> None:
    """The daily job `aftersales.work_follows` (ADR-047 addendum): each pending follow
    on a session of its own, bound where the scheduler's is."""

    factory = own_session_factory(db)
    followed, pending = repair_pending(factory)
    log = logger.error if followed < pending else logger.info
    log(
        "aftersales.work_follows: followed=%d pending_before=%d",
        followed,
        pending,
        extra={"followed": followed, "pendingBefore": pending},
    )
