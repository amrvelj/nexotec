"""Correcting a clock (KAN-814 part 3; section 3.5; decision 81; checks 30, 31, 42).

| Who | What | Refused when |
| --- | --- | --- |
| The technician, on his phone | His own stopped clock of today; a reason when the time gets longer | Another day; an overlap with another clock of his; a time in the future; an end before the start; the order is frozen; a start before the car was received |
| The desk (`aftersales`, the manager) | Any stopped clock of the order, always with a reason | The same refusals but «another day» |

A correction is a record of its own, `service_order_clock_correction`, append-only:
the times it replaced, the new ones, the reason, who (the name as it stood) and
when, and whether the desk made it — the old value, the name and the time stay
(check 31). The clock itself takes the new times. A running clock is not corrected:
it is stopped first.

**Two clocks of one person never overlap** (check 31): the correction takes the
person's advisory lock (`clocks.lock_person`, the lock his start and stop take),
then the order's row, then the clock FOR UPDATE, and only then reads his other
clocks — so no start and no other correction of his slips between the check and
the write.

«A start before the car was received» is the desk's refusal in table 3.5; the
person's correction is refused the same way, as a clock never starts before the
car is here (check 26) — a technical reading recorded in ADR-243.

Like a start or a stop, a correction does not move the order's version (a clock
is its own record, `clocks`) and takes no If-Match; instead it names the times
the screen showed and is refused when the clock was corrected meanwhile
(`service_order_clock_changed`). The order's history gets an audit row
(`service_order_clock_corrected`), as a no-show's end does without a version
step; the workshop status is worked out again. Decision 81's
«the choice of the time to bill opens again» has nothing to open yet: that choice
comes with a later ticket of the slice. **The person is told** (KAN-814 part 3b):
every correction states `aftersales.service_order_clock.corrected` in its
own transaction; platform tells the person whose clock it was when somebody else
corrected it (ADR-172).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.aftersales.models.service_clock import ClockStopCause, ServiceOrderClock, ServiceOrderClockCorrection
from app.aftersales.models.service_order import JobAnswerState, ServiceOrder, ServiceOrderJob, ServiceOrderPosition
from app.aftersales.services import billing, clocks, workshop_status
from app.aftersales.services.answers import refuse_stopped
from app.aftersales.services.service_order import ENTITY_TYPE, PRODUCER, refuse_frozen
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.outbox import OutboxEvent, publish
from app.core.relative_dates import session_zone
from app.planning.public import person_of_user
from app.platform.public import get_active_user_acting_in

# KAN-814 part 3b (decision 81): a clock was corrected — the person is told when somebody else did it.
CORRECTED_EVENT = "aftersales.service_order_clock.corrected"
# KAN-1005 (ruling 211, check 51): the desk added worked time for a person — he is told.
ADDED_EVENT = "aftersales.service_order_clock.added"
CLOCK_ENTITY_TYPE = "service_order_clock"


@dataclass(frozen=True)
class NewTimes:
    # The times the screen showed: a clock corrected meanwhile is refused.
    expected_started_at: dt.datetime
    expected_stopped_at: dt.datetime
    started_at: dt.datetime
    stopped_at: dt.datetime
    reason: str | None

    @classmethod
    def of(
        cls,
        *,
        expected_started_at: dt.datetime,
        expected_stopped_at: dt.datetime,
        started_at: dt.datetime,
        stopped_at: dt.datetime,
        reason: str | None,
    ) -> NewTimes:
        return cls(
            expected_started_at=expected_started_at.astimezone(dt.UTC),
            expected_stopped_at=expected_stopped_at.astimezone(dt.UTC),
            started_at=started_at.astimezone(dt.UTC),
            stopped_at=stopped_at.astimezone(dt.UTC),
            reason=_reason(reason),
        )


def _local_day(instant: dt.datetime) -> dt.date:
    return instant.astimezone(session_zone()).date()


def _ms(instant: dt.datetime) -> dt.datetime:
    """To the millisecond: a stored time keeps microseconds, a browser's `Date` only
    milliseconds — the times the screen showed are compared at what it can send back."""

    return instant.replace(microsecond=instant.microsecond // 1000 * 1000)


def _reason(reason: str | None) -> str | None:
    cleaned = (reason or "").strip()
    return cleaned or None


def _refuse_times(new: NewTimes, *, now: dt.datetime) -> None:
    if new.stopped_at <= new.started_at:
        raise UnprocessableEntityError(
            "The end must lie after the start.", details={"reason": "service_order_clock_end_before_start"}
        )
    if new.stopped_at > now:
        raise UnprocessableEntityError(
            "A clock cannot end in the future.", details={"reason": "service_order_clock_in_future"}
        )


def _refuse_before_arrival(db: Session, order: ServiceOrder, started_at: dt.datetime) -> None:
    """The start lies within one of the car's stays for this order (check 26: no work before
    the car is received)."""

    for stay in workshop_status.stays_of(db, order.id):
        if stay.arrived_at <= started_at and (stay.departed_at is None or started_at < stay.departed_at):
            return
    raise ConflictError(
        "The car was not received at that time; a clock cannot start before it was.",
        details={"reason": "service_order_clock_before_arrival"},
    )


def _refuse_outside_a_stay(db: Session, order: ServiceOrder, new: NewTimes) -> None:
    """An added clock lies within one of the car's stays for this order, its end included: no work
    before the car was received (check 26) nor after it left."""

    for stay in workshop_status.stays_of(db, order.id):
        if stay.arrived_at <= new.started_at and (stay.departed_at is None or new.stopped_at <= stay.departed_at):
            return
    raise ConflictError(
        "The car was not here for all of that time; worked time lies between its arrival and its departure.",
        details={"reason": "service_order_clock_outside_stay"},
    )


def _refuse_overlap(db: Session, clock: ServiceOrderClock, new: NewTimes) -> None:
    """Check 31: two clocks of one person never overlap — a running one has no end yet."""

    _refuse_overlap_of(
        db, tenant_id=clock.tenant_id, user_id=clock.user_id, user_label=clock.user_label, new=new,
        except_clock_id=clock.id,
    )


def _refuse_overlap_of(
    db: Session, *, tenant_id: uuid.UUID, user_id: uuid.UUID, user_label: str, new: NewTimes,
    except_clock_id: uuid.UUID | None,
) -> None:
    query = select(ServiceOrderClock).where(
        ServiceOrderClock.tenant_id == tenant_id,
        ServiceOrderClock.user_id == user_id,
        ServiceOrderClock.started_at < new.stopped_at,
        or_(ServiceOrderClock.stopped_at.is_(None), ServiceOrderClock.stopped_at > new.started_at),
    )
    if except_clock_id is not None:
        query = query.where(ServiceOrderClock.id != except_clock_id)
    other = db.scalar(query.order_by(ServiceOrderClock.started_at).limit(1))
    if other is None:
        return
    number = db.scalar(select(ServiceOrder.order_number).where(ServiceOrder.id == other.service_order_id))
    raise ConflictError(
        f"These times overlap another clock of {user_label} on order {number}.",
        details={
            "reason": "service_order_clock_overlap",
            "clockId": str(other.id),
            "orderNumber": number,
            "startedAt": other.started_at.isoformat(),
            "stoppedAt": other.stopped_at.isoformat() if other.stopped_at else None,
        },
    )


def _locked_clock(db: Session, *, tenant_id: uuid.UUID, clock: ServiceOrderClock) -> tuple[ServiceOrderClock, ServiceOrder]:
    """The person's lock, the order's row, then the clock — the order of `clocks.start`."""

    clocks.lock_person(db, tenant_id=tenant_id, user_id=clock.user_id)
    order = clocks.lock_order(db, tenant_id=tenant_id, order_id=clock.service_order_id)
    db.refresh(clock, with_for_update=True)
    return clock, order


def _correct(
    db: Session,
    *,
    clock: ServiceOrderClock,
    order: ServiceOrder,
    new: NewTimes,
    actor_id: uuid.UUID,
    actor_label: str,
    by_desk: bool,
    now: dt.datetime,
) -> ServiceOrderClockCorrection:
    if clock.stopped_at is None:
        raise ConflictError(
            "A running clock is not corrected; stop it first.", details={"reason": "service_order_clock_running"}
        )
    if (_ms(new.expected_started_at), _ms(new.expected_stopped_at)) != (_ms(clock.started_at), _ms(clock.stopped_at)):
        raise ConflictError(
            "This clock was changed meanwhile; read it again.",
            details={
                "reason": "service_order_clock_changed",
                "startedAt": clock.started_at.isoformat(),
                "stoppedAt": clock.stopped_at.isoformat(),
            },
        )
    refuse_frozen(order)
    _refuse_times(new, now=now)
    if (_ms(new.started_at), _ms(new.stopped_at)) == (_ms(clock.started_at), _ms(clock.stopped_at)):
        raise UnprocessableEntityError(
            "These are the clock's times already.", details={"reason": "service_order_clock_unchanged"}
        )
    longer = (_ms(new.stopped_at) - _ms(new.started_at)) > (_ms(clock.stopped_at) - _ms(clock.started_at))
    if new.reason is None and (by_desk or longer):
        raise UnprocessableEntityError(
            "Say why the time is corrected." if by_desk else "Say why the time gets longer.",
            details={"reason": "service_order_clock_reason_required"},
        )
    _refuse_before_arrival(db, order, new.started_at)
    _refuse_overlap(db, clock, new)
    correction = ServiceOrderClockCorrection(
        tenant_id=clock.tenant_id,
        clock_id=clock.id,
        service_order_id=order.id,
        old_started_at=clock.started_at,
        old_stopped_at=clock.stopped_at,
        new_started_at=new.started_at,
        new_stopped_at=new.stopped_at,
        reason=new.reason,
        by_desk=by_desk,
        corrected_by=actor_id,
        corrected_by_label=actor_label[:200],
        corrected_at=now,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(correction)
    db.flush()
    # Decision 81 (KAN-816): the correction reopens the choice of the position's time to bill.
    reopened = billing.reopen_after_correction(db, position_id=clock.position_id)
    # The order's history (D3) names it; like a no-show's end, without moving the version.
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=order.id,
        tenant_id=order.tenant_id,
        action="service_order_clock_corrected",
        actor_id=actor_id,
        before={"clockId": str(clock.id), "person": clock.user_label,
                "startedAt": clock.started_at.isoformat(), "stoppedAt": clock.stopped_at.isoformat()},
        after={"clockId": str(clock.id), "person": clock.user_label, "correctionId": str(correction.id),
               "startedAt": new.started_at.isoformat(), "stoppedAt": new.stopped_at.isoformat(),
               "reason": new.reason, "byDesk": by_desk, "timeToBillReopened": reopened},
    )
    _publish_corrected(db, order=order, clock=clock, correction=correction)
    clock.started_at, clock.stopped_at = new.started_at, new.stopped_at
    clock.updated_by = actor_id
    workshop_status.refresh(db, order)
    db.commit()
    return correction


def _publish_corrected(
    db: Session, *, order: ServiceOrder, clock: ServiceOrderClock, correction: ServiceOrderClockCorrection
) -> None:
    """Decision 81: «the person is told» of the desk's correction. Every correction is a fact,
    stated in its own transaction; platform's consumer tells the person whose clock it was when
    somebody else corrected it (`assignment.workshop_clock_corrected`, ADR-172). Aftersales never
    calls `notify` (ADR-047)."""

    job = db.get(ServiceOrderJob, clock.job_id)
    position = db.get(ServiceOrderPosition, clock.position_id)
    assert job is not None and position is not None  # foreign keys
    publish(
        db,
        OutboxEvent(
            event_type=CORRECTED_EVENT,
            tenant_id=order.tenant_id,
            producer=PRODUCER,
            # The clock is the entity of this fact (ADR-202: one payload shape per entity).
            aggregate_type=CLOCK_ENTITY_TYPE,
            aggregate_id=clock.id,
            payload=_clock_payload(
                order=order, job=job, position=position, clock=clock, by_desk=correction.by_desk,
                started_at=correction.new_started_at, stopped_at=correction.new_stopped_at,
                correction={
                    "correctionId": str(correction.id),
                    "correctedBy": str(correction.corrected_by),
                    "correctedByLabel": correction.corrected_by_label,
                    "oldStartedAt": correction.old_started_at.isoformat(),
                    "oldStoppedAt": correction.old_stopped_at.isoformat(),
                    "newStartedAt": correction.new_started_at.isoformat(),
                    "newStoppedAt": correction.new_stopped_at.isoformat(),
                },
            ),
        ),
    )


def _acting_label(db: Session, *, tenant_id: uuid.UUID, user_id: uuid.UUID) -> str:
    person = get_active_user_acting_in(db, dealership_id=tenant_id, user_id=user_id)
    if person is None:
        raise ConflictError(
            "You do not work in this business, so you cannot correct a clock here.",
            details={"reason": "service_order_clock_corrector_not_acting"},
        )
    return person.label


def correct_own(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    clock_id: uuid.UUID,
    user_id: uuid.UUID,
    expected_started_at: dt.datetime,
    expected_stopped_at: dt.datetime,
    started_at: dt.datetime,
    stopped_at: dt.datetime,
    reason: str | None,
) -> ServiceOrderClockCorrection:
    """Check 30: the person corrects his own stopped clock of today; a reason when the time
    gets longer. Another person's clock is 404 (check 42). Commits."""

    label = _acting_label(db, tenant_id=tenant_id, user_id=user_id)
    clock = clocks.get_own_clock_or_404(db, tenant_id=tenant_id, clock_id=clock_id, user_id=user_id)
    clock, order = _locked_clock(db, tenant_id=tenant_id, clock=clock)
    now = utcnow()
    today = _local_day(now)
    new = NewTimes.of(
        expected_started_at=expected_started_at, expected_stopped_at=expected_stopped_at,
        started_at=started_at, stopped_at=stopped_at, reason=reason,
    )
    if _local_day(clock.started_at) != today or _local_day(new.started_at) != today or _local_day(new.stopped_at) != today:
        raise ConflictError(
            "Only a clock of today can be corrected on the phone; ask the desk for another day.",
            details={"reason": "service_order_clock_another_day"},
        )
    return _correct(db, clock=clock, order=order, new=new, actor_id=user_id, actor_label=label, by_desk=False, now=now)


def correct_at_desk(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    order_id: uuid.UUID,
    clock_id: uuid.UUID,
    actor_id: uuid.UUID,
    expected_started_at: dt.datetime,
    expected_stopped_at: dt.datetime,
    started_at: dt.datetime,
    stopped_at: dt.datetime,
    reason: str | None,
) -> ServiceOrderClockCorrection:
    """Check 31: the desk corrects any stopped clock of the order, with a reason. Commits."""

    label = _acting_label(db, tenant_id=tenant_id, user_id=actor_id)
    clock = db.scalar(
        select(ServiceOrderClock).where(
            ServiceOrderClock.tenant_id == tenant_id,
            ServiceOrderClock.id == clock_id,
            ServiceOrderClock.service_order_id == order_id,
        )
    )
    if clock is None:
        raise NotFoundError(f"Clock {clock_id} was not found.")
    clock, order = _locked_clock(db, tenant_id=tenant_id, clock=clock)
    new = NewTimes.of(
        expected_started_at=expected_started_at, expected_stopped_at=expected_stopped_at,
        started_at=started_at, stopped_at=stopped_at, reason=reason,
    )
    return _correct(db, clock=clock, order=order, new=new, actor_id=actor_id, actor_label=label, by_desk=True, now=utcnow())


def corrections_of(db: Session, clock_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, list[ServiceOrderClockCorrection]]:
    """Each clock's corrections, oldest first (check 31: the old value stays visible)."""

    out: dict[uuid.UUID, list[ServiceOrderClockCorrection]] = {clock_id: [] for clock_id in clock_ids}
    if not clock_ids:
        return out
    for row in db.scalars(
        select(ServiceOrderClockCorrection)
        .where(ServiceOrderClockCorrection.clock_id.in_(list(clock_ids)))
        .order_by(ServiceOrderClockCorrection.corrected_at, ServiceOrderClockCorrection.id)
    ):
        out[row.clock_id].append(row)
    return out


def add_at_desk(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    order_id: uuid.UUID,
    position_id: uuid.UUID,
    technician_id: uuid.UUID,
    actor_id: uuid.UUID,
    started_at: dt.datetime,
    stopped_at: dt.datetime,
    reason: str | None,
) -> ServiceOrderClock:
    """Check 51 (ruling 211; slice 1, table 3.5): the desk adds worked time for a technician who
    did not clock — a stopped clock for him on a labour position of the order, with its start and
    end, who recorded it (the name as it stood), when and why. The refusals of a correction hold:
    an end before the start, a time in the future, a start before the car was received, an
    overlap with another clock of his, the order frozen; and, as for every clock, a text
    position or a stopped job (decision 54). The choice of the time to bill opens again
    (decision 81); he is told (`aftersales.service_order_clock.added`, ADR-172). Like a
    correction it does not move the order's version; the history names it. No planner follow:
    the work is past (decision 43 follows a live start). Commits."""

    recorder = _acting_label(db, tenant_id=tenant_id, user_id=actor_id)
    person = get_active_user_acting_in(db, dealership_id=tenant_id, user_id=technician_id)
    if person is None:
        raise UnprocessableEntityError(
            "This person does not work in this business; no time can be added for him.",
            details={"reason": "service_order_technician_not_acting", "field": "userId"},
        )
    new = NewTimes.of(
        expected_started_at=started_at, expected_stopped_at=stopped_at,
        started_at=started_at, stopped_at=stopped_at, reason=reason,
    )
    if new.reason is None:  # sent blank: the schema refuses an empty one
        raise UnprocessableEntityError(
            "Say why the time is added.", details={"reason": "service_order_clock_added_reason_required"}
        )
    clocks.lock_person(db, tenant_id=tenant_id, user_id=technician_id)
    order = clocks.lock_order(db, tenant_id=tenant_id, order_id=order_id)
    position = db.get(ServiceOrderPosition, position_id)
    if position is None or position.service_order_id != order.id or position.tenant_id != tenant_id:
        raise NotFoundError(f"Position {position_id} was not found.")
    job = db.get(ServiceOrderJob, position.job_id)
    assert job is not None  # a foreign key
    refuse_frozen(order)
    refuse_stopped(job)
    # As for every clock (`clocks._refuse_start`): no work is clocked on a job not accepted
    # (ADR-318: an added clock keeps the clock's invariants, not only a correction's refusals).
    if job.answer_state is not JobAnswerState.ACCEPTED:
        raise ConflictError(
            f"Job «{job.name}» has not been accepted, so no work is clocked on it.",
            details={"reason": "service_order_clock_job_not_accepted", "answerState": job.answer_state.value},
        )
    clocks.refuse_not_labour(position)
    now = utcnow()
    _refuse_times(new, now=now)
    _refuse_outside_a_stay(db, order, new)
    _refuse_overlap_of(
        db, tenant_id=tenant_id, user_id=technician_id, user_label=person.label, new=new, except_clock_id=None
    )
    planner_person = person_of_user(db, dealership_id=tenant_id, user_id=technician_id)
    clock = ServiceOrderClock(
        tenant_id=tenant_id,
        service_order_id=order.id,
        job_id=job.id,
        position_id=position.id,
        user_id=technician_id,
        user_label=person.label[:200],
        user_label_refreshed_at=now,
        started_at=new.started_at,
        stopped_at=new.stopped_at,
        stopped_by=actor_id,
        stop_cause=ClockStopCause.ADDED_AT_DESK,
        counted_time_factor=planner_person.counted_time_factor if planner_person is not None else None,
        recorded_by=actor_id,
        recorded_by_label=recorder[:200],
        recorded_at=now,
        recorded_reason=new.reason,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(clock)
    db.flush()
    reopened = billing.reopen_after_correction(db, position_id=position.id)
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=order.id,
        tenant_id=order.tenant_id,
        action="service_order_clock_added",
        actor_id=actor_id,
        after={"clockId": str(clock.id), "person": clock.user_label, "positionId": str(position.id),
               "startedAt": new.started_at.isoformat(), "stoppedAt": new.stopped_at.isoformat(),
               "reason": new.reason, "timeToBillReopened": reopened},
    )
    _publish_added(db, order=order, job=job, position=position, clock=clock)
    workshop_status.refresh(db, order)
    db.commit()
    return clock


def _publish_added(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, position: ServiceOrderPosition,
    clock: ServiceOrderClock,
) -> None:
    """Ruling 211: «he is told» of worked time the desk added for him — a fact in the entry's own
    transaction; platform's consumer raises `assignment.workshop_clock_added` (ADR-172). The
    clock's one payload shape (ADR-202, `_clock_payload`)."""

    assert clock.stopped_at is not None and clock.recorded_by is not None
    publish(
        db,
        OutboxEvent(
            event_type=ADDED_EVENT,
            tenant_id=order.tenant_id,
            producer=PRODUCER,
            aggregate_type=CLOCK_ENTITY_TYPE,
            aggregate_id=clock.id,
            payload=_clock_payload(
                order=order, job=job, position=position, clock=clock, by_desk=True,
                started_at=clock.started_at, stopped_at=clock.stopped_at,
                recorded={"recordedBy": str(clock.recorded_by), "recordedByLabel": clock.recorded_by_label},
            ),
        ),
    )


_CORRECTION_KEYS = ("correctionId", "correctedBy", "correctedByLabel", "oldStartedAt", "oldStoppedAt",
                    "newStartedAt", "newStoppedAt")
_RECORDED_KEYS = ("recordedBy", "recordedByLabel")


def _clock_payload(
    *, order: ServiceOrder, job: ServiceOrderJob, position: ServiceOrderPosition, clock: ServiceOrderClock,
    by_desk: bool, started_at: dt.datetime, stopped_at: dt.datetime,
    correction: dict[str, str] | None = None, recorded: dict[str, str | None] | None = None,
) -> dict[str, object]:
    """One payload shape for every fact of the clock (ADR-202): `…corrected` and `…added` (KAN-1005)
    carry the same keys; the correction's keys are null on an added clock, `recordedBy`/`…Label`
    null on a correction. `startedAt`/`stoppedAt` are the clock's times after the fact."""

    return {
        "clockId": str(clock.id),
        "serviceOrderId": str(order.id),
        "orderNumber": order.order_number,
        "jobId": str(job.id),
        "jobName": job.name,
        # KAN-1121: n of «Ergänzung n» beside the plain name, null on any other job (ADR-345).
        "jobAdditionNumber": job.addition_number,
        "positionId": str(position.id),
        "positionText": position.text,
        "person": str(clock.user_id),
        "byDesk": by_desk,
        "startedAt": started_at.isoformat(),
        "stoppedAt": stopped_at.isoformat(),
        **{key: None for key in _CORRECTION_KEYS},
        **(correction or {}),
        **{key: None for key in _RECORDED_KEYS},
        **(recorded or {}),
    }
