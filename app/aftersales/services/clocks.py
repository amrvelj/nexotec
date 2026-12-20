"""The technician's clock and «done» on a position (KAN-814, AS1-11; build
slice 1, sections 3.3 and 3.5; rulings 28, 46, 48; decisions 54, 56; checks
26 to 29).

| What happens | In state | Result | Refused when |
| --- | --- | --- | --- |
| Start on a labour position | – | Running. His running clock on another position stops (`next_start`) and is named (ruling 28, check 27) | The car is not received; the job is not accepted; the job is stopped; the position is done; the order is ready for billing or cancelled (check 26) |
| Stop | Running | Stopped (`by_person`) | Not his clock (404); already stopped |
| Done | Open | Done, with who and when; every clock on it ends (`position_done`); a colleague's only once confirmed (decision 56, check 28) | The order is frozen; the job is stopped; a text position |
| Open again | Done | Open | The order is ready for billing or cancelled (check 29) |

**One running clock per person** is the database's (`uq_service_order_clock_running_person`);
the code keeps it by taking the person's advisory lock first, then the
order's row. Nothing here takes a lock in the other order, so a start never
deadlocks with the desk: the desk's writes take the order's row and only
ever stop clocks (never start one). A running clock is read FOR UPDATE
wherever it is stopped, so a start and a «stopped» answer of the customer
never stop it twice.

**A clock is its own record**: starting and stopping one does not move the
order's version (the desk's open order does not go stale while technicians
clock) and writes no history row of its own — the entry itself is the record
of who worked when. The one exception (KAN-895, ruling 233, ADR-344): a start
on a position whose time to bill is chosen, or the end of a clock that ran on
one, sets the choice aside and the history says so
(`bill_time_reopen.reopen_after_clock`), still without moving the version. The workshop status is worked out again (section 3.9). «Done»
and «open again» change a position: they take `If-Match` with the order's
version, move it and are in the history.

**Counted time** (ruling 46) is worked out on read from the clocked time and
the factor kept on the entry (`counted_minutes`).

**The planner follows a start** (KAN-814 part 2c, decision 43): the person's
first clock of the job that day decides a `service_order_work_follow` in the
start's transaction; the route has it carried out after the commit
(`work_follows`). «Done» tells colleagues through a fact (part 2a).

**The planner ends the job's work** (KAN-814 part 2d, decision 85): «done» on
the job's last open labour position decides a `service_order_work_end` in its
transaction; the route has it carried out after the commit (`work_ends`).

Correcting a stopped clock (decision 81, KAN-814 part 3) is `clock_corrections`.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.service_clock import ClockStopCause, ServiceOrderClock
from app.aftersales.models.service_order import (
    JobAnswerState,
    PositionKind,
    PositionState,
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderPosition,
)
from app.aftersales.services import work_ends, work_follows, workshop_status
from app.aftersales.services.answers import refuse_stopped
from app.aftersales.services.bill_time_reopen import ClockEvent, reopen_after_clock
from app.aftersales.services.service_order import (
    PRODUCER,
    advisory_lock,
    record_order_change,
    refuse_frozen,
)
from app.core.base import utcnow
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.outbox import OutboxEvent, publish
from app.planning.public import person_of_user
from app.platform.public import get_active_user_acting_in

LABOUR = frozenset({PositionKind.LABOUR_FIXED, PositionKind.LABOUR_TIME})

POSITION_ENTITY_TYPE = "service_order_position"
# KAN-814 part 2a (decision 56, criterion 5): a labour position was marked done.
POSITION_DONE_EVENT = "aftersales.service_order_position.done"


@dataclass(frozen=True)
class StartOutcome:
    clock: ServiceOrderClock
    # His clock on another position that this start stopped (ruling 28), or None.
    stopped: ServiceOrderClock | None
    # The planner's follow this start decided (KAN-814 part 2c): carried out after the commit.
    follow_id: uuid.UUID | None = None


@dataclass(frozen=True)
class DoneOutcome:
    # The colleagues' running clocks the «done» ended (decision 56).
    colleagues: list[ServiceOrderClock]
    # The planner's end of the job's work this «done» decided (KAN-814 part 2d), or None.
    work_end_id: uuid.UUID | None = None


# --- reading ------------------------------------------------------------------------------------


_MINUTES = Decimal("0.01")


def _exact_minutes(clock: ServiceOrderClock, now: dt.datetime | None) -> Decimal:
    end = clock.stopped_at or now or utcnow()
    return Decimal(max((end - clock.started_at).total_seconds(), 0)) / 60


def clocked_minutes(clock: ServiceOrderClock, *, now: dt.datetime | None = None) -> Decimal:
    """Real time, start to stop (or to now while it runs), in minutes with two decimals."""

    return _exact_minutes(clock, now).quantize(_MINUTES, rounding=ROUND_HALF_UP)


def counted_minutes(clock: ServiceOrderClock, *, now: dt.datetime | None = None) -> Decimal:
    """Ruling 46: the clocked time times the factor of his technician type when the clock
    started; without a factor the clocked time. Rounded once, after the factor."""

    exact = _exact_minutes(clock, now)
    if clock.counted_time_factor is not None:
        exact *= clock.counted_time_factor
    return exact.quantize(_MINUTES, rounding=ROUND_HALF_UP)


def running_clock_of(db: Session, *, tenant_id: uuid.UUID, user_id: uuid.UUID, lock: bool = False) -> ServiceOrderClock | None:
    stmt = select(ServiceOrderClock).where(
        ServiceOrderClock.tenant_id == tenant_id,
        ServiceOrderClock.user_id == user_id,
        ServiceOrderClock.stopped_at.is_(None),
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return db.scalar(stmt)


def running_clocks(
    db: Session, *, tenant_id: uuid.UUID, lock: bool = False, order_id: uuid.UUID | None = None,
    job_id: uuid.UUID | None = None, position_id: uuid.UUID | None = None,
) -> list[ServiceOrderClock]:
    stmt = select(ServiceOrderClock).where(
        ServiceOrderClock.tenant_id == tenant_id, ServiceOrderClock.stopped_at.is_(None)
    )
    if order_id is not None:
        stmt = stmt.where(ServiceOrderClock.service_order_id == order_id)
    if job_id is not None:
        stmt = stmt.where(ServiceOrderClock.job_id == job_id)
    if position_id is not None:
        stmt = stmt.where(ServiceOrderClock.position_id == position_id)
    stmt = stmt.order_by(ServiceOrderClock.started_at, ServiceOrderClock.id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return list(db.scalars(stmt))


def clocks_of_job(db: Session, *, tenant_id: uuid.UUID, job_id: uuid.UUID) -> list[ServiceOrderClock]:
    return list(
        db.scalars(
            select(ServiceOrderClock)
            .where(ServiceOrderClock.tenant_id == tenant_id, ServiceOrderClock.job_id == job_id)
            .order_by(ServiceOrderClock.started_at, ServiceOrderClock.id)
        )
    )


# --- locks --------------------------------------------------------------------------------------


def lock_person(db: Session, *, tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Serialises everything that starts, stops or corrects the person's clocks in a Betrieb:
    his start and stop, and a correction of one of his clocks — his own or the desk's
    (`clock_corrections`). Taken before any order row. The desk's paths that only end a
    running clock (the customer's stop, «done») hold the order's row and never this lock, so
    no lock is ever taken in the other order."""

    advisory_lock(db, f"aftersales.clock:{tenant_id}:{user_id}")


# --- the rules ----------------------------------------------------------------------------------


def _stop(clock: ServiceOrderClock, *, at: dt.datetime, by: uuid.UUID | None, cause: ClockStopCause) -> None:
    clock.stopped_at, clock.stopped_by, clock.stop_cause = at, by, cause
    clock.updated_by = by


def stop_running(
    clocks: list[ServiceOrderClock], *, at: dt.datetime, by: uuid.UUID | None, cause: ClockStopCause
) -> None:
    for clock in clocks:
        _stop(clock, at=at, by=by, cause=cause)


def refuse_not_labour(position: ServiceOrderPosition) -> None:
    if position.kind not in LABOUR:
        raise UnprocessableEntityError(
            "Only labour is clocked and done — this position is a text.",
            details={"reason": "service_order_position_not_labour"},
        )


def _car_here(db: Session, order: ServiceOrder) -> bool:
    return any(stay.departed_at is None for stay in workshop_status.stays_of(db, order.id))


def refuse_vin_missing(order: ServiceOrder) -> None:
    """KAN-862 (ADR-242 (5), ruling 185): no work is clocked or reported done on a car whose VIN is
    missing — the order names no vehicle record yet."""

    if order.vehicle_id is None:
        raise ConflictError(
            f"The VIN of the car on service order {order.order_number} is missing — enter it before work starts "
            "or is reported done.",
            details={"reason": "service_order_vin_missing"},
        )


def _refuse_start(db: Session, *, order: ServiceOrder, job: ServiceOrderJob, position: ServiceOrderPosition) -> None:
    """Check 26 (flow A3): each refusal says why in one sentence. The order first (frozen),
    then the job, the position, the car."""

    refuse_frozen(order)
    refuse_stopped(job)
    if job.answer_state is not JobAnswerState.ACCEPTED:
        raise ConflictError(
            f"Job «{job.name}» has not been accepted, so no work starts on it.",
            details={"reason": "service_order_clock_job_not_accepted", "answerState": job.answer_state.value},
        )
    refuse_not_labour(position)
    if position.state is PositionState.DONE:
        raise ConflictError(
            "This position is done — open it again before working on it.",
            details={"reason": "service_order_clock_position_done"},
        )
    if not _car_here(db, order):
        raise ConflictError(
            f"The car of service order {order.order_number} has not been received — no work starts before it is here.",
            details={"reason": "service_order_clock_car_not_here"},
        )
    refuse_vin_missing(order)


def _position_with_job(
    db: Session, *, tenant_id: uuid.UUID, position_id: uuid.UUID
) -> tuple[ServiceOrderPosition, ServiceOrderJob]:
    position = db.scalar(
        select(ServiceOrderPosition)
        .where(ServiceOrderPosition.tenant_id == tenant_id, ServiceOrderPosition.id == position_id)
        .execution_options(populate_existing=True)
    )
    if position is None:
        raise NotFoundError(f"Position {position_id} was not found.")
    job = db.scalar(
        select(ServiceOrderJob)
        .where(ServiceOrderJob.id == position.job_id)
        .execution_options(populate_existing=True)
    )
    assert job is not None  # a position always has its job (FK)
    return position, job


def order_id_of_position(db: Session, *, tenant_id: uuid.UUID, position_id: uuid.UUID) -> uuid.UUID:
    order_id = db.scalar(
        select(ServiceOrderPosition.service_order_id).where(
            ServiceOrderPosition.tenant_id == tenant_id, ServiceOrderPosition.id == position_id
        )
    )
    if order_id is None:
        raise NotFoundError(f"Position {position_id} was not found.")
    return order_id


def order_of_position(db: Session, *, tenant_id: uuid.UUID, position_id: uuid.UUID) -> ServiceOrder:
    """The position's order, its row locked (the If-Match writes «done» and «open again»)."""

    order_id = order_id_of_position(db, tenant_id=tenant_id, position_id=position_id)
    return _lock_orders(db, tenant_id=tenant_id, order_ids={order_id})[order_id]


def _lock_orders(db: Session, *, tenant_id: uuid.UUID, order_ids: set[uuid.UUID]) -> dict[uuid.UUID, ServiceOrder]:
    """The orders' rows, locked in id order (as `stays._lock_car_and_orders` does)."""

    locked: dict[uuid.UUID, ServiceOrder] = {}
    for order_id in sorted(order_ids):
        order = db.scalar(
            select(ServiceOrder)
            .where(ServiceOrder.id == order_id, ServiceOrder.tenant_id == tenant_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if order is None:
            raise NotFoundError(f"Service order {order_id} was not found.")
        locked[order_id] = order
    return locked


def lock_order(db: Session, *, tenant_id: uuid.UUID, order_id: uuid.UUID) -> ServiceOrder:
    """The order's row FOR UPDATE — after the person's lock, as a start takes them."""

    return _lock_orders(db, tenant_id=tenant_id, order_ids={order_id})[order_id]


def start(db: Session, *, tenant_id: uuid.UUID, position_id: uuid.UUID, user_id: uuid.UUID) -> StartOutcome:
    """Starts the person's clock on a labour position. His running clock elsewhere stops at
    the same instant (ruling 28). Commits.

    Locks: the person's, then the rows of this order and of the order his running clock is
    on, in id order; then his running clock is read again FOR UPDATE, since the desk may
    have ended it meanwhile (a decline, «done»)."""

    person = get_active_user_acting_in(db, dealership_id=tenant_id, user_id=user_id)
    if person is None:
        # A principal of the business who no longer acts in it (left, deactivated).
        raise ConflictError(
            "You do not work in this business, so no clock starts for you.",
            details={"reason": "service_order_clock_person_not_acting"},
        )
    planner_person = person_of_user(db, dealership_id=tenant_id, user_id=user_id)
    lock_person(db, tenant_id=tenant_id, user_id=user_id)
    target_order_id = order_id_of_position(db, tenant_id=tenant_id, position_id=position_id)
    seen = running_clock_of(db, tenant_id=tenant_id, user_id=user_id)
    orders = _lock_orders(
        db, tenant_id=tenant_id, order_ids={target_order_id} | ({seen.service_order_id} if seen else set())
    )
    order = orders[target_order_id]
    position, job = _position_with_job(db, tenant_id=tenant_id, position_id=position_id)
    _refuse_start(db, order=order, job=job, position=position)

    now = utcnow()
    running = running_clock_of(db, tenant_id=tenant_id, user_id=user_id, lock=True)
    if running is not None and running.service_order_id not in orders:
        # Only his own start begins a clock of his, and his lock is held: what ran when we
        # looked either still runs or was ended by the desk — never moved to another order.
        raise AssertionError("a running clock appeared on another order under the person's lock")
    if running is not None and running.position_id == position.id:
        # Already working on it: nothing starts twice, nothing stops.
        return StartOutcome(clock=running, stopped=None)
    if running is not None:
        _stop(running, at=now, by=user_id, cause=ClockStopCause.NEXT_START)
        db.flush()
    clock = ServiceOrderClock(
        tenant_id=tenant_id,
        service_order_id=order.id,
        job_id=job.id,
        position_id=position.id,
        user_id=user_id,
        user_label=person.label[:200],
        user_label_refreshed_at=now,
        started_at=now,
        counted_time_factor=planner_person.counted_time_factor if planner_person is not None else None,
        created_by=user_id,
        updated_by=user_id,
    )
    db.add(clock)
    db.flush()
    # KAN-895 (ruling 233): the clock runs as normal; a chosen time to bill of this position is
    # set aside, and so is that of the position his other clock just stopped on.
    reopen_after_clock(
        db, tenant_id=tenant_id, order_id=order.id, position_ids=[position.id], actor_id=user_id,
        event=ClockEvent.STARTED,
    )
    if running is not None:
        reopen_after_clock(
            db, tenant_id=tenant_id, order_id=running.service_order_id, position_ids=[running.position_id],
            actor_id=user_id, event=ClockEvent.STOPPED,
        )
    # KAN-814 part 2c (decision 43): the person's first clock of the job that day has the
    # planner follow it — decided here, carried out after the commit (`work_follows`).
    follow = work_follows.decide(db, order=order, job=job, clock=clock)
    for each in orders.values():
        workshop_status.refresh(db, each)
    db.commit()
    return StartOutcome(clock=clock, stopped=running, follow_id=follow.id if follow is not None else None)


def get_own_clock_or_404(db: Session, *, tenant_id: uuid.UUID, clock_id: uuid.UUID, user_id: uuid.UUID) -> ServiceOrderClock:
    clock = db.scalar(
        select(ServiceOrderClock).where(
            ServiceOrderClock.tenant_id == tenant_id,
            ServiceOrderClock.id == clock_id,
            ServiceOrderClock.user_id == user_id,
        )
    )
    if clock is None:
        raise NotFoundError(f"Clock {clock_id} was not found.")
    return clock


def stop(db: Session, *, tenant_id: uuid.UUID, clock_id: uuid.UUID, user_id: uuid.UUID) -> ServiceOrderClock:
    """Stops his own running clock. Locks: the person's, the order's row, then the clock.
    Commits."""

    lock_person(db, tenant_id=tenant_id, user_id=user_id)
    clock = get_own_clock_or_404(db, tenant_id=tenant_id, clock_id=clock_id, user_id=user_id)
    order = _lock_orders(db, tenant_id=tenant_id, order_ids={clock.service_order_id})[clock.service_order_id]
    db.refresh(clock, with_for_update=True)
    if clock.stopped_at is not None:
        raise ConflictError(
            "This clock is already stopped.",
            details={
                "reason": "service_order_clock_not_running",
                "stopCause": clock.stop_cause.value if clock.stop_cause else None,
            },
        )
    _stop(clock, at=utcnow(), by=user_id, cause=ClockStopCause.BY_PERSON)
    # KAN-895 (ruling 233): a choice made while it ran no longer holds.
    reopen_after_clock(
        db, tenant_id=tenant_id, order_id=order.id, position_ids=[clock.position_id], actor_id=user_id,
        event=ClockEvent.STOPPED,
    )
    workshop_status.refresh(db, order)
    db.commit()
    return clock


def job_of_position(db: Session, *, position_id: uuid.UUID) -> uuid.UUID:
    job_id = db.scalar(select(ServiceOrderPosition.job_id).where(ServiceOrderPosition.id == position_id))
    if job_id is None:
        raise NotFoundError(f"Position {position_id} was not found.")
    return job_id


@dataclass(frozen=True)
class DoneFor:
    """«Done for» a technician at the desk (KAN-1005; ruling 211, check 50): the position is
    done as if he had tapped it, and says who recorded it (the name as it stood) and why."""

    technician_id: uuid.UUID
    reason: str
    recorded_by_label: str


def mark_done(
    db: Session, *, order: ServiceOrder, position_id: uuid.UUID, actor_id: uuid.UUID, confirmed: bool,
    done_for: DoneFor | None = None,
) -> DoneOutcome:
    """«Done» on a labour position (table 3.3, decision 56, check 28): every clock on it ends;
    a colleague's running clock is named and asked about first. The caller holds the order's
    row (If-Match checked). When it was the job's last open labour position, the planner's end
    of the job's work is decided (decision 85; carried out after the commit, `work_ends`).
    Answers the colleagues' clocks it ended and that decision. Commits.

    `done_for` (KAN-1005, ruling 211): the desk marks it done for a technician. He is the one
    who did it — his own running clock ends without asking, anybody else's is asked about —
    and the position keeps who recorded it and why; he is told (`_publish_done`)."""

    refuse_frozen(order)
    position, job = _position_with_job(db, tenant_id=order.tenant_id, position_id=position_id)
    if position.service_order_id != order.id:
        raise NotFoundError(f"Position {position_id} was not found.")
    refuse_stopped(job)
    refuse_not_labour(position)
    if position.state is PositionState.DONE:
        raise ConflictError("This position is already done.", details={"reason": "service_order_position_already_done"})
    refuse_vin_missing(order)
    done_by = done_for.technician_id if done_for is not None else actor_id
    running = running_clocks(db, tenant_id=order.tenant_id, position_id=position.id, lock=True)
    colleagues = [clock for clock in running if clock.user_id != done_by]
    if colleagues and not confirmed:
        names = ", ".join(clock.user_label for clock in colleagues)
        raise ConflictError(
            f"{names} is still working on this position — confirm that it is done.",
            details={
                "reason": "service_order_position_colleague_clocked",
                "people": [{"userId": str(c.user_id), "label": c.user_label} for c in colleagues],
            },
        )
    now = utcnow()
    stop_running(running, at=now, by=actor_id, cause=ClockStopCause.POSITION_DONE)
    if running:
        # KAN-895 (ruling 233): the clocks ran on after a choice made meanwhile.
        reopen_after_clock(
            db, tenant_id=order.tenant_id, order_id=order.id, position_ids=[position.id], actor_id=actor_id,
            event=ClockEvent.STOPPED,
        )
    position.state, position.done_at, position.done_by = PositionState.DONE, now, done_by
    if done_for is not None:
        position.done_recorded_by = actor_id
        position.done_recorded_by_label = done_for.recorded_by_label[:200]
        position.done_reason = done_for.reason
    position.updated_by = actor_id
    after: dict[str, object] = {
        "positionId": str(position.id),
        "jobId": str(job.id),
        "text": position.text,
        "state": PositionState.DONE.value,
        "clocksEnded": [clock.user_label for clock in running],
    }
    if done_for is not None:
        after |= {"doneFor": str(done_by), "reason": done_for.reason}
    record_order_change(
        db, order, action="service_order_position_done", actor_id=actor_id,
        # KAN-1252: the text stands on both sides — it names the position, it did not change.
        before={"positionId": str(position.id), "jobId": str(job.id), "text": position.text,
                "state": PositionState.OPEN.value},
        after=after, reason=done_for.reason if done_for is not None else None,
    )
    _publish_done(db, order=order, job=job, position=position, ended=running)
    work_end = work_ends.decide(db, order=order, job=job, position=position, done_at=now, actor_id=actor_id)
    db.commit()
    return DoneOutcome(colleagues=colleagues, work_end_id=work_end.id if work_end is not None else None)


def _publish_done(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, position: ServiceOrderPosition,
    ended: list[ServiceOrderClock],
) -> None:
    """Decision 56, criterion 5: «done» is a fact about the position, stated in its own
    transaction on every «done». `people` names everyone whose running clock it ended; the
    colleagues among them are told by platform's staff notification
    `assignment.workshop_position_done`, raised by its consumer of this fact (ADR-172;
    `app/platform/consumers.py`). Aftersales never calls `notify` (ADR-047)."""

    publish(
        db,
        OutboxEvent(
            event_type=POSITION_DONE_EVENT,
            tenant_id=order.tenant_id,
            producer=PRODUCER,
            # The position is the entity of this fact; its events share one payload shape (ADR-202).
            aggregate_type=POSITION_ENTITY_TYPE,
            aggregate_id=position.id,
            payload={
                "serviceOrderId": str(order.id),
                "orderNumber": order.order_number,
                "jobId": str(job.id),
                "jobName": job.name,
                # KAN-1121: n of «Ergänzung n» beside the plain name, null on any other job (ADR-345).
                "jobAdditionNumber": job.addition_number,
                "positionId": str(position.id),
                "positionText": position.text,
                "state": position.state.value,
                "doneAt": position.done_at.isoformat() if position.done_at else None,
                "doneBy": str(position.done_by) if position.done_by else None,
                "people": list(dict.fromkeys(str(clock.user_id) for clock in ended)),
                # KAN-1005 (ruling 211): «done for» him at the desk — who recorded it; he is told.
                # Null when he tapped it himself.
                "recordedBy": str(position.done_recorded_by) if position.done_recorded_by else None,
                "recordedByLabel": position.done_recorded_by_label,
            },
        ),
    )


def reopen(db: Session, *, order: ServiceOrder, position_id: uuid.UUID, actor_id: uuid.UUID) -> None:
    """«Open again» (table 3.3, check 29): until the order is ready for billing. The caller
    holds the order's row (If-Match checked). Commits."""

    refuse_frozen(order)
    position, job = _position_with_job(db, tenant_id=order.tenant_id, position_id=position_id)
    if position.service_order_id != order.id:
        raise NotFoundError(f"Position {position_id} was not found.")
    if position.state is not PositionState.DONE:
        raise ConflictError("This position is not done.", details={"reason": "service_order_position_not_done"})
    before = {
        "positionId": str(position.id),
        "jobId": str(job.id),
        # KAN-1252: the text names the position on both sides; «open again» does not change it.
        "text": position.text,
        "state": PositionState.DONE.value,
        "doneAt": position.done_at.isoformat() if position.done_at else None,
        "doneBy": str(position.done_by) if position.done_by else None,
    }
    if position.done_recorded_by is not None:
        before |= {"doneRecordedBy": str(position.done_recorded_by), "doneReason": position.done_reason}
    position.state, position.done_at, position.done_by = PositionState.OPEN, None, None
    position.done_recorded_by = position.done_recorded_by_label = position.done_reason = None
    position.updated_by = actor_id
    record_order_change(
        db, order, action="service_order_position_reopened", actor_id=actor_id, before=before,
        after={"positionId": str(position.id), "jobId": str(job.id), "text": position.text,
               "state": PositionState.OPEN.value},
    )
    db.commit()
