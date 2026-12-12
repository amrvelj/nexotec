"""The technician's reads (KAN-814; P2): a job without prices, and his clocks.

Built from Aftersales' own rows only; the names of people come from the
clock entries (rule 2's copy) and, for «done by», from platform's labels in
the caller's Betrieb. Nothing here reads a price (decision 7). P2 also carries
the order's failed check while the fail is open, with its note in full (KAN-888).
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.service_clock import ServiceOrderClock
from app.aftersales.models.service_order import (
    PositionKind,
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderPosition,
    live_job,
)
from app.aftersales.schemas.service_order import LabourTimeRead
from app.aftersales.schemas.workshop import (
    ClockCorrectionRead,
    ClockedPersonRead,
    ClockRead,
    CorrectedClockRead,
    OrderClockRead,
    WorkshopArticleRead,
    WorkshopFailedCheckRead,
    WorkshopJobRead,
    WorkshopPositionRead,
)
from app.aftersales.services import clock_corrections, clocks, order_money, workshop_status
from app.aftersales.services.car_before_vin import configuration_plates
from app.aftersales.services.service_order import OPEN_STATES, get_order_or_404
from app.core.base import utcnow
from app.core.errors import NotFoundError
from app.platform.public import get_group_display_labels
from app.vehicle.public import current_plates_in_house


def get_job_or_404(db: Session, *, tenant_id: uuid.UUID, job_id: uuid.UUID) -> ServiceOrderJob:
    job = db.scalar(select(ServiceOrderJob).where(ServiceOrderJob.tenant_id == tenant_id, ServiceOrderJob.id == job_id, live_job()))
    if job is None:
        raise NotFoundError(f"Job {job_id} was not found.")
    return job


def clock_read(db: Session, clock: ServiceOrderClock, *, now: dt.datetime | None = None) -> ClockRead:
    order = db.get(ServiceOrder, clock.service_order_id)
    job = db.get(ServiceOrderJob, clock.job_id)
    position = db.get(ServiceOrderPosition, clock.position_id)
    assert order is not None and job is not None and position is not None  # foreign keys
    return ClockRead(
        id=clock.id,
        service_order_id=order.id,
        order_number=order.order_number,
        job_id=job.id,
        job_name=job.name,
        job_addition_number=job.addition_number,
        position_id=position.id,
        position_text=position.text,
        user_id=clock.user_id,
        user_label=clock.user_label,
        started_at=clock.started_at,
        stopped_at=clock.stopped_at,
        stop_cause=clock.stop_cause,
        clocked_minutes=clocks.clocked_minutes(clock, now=now),
        counted_minutes=clocks.counted_minutes(clock, now=now),
    )


def _time(position: ServiceOrderPosition) -> LabourTimeRead | None:
    if position.time_quantity is None or position.time_unit is None:
        return None
    shown = order_money.shown_hours(order_money.position_hours(position))
    assert shown is not None
    return LabourTimeRead(
        quantity=position.time_quantity, unit=position.time_unit,
        work_units_per_hour=position.work_units_per_hour, hours=shown,
    )


def job_read(
    db: Session, *, tenant_id: uuid.UUID, group_id: uuid.UUID, job_id: uuid.UUID, user_id: uuid.UUID,
    with_plate: bool = False,
) -> WorkshopJobRead:
    """P2. `with_plate` (only `GET /technician/jobs/{id}`; KAN-814 part 4a) adds the car's current
    plate while the car is in the house and the order open — an audited in-house read, not counted
    (ADR-085 amended); the answers of start, stop and «done» carry none, the phone keeps it."""

    job = get_job_or_404(db, tenant_id=tenant_id, job_id=job_id)
    order = get_order_or_404(db, tenant_id=tenant_id, order_id=job.service_order_id)
    db.refresh(order)
    positions = list(
        db.scalars(
            select(ServiceOrderPosition)
            .where(ServiceOrderPosition.job_id == job.id)
            .order_by(ServiceOrderPosition.sort_index, ServiceOrderPosition.id)
        )
    )
    now = utcnow()
    running = clocks.running_clocks(db, tenant_id=tenant_id, job_id=job.id)
    done_by = {p.done_by for p in positions if p.done_by is not None}
    labels: dict[uuid.UUID, str] = {}
    if done_by:
        _, labels = get_group_display_labels(
            db, group_id=group_id, dealership_id=tenant_id, dealership_ids=set(), user_ids=done_by
        )
    every = clocks.clocks_of_job(db, tenant_id=tenant_id, job_id=job.id)
    mine = [c for c in every if c.user_id == user_id]
    clocked: dict[uuid.UUID, Decimal] = {}
    counted: dict[uuid.UUID, Decimal] = {}
    for clock in every:
        clocked[clock.position_id] = clocked.get(clock.position_id, Decimal(0)) + clocks.clocked_minutes(clock, now=now)
        counted[clock.position_id] = counted.get(clock.position_id, Decimal(0)) + clocks.counted_minutes(clock, now=now)
    my_running = clocks.running_clock_of(db, tenant_id=tenant_id, user_id=user_id)
    car_here = any(stay.departed_at is None for stay in workshop_status.stays_of(db, order.id))
    plate = None
    if with_plate and car_here and order.state in OPEN_STATES:
        if order.vehicle_id is not None:
            plate = current_plates_in_house(
                db, actor_id=user_id, tenant_id=tenant_id, group_id=group_id, vehicle_ids=[order.vehicle_id]
            ).get(order.vehicle_id)
        else:
            # KAN-862: a car before its VIN — its configuration's plate, the workshop's own data.
            plate = configuration_plates(
                db, tenant_id=tenant_id, configuration_ids=[order.vehicle_configuration_id]
            ).get(order.vehicle_configuration_id)  # type: ignore[arg-type]
    return WorkshopJobRead(
        service_order_id=order.id,
        order_number=order.order_number,
        order_version=order.version,
        order_state=order.state,
        vehicle_id=order.vehicle_id,
        vehicle_label=order.vehicle_label,
        plate=plate,
        car_here=car_here,
        job_id=job.id,
        job_name=job.name,
        job_addition_number=job.addition_number,
        answer_state=job.answer_state,
        stopped=job.stopped_at is not None,
        positions=[
            WorkshopPositionRead(
                id=p.id,
                sort_index=p.sort_index,
                kind=p.kind,
                state=p.state,
                text=p.text,
                time=_time(p),
                check_needed=p.check_needed,
                done_at=p.done_at,
                done_by_label=labels.get(p.done_by) if p.done_by else None,
                clocked_now=[
                    ClockedPersonRead(user_id=c.user_id, label=c.user_label, started_at=c.started_at)
                    for c in running
                    if c.position_id == p.id
                ],
                clocked_minutes=clocked.get(p.id, Decimal(0)),
                counted_minutes=counted.get(p.id, Decimal(0)),
                # KAN-964 PR-7 (P7, check 124): the part's number and quantity, never its price.
                article=WorkshopArticleRead(
                    number=p.article_number or "", name=p.article_label or "", unit=p.unit_label or "",
                ) if p.kind is PositionKind.ARTICLE else None,
                quantity=p.quantity if p.kind is PositionKind.ARTICLE else None,
            )
            for p in positions
        ],
        my_clocks=[clock_read(db, c, now=now) for c in mine],
        my_running_clock=clock_read(db, my_running, now=now) if my_running is not None else None,
        failed_check=_failed_check(db, order),
    )


def _failed_check(db: Session, order: ServiceOrder) -> WorkshopFailedCheckRead | None:
    """KAN-888 (decision 58): the order's latest check while it failed and the fail is still open —
    «Kontrolle nicht bestanden», the desk's mark (`workshop_status.quality_check_failed`, KAN-891) —
    so the technician reads its note in full here (the notice carries only the first 63 characters)
    through the whole rework: his clock, the work done again, the wait for the new check (Anto,
    2026-12-01, KAN-888 option A). A pass, or the customer's no or stop on the work it judged, ends
    it and P2 shows none."""

    if not workshop_status.quality_check_failed(db, order):
        return None
    check = workshop_status.latest_check(db, order)
    if check is None or check.passed or check.note is None:  # an open fail is the latest check, failed
        return None
    return WorkshopFailedCheckRead(
        note=check.note, checked_by_label=check.checked_by_label, checked_at=check.checked_at
    )


def corrected_clock_reads(db: Session, clock_list: list[ServiceOrderClock]) -> list[CorrectedClockRead]:
    """Clocks with their corrections (check 31: the old value stays visible)."""

    corrections = clock_corrections.corrections_of(db, [clock.id for clock in clock_list])
    now = utcnow()
    return [
        CorrectedClockRead(
            **clock_read(db, clock, now=now).model_dump(),
            corrections=[ClockCorrectionRead.model_validate(row, from_attributes=True) for row in corrections[clock.id]],
        )
        for clock in clock_list
    ]


def order_clocks(db: Session, *, tenant_id: uuid.UUID, order_id: uuid.UUID) -> list[OrderClockRead]:
    """Every clock of the order, oldest first, with its corrections and its counted-time factor
    (D3 «Arbeit & Zeit»; the desk's read only)."""

    rows = list(
        db.scalars(
            select(ServiceOrderClock)
            .where(ServiceOrderClock.tenant_id == tenant_id, ServiceOrderClock.service_order_id == order_id)
            .order_by(ServiceOrderClock.started_at, ServiceOrderClock.id)
        )
    )
    return order_clock_reads(db, rows)


def order_clock_reads(db: Session, clock_list: list[ServiceOrderClock]) -> list[OrderClockRead]:
    """The desk's clocks: each corrected clock with the factor taken at its start."""

    return [
        OrderClockRead(
            **read.model_dump(), counted_time_factor=clock.counted_time_factor,
            recorded_by_label=clock.recorded_by_label, recorded_at=clock.recorded_at,
            recorded_reason=clock.recorded_reason,
        )
        for clock, read in zip(clock_list, corrected_clock_reads(db, clock_list), strict=True)
    ]
