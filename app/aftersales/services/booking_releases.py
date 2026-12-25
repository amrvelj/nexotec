"""Releasing an order's bookings in the planner (KAN-812, criteria 3 and 4;
section 3.8; decisions 18, 51, 54, 323; ADR-047).

| What happens | What is released |
| --- | --- |
| A job is declined, deleted, or stopped by the customer | its work that has not started; what has started is kept (check 20) |
| The order is cancelled | every booking of the order (check 10) |
| «Nicht erschienen» | every booking of the order (decision 323) |

The release is a write in planning, so it is never part of the order's
transaction (rule 12). It runs in two steps:

1. **Decide** (`decide`), inside the order's own transaction: the bookings to
   release are read from planning (`planning.public.bookings_of_reference`, a
   read) and one `service_order_booking_release` row is written for each —
   the decision commits atomically with the change that caused it, so it is
   never lost.
2. **Carry out** (`carry_out`), after that commit, each on a session of its
   own: the booking is read again for its current version and released
   through `planning.public.release` (its own transaction, an idempotency key
   per row and version); then, in Aftersales' own transaction, the row is
   stamped, the projection takes the released booking and the workshop status
   is worked out again (`workshop_status.apply_bookings`). A booking somebody
   already released in the planner is stamped `already_released`. A failure is
   counted on the row (`attempts`, `last_error`) and logged; nothing is
   undone on the order — the decision stands.

**The advisor is told** (KAN-866): every decision states the fact
`aftersales.service_order_booking_release.decided` in the same transaction
(`_publish_decided`): the order, the cause, the job, who decided, the order's
responsible advisor and the bookings. Platform's consumer tells the advisor
when a decline, a delete or a stop released them, never about their own
change (ADR-172: Aftersales never calls `notify`).

**The daily repair** (`repair_pending`, the job `aftersales.booking_releases`,
registered after `reconciliation.run_all`; ADR-047 addendum) carries out every
row still pending. «Not started» was judged when the decision was taken: a
row is released whatever the clock says since.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import uuid
from collections.abc import Callable, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.order_planning import ReleaseCause, ReleaseOutcome, ServiceOrderBookingRelease
from app.aftersales.models.service_order import ServiceOrder, ServiceOrderJob
from app.aftersales.services import order_bookings, workshop_status
from app.core.base import utcnow
from app.core.errors import ConflictError
from app.core.outbox import OutboxEvent, publish
from app.core.own_session import own_session_factory
from app.planning.public import BookingKind, BookingRecord, BookingStatus, bookings_of_reference, release

logger = logging.getLogger(__name__)

DECIDED_EVENT = "aftersales.service_order_booking_release.decided"
_ENTITY_TYPE = "service_order_booking_release"

SessionFactory = Callable[[], Session]

# A pending row the repair job retries: older than this, so it never races the request
# that decided it.
REPAIR_AFTER = dt.timedelta(minutes=5)
_ERROR_LENGTH = 200


@dataclasses.dataclass
class OrderBookings:
    """The order's bookings, read once for a request that decides for several jobs (KAN-1072:
    the desk declines several at once). The records come from `planning.public`; which of them
    already carry a pending release is read on the first decision that needs it, for all of
    them at once. Current for the request: nothing is released in the planner before its
    commit (`carry_out`), and a job's work bookings are its own, so one job's decisions never
    touch another's."""

    records: list[BookingRecord]
    _pending: set[uuid.UUID] | None = None

    def pending(self, db: Session) -> set[uuid.UUID]:
        if self._pending is None:
            booked = [record.id for record in self.records if record.status is BookingStatus.BOOKED]
            self._pending = _pending_among(db, booked)
        return self._pending


def read_bookings(db: Session, *, order: ServiceOrder) -> OrderBookings:
    """The order's bookings for `decide` and `kept_started`, read once (KAN-1072)."""

    return OrderBookings(records=bookings_of_reference(db, dealership_id=order.tenant_id, reference_id=order.id))


def _pending_among(db: Session, booking_ids: Sequence[uuid.UUID]) -> set[uuid.UUID]:
    if not booking_ids:
        return set()
    return set(
        db.scalars(
            select(ServiceOrderBookingRelease.booking_id).where(
                ServiceOrderBookingRelease.booking_id.in_(list(booking_ids)),
                ServiceOrderBookingRelease.released_at.is_(None),
            )
        )
    )


def decide(
    db: Session,
    *,
    order: ServiceOrder,
    cause: ReleaseCause,
    actor_id: uuid.UUID | None,
    job_id: uuid.UUID | None = None,
    not_started_only: bool,
    bookings: OrderBookings | None = None,
) -> list[ServiceOrderBookingRelease]:
    """Writes the release decisions of one change of the order, in its
    transaction (the caller commits). With `job_id`, the job's work only; with
    `not_started_only`, a booking that has begun is kept. `bookings`: the order's
    bookings when the caller read them for the whole request (`read_bookings`);
    else read here. Returns the rows."""

    now = utcnow()
    records = bookings.records if bookings is not None else bookings_of_reference(
        db, dealership_id=order.tenant_id, reference_id=order.id
    )
    targets = [
        record
        for record in records
        if record.status is BookingStatus.BOOKED
        and (job_id is None or (record.kind is BookingKind.WORK and record.job is not None and record.job.id == job_id))
        and (not not_started_only or record.starts_at > now)
    ]
    if not targets:
        return []
    pending = bookings.pending(db) if bookings is not None else _pending_among(db, [record.id for record in targets])
    rows = []
    for record in targets:
        if record.id in pending:
            continue
        row = ServiceOrderBookingRelease(
            tenant_id=order.tenant_id,
            service_order_id=order.id,
            job_id=record.job.id if record.job else None,
            booking_id=record.id,
            cause=cause,
            requested_at=now,
            requested_by=actor_id,
            attempts=0,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(row)
        rows.append(row)
    db.flush()
    if rows:
        _publish_decided(db, order=order, cause=cause, actor_id=actor_id, job_id=job_id, rows=rows)
    return rows


def _publish_decided(
    db: Session,
    *,
    order: ServiceOrder,
    cause: ReleaseCause,
    actor_id: uuid.UUID | None,
    job_id: uuid.UUID | None,
    rows: list[ServiceOrderBookingRelease],
) -> None:
    """KAN-866: the fact of one change's release decisions, in the change's own
    transaction. Its entity is the release decision (`service_order_booking_release`,
    one payload shape, ADR-202): the envelope names the change's first decision by
    its own id, the payload every decision of the change and the order they belong
    to (ADR-239). The advisor is the order's at the moment of the decision."""

    job = db.get(ServiceOrderJob, job_id) if job_id is not None else None
    publish(
        db,
        OutboxEvent(
            event_type=DECIDED_EVENT,
            tenant_id=order.tenant_id,
            producer="aftersales",
            aggregate_type=_ENTITY_TYPE,
            aggregate_id=rows[0].id,
            payload={
                "releaseIds": [str(row.id) for row in rows],
                "serviceOrderId": str(order.id),
                "orderNumber": order.order_number,
                "cause": cause.value,
                "jobId": str(job_id) if job_id is not None else None,
                "jobName": job.name if job is not None else None,
                # KAN-1121: n of «Ergänzung n» beside the plain name, null on any other job (ADR-345).
                "jobAdditionNumber": job.addition_number if job is not None else None,
                "decidedBy": str(actor_id) if actor_id is not None else None,
                "advisorUserId": str(order.advisor_user_id) if order.advisor_user_id is not None else None,
                "bookingIds": [str(row.booking_id) for row in rows],
            },
        ),
    )


def kept_started(
    db: Session, *, order: ServiceOrder, job_id: uuid.UUID, bookings: OrderBookings | None = None
) -> list[BookingRecord]:
    """The job's work that has begun and stays booked (check 20) — what the
    history names as kept. `bookings`: as for `decide`."""

    now = utcnow()
    records = bookings.records if bookings is not None else bookings_of_reference(
        db, dealership_id=order.tenant_id, reference_id=order.id
    )
    return [
        record
        for record in records
        if record.kind is BookingKind.WORK and record.job is not None and record.job.id == job_id
        and record.starts_at <= now
    ]


def _current(session: Session, *, tenant_id: uuid.UUID, order_id: uuid.UUID, booking_id: uuid.UUID) -> BookingRecord | None:
    for record in bookings_of_reference(session, dealership_id=tenant_id, reference_id=order_id, include_released=True):
        if record.id == booking_id:
            return record
    return None


def _stamp(
    session: Session, *, row_id: uuid.UUID, outcome: ReleaseOutcome | None, record: BookingRecord | None, error: str | None
) -> None:
    """Aftersales' own transaction after planning's: the order's row, then the release row."""

    row = session.get(ServiceOrderBookingRelease, row_id)
    if row is None:
        return
    order = session.scalar(select(ServiceOrder).where(ServiceOrder.id == row.service_order_id).with_for_update())
    row = session.scalar(
        select(ServiceOrderBookingRelease)
        .where(ServiceOrderBookingRelease.id == row_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None or order is None or row.released_at is not None:
        session.rollback()
        return
    row.attempts += 1
    if outcome is not None:
        row.released_at = utcnow()
        row.outcome = outcome
        row.last_error = None
    else:
        row.last_error = (error or "failed")[:_ERROR_LENGTH]
    if record is not None:
        workshop_status.apply_bookings(session, order, [order_bookings.state_of_record(record)])
    session.commit()


def _carry_out_one(session: Session, row_id: uuid.UUID) -> bool:
    row = session.get(ServiceOrderBookingRelease, row_id)
    if row is None or row.released_at is not None:
        session.rollback()
        return True
    tenant_id, order_id, booking_id, actor_id = row.tenant_id, row.service_order_id, row.booking_id, row.requested_by
    session.rollback()
    for attempt in range(2):
        record = _current(session, tenant_id=tenant_id, order_id=order_id, booking_id=booking_id)
        session.rollback()
        if record is None:
            _stamp(session, row_id=row_id, outcome=None, record=None, error="booking not found in the planner")
            return False
        if record.status is BookingStatus.RELEASED:
            _stamp(session, row_id=row_id, outcome=ReleaseOutcome.ALREADY_RELEASED, record=record, error=None)
            return True
        try:
            released = release(
                session,
                dealership_id=tenant_id,
                actor_id=actor_id,
                booking_id=booking_id,
                expected_version=record.version,
                idempotency_key=f"aftersales.release:{row_id}:v{record.version}",
            )
        except ConflictError:
            # A change in the planner between the read and the release (a stale version, or
            # somebody released it): read it again, once.
            session.rollback()
            if attempt == 0:
                continue
            raise
        _stamp(session, row_id=row_id, outcome=ReleaseOutcome.RELEASED, record=released, error=None)
        return True
    return False


def carry_out(session_factory: SessionFactory, row_ids: Sequence[uuid.UUID]) -> int:
    """Releases each decided booking, each on a session of its own (ADR-047).
    Never raises: a failure is counted on its row for the repair job. Returns
    how many were released (or found released)."""

    done = 0
    for row_id in row_ids:
        session = session_factory()
        try:
            if _carry_out_one(session, row_id):
                done += 1
        except Exception as exc:  # noqa: BLE001 — the decision stands; the repair job retries it
            session.rollback()
            logger.warning(
                "aftersales_booking_release_failed",
                extra={"releaseId": str(row_id), "error": type(exc).__name__},
            )
            try:
                _stamp(session, row_id=row_id, outcome=None, record=None, error=f"{type(exc).__name__}: {exc}")
            except Exception:  # noqa: BLE001 — counting the failure must not hide the first one
                session.rollback()
        finally:
            session.close()
    return done


def repair_pending(session_factory: SessionFactory) -> tuple[int, int]:
    """The daily repair (`aftersales.booking_releases`): carries out every
    decision still pending after `REPAIR_AFTER`. Returns (released, pending
    before)."""

    session = session_factory()
    try:
        cutoff = utcnow() - REPAIR_AFTER
        ids = list(
            session.scalars(
                select(ServiceOrderBookingRelease.id)
                .where(ServiceOrderBookingRelease.released_at.is_(None), ServiceOrderBookingRelease.requested_at < cutoff)
                .order_by(ServiceOrderBookingRelease.requested_at, ServiceOrderBookingRelease.id)
            )
        )
    finally:
        session.close()
    return carry_out(session_factory, ids), len(ids)


def run_daily_repair(db: Session) -> None:
    """The daily job `aftersales.booking_releases` (ADR-047 addendum): each
    pending release on a session of its own, bound where the scheduler's is."""

    factory = own_session_factory(db)
    released, pending = repair_pending(factory)
    log = logger.error if released < pending else logger.info
    log(
        "aftersales.booking_releases: released=%d pending_before=%d",
        released,
        pending,
        extra={"released": released, "pendingBefore": pending},
    )
