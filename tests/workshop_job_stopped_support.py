"""Support for KAN-861's and KAN-814 parts 2a and 3b's tests and their redelivery
fixtures: a technician of a Betrieb, and Aftersales' facts from the real
producers — the stopped job (`answers._publish_stopped`) and the position done
(`clocks._publish_done`) naming the people whose clocks they ended, a clock
corrected (`clock_corrections._publish_corrected`) and a failed quality check
(`quality_checks._publish_failed`, KAN-815)."""

import datetime as dt
import uuid

from sqlalchemy import select

from app.aftersales.models.service_clock import ClockStopCause, ServiceOrderClock, ServiceOrderClockCorrection
from app.aftersales.models.service_order import (
    PositionKind,
    PositionState,
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderPosition,
)
from app.aftersales.services import answers, clock_corrections, clocks
from app.aftersales.services.work_guard import ClockedPerson
from app.core.base import utcnow
from app.core.outbox_model import OutboxMessage
from app.platform.identity.models.user import User, UserRole, UserStatus
from tests.aftersales.service_order_support import insert_order


def technician(db_session, dealership_id, *, status=UserStatus.ACTIVE, name="Tom") -> User:
    user = User(
        tenant_id=dealership_id,
        first_name=name,
        last_name="Technik",
        email=f"t-{uuid.uuid4().hex[:8]}@example.ch",
        role=UserRole.SALES,
        access_roles=["technician"],
        is_dealer_manager=False,
        status=status,
        auth_identity_id=str(uuid.uuid4()),
    )
    db_session.add(user)
    db_session.commit()
    return user


def addition_job(db_session, dealership_id, order_id, *, name="Bremsen vorne", addition_number: int | None = None):
    """The job a fact names: a plain job, or (KAN-1121) the addition «Ergänzung n» of one
    accepted before it, which keeps the same plain name (ADR-332)."""

    job = ServiceOrderJob(tenant_id=dealership_id, service_order_id=order_id, sort_index=0, name=name)
    db_session.add(job)
    db_session.flush()
    if addition_number is None:
        return job
    addition = ServiceOrderJob(
        tenant_id=dealership_id, service_order_id=order_id, sort_index=1, name=name,
        addition_of_job_id=job.id, addition_number=addition_number,
    )
    db_session.add(addition)
    db_session.flush()
    return addition


def make_stopped_fact(
    db_session, dealership_id, people: list[uuid.UUID], *, job_name="Bremsen vorne", addition_number: int | None = None
) -> OutboxMessage:
    """The real producer's fact for a job stopped with clocks of `people` on it."""

    order_id = insert_order(db_session, tenant_id=dealership_id, contact_id=uuid.uuid4(), vehicle_id=uuid.uuid4())
    order = db_session.get(ServiceOrder, order_id)
    now = utcnow()
    job = addition_job(db_session, dealership_id, order.id, name=job_name, addition_number=addition_number)
    job.stopped_at, job.stopped_by, job.hours_billed = now, uuid.uuid4(), False
    db_session.flush()
    answers._publish_stopped(
        db_session, order=order, job=job, people=[ClockedPerson(user_id=p, label="x") for p in people]
    )
    db_session.commit()
    return db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == answers.JOB_STOPPED_EVENT, OutboxMessage.aggregate_id == job.id
        )
    ).one()


def make_position_done_fact(
    db_session, dealership_id, *, done_by: uuid.UUID, people: list[uuid.UUID], position_text="Bremsbeläge vorne",
    addition_number: int | None = None,
) -> OutboxMessage:
    """The real producer's fact for a labour position marked done by `done_by`, which ended the
    running clocks of `people`."""

    order_id = insert_order(db_session, tenant_id=dealership_id, contact_id=uuid.uuid4(), vehicle_id=uuid.uuid4())
    order = db_session.get(ServiceOrder, order_id)
    now = utcnow()
    job = addition_job(db_session, dealership_id, order.id, addition_number=addition_number)
    position = ServiceOrderPosition(
        tenant_id=dealership_id, service_order_id=order.id, job_id=job.id, sort_index=0,
        kind=PositionKind.LABOUR_FIXED, text=position_text, state=PositionState.DONE, done_at=now, done_by=done_by,
    )
    db_session.add(position)
    db_session.flush()
    ended = []
    for person in people:
        clock = ServiceOrderClock(
            tenant_id=dealership_id, service_order_id=order.id, job_id=job.id, position_id=position.id,
            user_id=person, user_label="x", user_label_refreshed_at=now, started_at=now, stopped_at=now,
            stopped_by=done_by, stop_cause=ClockStopCause.POSITION_DONE,
        )
        db_session.add(clock)
        ended.append(clock)
    db_session.flush()
    clocks._publish_done(db_session, order=order, job=job, position=position, ended=ended)
    db_session.commit()
    return db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == clocks.POSITION_DONE_EVENT, OutboxMessage.aggregate_id == position.id
        )
    ).one()


def make_clock_corrected_fact(
    db_session, dealership_id, *, person: uuid.UUID, corrected_by: uuid.UUID, by_desk: bool = True,
    position_text="Bremsbeläge vorne", corrected_by_label="Sandra Empfang", addition_number: int | None = None,
) -> OutboxMessage:
    """The real producer's fact for a correction of `person`'s clock made by `corrected_by`."""

    order_id = insert_order(db_session, tenant_id=dealership_id, contact_id=uuid.uuid4(), vehicle_id=uuid.uuid4())
    order = db_session.get(ServiceOrder, order_id)
    now = utcnow()
    job = addition_job(db_session, dealership_id, order.id, addition_number=addition_number)
    position = ServiceOrderPosition(
        tenant_id=dealership_id, service_order_id=order.id, job_id=job.id, sort_index=0,
        kind=PositionKind.LABOUR_FIXED, text=position_text, state=PositionState.OPEN,
    )
    db_session.add(position)
    db_session.flush()
    start, stop = now - dt.timedelta(hours=2), now - dt.timedelta(hours=1)
    clock = ServiceOrderClock(
        tenant_id=dealership_id, service_order_id=order.id, job_id=job.id, position_id=position.id,
        user_id=person, user_label="x", user_label_refreshed_at=now, started_at=start, stopped_at=stop,
        stopped_by=person, stop_cause=ClockStopCause.BY_PERSON,
    )
    db_session.add(clock)
    db_session.flush()
    correction = ServiceOrderClockCorrection(
        tenant_id=dealership_id, clock_id=clock.id, service_order_id=order.id, old_started_at=start,
        old_stopped_at=stop, new_started_at=start, new_stopped_at=stop - dt.timedelta(minutes=15),
        reason="Pause", by_desk=by_desk, corrected_by=corrected_by, corrected_by_label=corrected_by_label,
        corrected_at=now,
    )
    db_session.add(correction)
    db_session.flush()
    clock_corrections._publish_corrected(db_session, order=order, clock=clock, correction=correction)
    db_session.commit()
    return db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == clock_corrections.CORRECTED_EVENT, OutboxMessage.aggregate_id == clock.id
        )
    ).one()



def make_clock_added_fact(
    db_session, dealership_id, *, person: uuid.UUID, recorded_by: uuid.UUID, position_text="Bremsbeläge vorne",
    recorded_by_label="Sandra Empfang", addition_number: int | None = None,
) -> OutboxMessage:
    """The real producer's fact (`clock_corrections._publish_added`, KAN-1005, ruling 211) for
    worked time the desk added for `person`."""

    order_id = insert_order(db_session, tenant_id=dealership_id, contact_id=uuid.uuid4(), vehicle_id=uuid.uuid4())
    order = db_session.get(ServiceOrder, order_id)
    now = utcnow()
    job = addition_job(db_session, dealership_id, order.id, addition_number=addition_number)
    position = ServiceOrderPosition(
        tenant_id=dealership_id, service_order_id=order.id, job_id=job.id, sort_index=0,
        kind=PositionKind.LABOUR_FIXED, text=position_text, state=PositionState.OPEN,
    )
    db_session.add(position)
    db_session.flush()
    start, stop = now - dt.timedelta(hours=2), now - dt.timedelta(hours=1)
    clock = ServiceOrderClock(
        tenant_id=dealership_id, service_order_id=order.id, job_id=job.id, position_id=position.id,
        user_id=person, user_label="x", user_label_refreshed_at=now, started_at=start, stopped_at=stop,
        stopped_by=recorded_by, stop_cause=ClockStopCause.ADDED_AT_DESK, recorded_by=recorded_by,
        recorded_by_label=recorded_by_label, recorded_at=now, recorded_reason="Vergessen",
    )
    db_session.add(clock)
    db_session.flush()
    clock_corrections._publish_added(db_session, order=order, job=job, position=position, clock=clock)
    db_session.commit()
    return db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == clock_corrections.ADDED_EVENT, OutboxMessage.aggregate_id == clock.id
        )
    ).one()


def make_quality_check_failed_fact(
    db_session, dealership_id, *, people: list[uuid.UUID], checked_by: uuid.UUID,
    note="Bremsflüssigkeit nicht entlüftet", checked_by_label="Sandra Empfang",
) -> OutboxMessage:
    """The real producer's fact (`quality_checks._publish_failed`, KAN-815) for a failed
    check of an order `people` clocked on."""

    from app.aftersales.models.service_order import ServiceOrderQualityCheck
    from app.aftersales.services import quality_checks

    order_id = insert_order(db_session, tenant_id=dealership_id, contact_id=uuid.uuid4(), vehicle_id=uuid.uuid4())
    order = db_session.get(ServiceOrder, order_id)
    check = ServiceOrderQualityCheck(
        tenant_id=dealership_id, service_order_id=order.id, passed=False, note=note, checked_by=checked_by,
        checked_by_label=checked_by_label, checked_at=utcnow(), judged_job_ids=[],
    )
    db_session.add(check)
    db_session.flush()
    jobs = {person: uuid.uuid4() for person in people}
    quality_checks._publish_failed(db_session, order=order, check=check, people=people, jobs=jobs)
    db_session.commit()
    return db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == quality_checks.FAILED_EVENT, OutboxMessage.aggregate_id == check.id
        )
    ).one()
