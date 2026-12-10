"""Booking work from the order (KAN-812, criterion 1; section 3.8; decisions
17, 19; ADR-047): PL3's «Einplanen».

Work is booked for one job of the order, on one workplace with the people the
advisor picks, from, to — **with the order's car as part of the booking**
(decision 17): the car comes from the order, never from the request, so
planning refuses the same car at two workplaces at one time (check 16).
Planning judges the booking with its own rules (AS1-05): a refusal (409) and
the warnings (422 — outside working hours, before the drop-off, after the
pick-up, a blocked resource) reach the caller unchanged and are overruled by
sending back exactly the warnings shown.

Planning first, on a session of its own (rule 12); then the order, in its own
transaction: the projection takes the booking and the history its row; the
order's version moves. Should the order's write fail, the booking is released
again (the compensating action).

Refused: a frozen order; a job that is declined or stopped (its work is not
planned any more, decision 18, decision 54).
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from collections.abc import Callable, Sequence

from sqlalchemy.orm import Session

from app.aftersales.models.service_order import JobAnswerState, ServiceOrder, ServiceOrderJob
from app.aftersales.services import appointment, order_bookings
from app.aftersales.services.service_order import live_planner_car_id, record_order_change, refuse_frozen
from app.core.errors import ConflictError, UnprocessableEntityError
from app.planning.public import (
    BookingKind,
    BookingOutcome,
    BookingStatus,
    ConfirmedWarning,
    LabelledId,
    LabelledJob,
    book,
    release,
)

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], Session]


def refuse_unbookable(job: ServiceOrderJob) -> None:
    if job.answer_state is JobAnswerState.DECLINED or job.stopped_at is not None:
        raise ConflictError(
            f"Job «{job.name}» is declined or stopped, so no work is planned for it.",
            details={"reason": "service_order_job_not_bookable", "jobId": str(job.id)},
        )


def book_work(
    db: Session,
    *,
    order: ServiceOrder,
    job: ServiceOrderJob,
    workplace_id: uuid.UUID,
    person_ids: Sequence[uuid.UUID],
    starts_at: dt.datetime,
    ends_at: dt.datetime,
    confirmed_warnings: Sequence[ConfirmedWarning],
    actor_id: uuid.UUID,
    session_factory: SessionFactory,
) -> None:
    """Books work on `job` with the order's car (decision 17). The caller holds
    the order's row (If-Match checked). Commits."""

    refuse_frozen(order)
    refuse_unbookable(job)
    people = list(dict.fromkeys(person_ids))
    if starts_at.tzinfo is None or ends_at.tzinfo is None:
        raise UnprocessableEntityError(
            "A booking's times are instants with a time zone.", details={"reason": "planning_interval_invalid"}
        )
    starts_at, ends_at = starts_at.astimezone(dt.UTC), ends_at.astimezone(dt.UTC)
    body = {
        "jobId": str(job.id),
        "workplaceId": str(workplace_id),
        "personIds": [str(p) for p in people],
        "startsAt": starts_at.isoformat(),
        "endsAt": ends_at.isoformat(),
        "confirmedWarnings": sorted(
            [w.code.value, str(w.resource_id or ""), str(w.against_booking_id or "")] for w in confirmed_warnings
        ),
    }
    intent = appointment.intent_of(order, body)
    car_id = live_planner_car_id(db, order)  # KAN-972: never a merged record
    def call(idempotency_key: str) -> BookingOutcome:
        planning_session = session_factory()
        try:
            return book(
                planning_session,
                dealership_id=order.tenant_id,
                actor_id=actor_id,
                kind=BookingKind.WORK,
                starts_at=starts_at,
                ends_at=ends_at,
                resource_ids=[workplace_id, *people],
                reference=appointment.reference_of(order),
                job=LabelledJob(id=job.id, label=job.name, addition_number=job.addition_number),
                vehicle=LabelledId(id=car_id, label=order.vehicle_label),
                confirmed_warnings=confirmed_warnings,
                idempotency_key=idempotency_key,
            )
        finally:
            planning_session.close()

    outcome = call(f"aftersales.work_booking:{intent}")
    if outcome.booking.status is not BookingStatus.BOOKED:
        # A replay of an attempt whose order write failed and was compensated (released):
        # the order's version did not move, so the key is the same — book again, on a key of its own.
        outcome = call(f"aftersales.work_booking.again:{intent}:{uuid.uuid4().hex}")

    def compensate() -> None:
        """Releases the booking again (the compensating action). Never raises."""

        compensation = session_factory()
        try:
            release(
                compensation,
                dealership_id=order.tenant_id,
                actor_id=actor_id,
                booking_id=outcome.booking.id,
                expected_version=outcome.booking.version,
                idempotency_key=f"aftersales.work_booking.compensate:{outcome.booking.id}:v{outcome.booking.version}",
            )
        except Exception as exc:  # noqa: BLE001 — logged; reconciliation reports the leftover
            compensation.rollback()
            logger.error(
                "service_order_work_booking_compensation_failed",
                extra={"serviceOrderId": str(order.id), "bookingId": str(outcome.booking.id), "error": type(exc).__name__},
            )
        finally:
            compensation.close()

    # The order's write runs in a savepoint: should it fail, the booking is released while the
    # order's row lock is still held (KAN-812 review).
    try:
        with db.begin_nested():
            order_bookings.apply_records(db, order, [outcome.booking])
            record_order_change(
                db,
                order,
                action="service_order_work_booked",
                actor_id=actor_id,
                after={
                    "jobId": str(job.id),
                    "job": job.name,
                    "bookingId": str(outcome.booking.id),
                    "startsAt": outcome.booking.starts_at.isoformat(),
                    "endsAt": outcome.booking.ends_at.isoformat(),
                    "resources": [r.label for r in outcome.booking.resources],
                    "overruledWarnings": sorted({w.code.value for w in outcome.booking.overruled_warnings}),
                },
            )
    except BaseException:
        compensate()
        db.rollback()
        raise
    try:
        db.commit()
    except BaseException:
        db.rollback()
        compensate()
        raise
