"""The technician's day on his phone (KAN-814 part 4a; P1; criterion 1).

P1, «Meine Arbeiten»: his running clock, and his jobs of today — the jobs of the
work bookings of today that hold his planner person (read from Aftersales' own
projection `service_order_booking`, never from planning), the jobs he has clocked
on today, and the job his clock runs on. Each job is a card: the order, the car
(make and model; its plate when the car is in the house), the job, his planned
times and workplace of today, whether the customer accepted it, whether his clock
runs on it, the labour positions open and done. No price anywhere (decision 7).

The search (criterion 1: «any job of a car in the house found by plate or order
number») reads the jobs of the cars in the house — a running stay at the Betrieb
with an open order — whose order number or current plate contains the query.

**Plates** (ADR-085 amended, Anto, 2026-11-30): only a car in the house gets one,
through `vehicle.public.current_plates_in_house` — audited per car, not counted
toward the per-user limit; a search hands out only the cars whose plate matches.
That read commits its audit rows (its own transaction; ADR-047 pattern B).
A car before its VIN (KAN-862, ADR-242) has no record and no register entry: its plate is the
one its configuration holds — the workshop's own data, read without the register's audit, by
which the search finds it too.

«Today» is the Europe/Zurich day.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.order_planning import OrderBookingKind, OrderBookingStatus, ServiceOrderBooking
from app.aftersales.models.service_clock import ServiceOrderClock
from app.aftersales.models.service_order import (
    PositionKind,
    PositionState,
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderPosition,
    ServiceOrderState,
    live_job,
)
from app.aftersales.models.service_stay import ServiceOrderStay, ServiceStay
from app.aftersales.schemas.workshop import PlannedSlotRead, WorkshopJobCardRead
from app.aftersales.services import clocks
from app.aftersales.services.car_before_vin import configuration_plates, normalised_plate
from app.aftersales.services.service_order import OPEN_STATES
from app.core.base import utcnow
from app.core.relative_dates import session_zone
from app.planning.public import person_of_user
from app.vehicle.public import current_plates_in_house

_LABOUR = (PositionKind.LABOUR_FIXED, PositionKind.LABOUR_TIME)
# The shortest query the search answers: one letter would list nearly every car of the house.
MIN_QUERY = 2


@dataclass(frozen=True)
class PlannedSlot:
    starts_at: dt.datetime
    ends_at: dt.datetime
    workplace_label: str | None


@dataclass
class JobCard:
    job: ServiceOrderJob
    order: ServiceOrder
    car_here: bool
    plate: str | None = None
    planned: list[PlannedSlot] = field(default_factory=list)
    my_clock_running_since: dt.datetime | None = None
    labour_open: int = 0
    labour_done: int = 0


def _day_bounds(now: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    zone = session_zone()
    day = now.astimezone(zone).date()
    start = dt.datetime.combine(day, dt.time(0), tzinfo=zone)
    return start.astimezone(dt.UTC), (start + dt.timedelta(days=1)).astimezone(dt.UTC)


def _car_here_by_order(db: Session, order_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    if not order_ids:
        return set()
    return set(
        db.scalars(
            select(ServiceOrderStay.service_order_id)
            .join(ServiceStay, ServiceStay.id == ServiceOrderStay.stay_id)
            .where(ServiceOrderStay.service_order_id.in_(order_ids), ServiceStay.departed_at.is_(None))
        )
    )


def _cards(db: Session, job_ids: list[uuid.UUID]) -> dict[uuid.UUID, JobCard]:
    if not job_ids:
        return {}
    rows = db.execute(
        select(ServiceOrderJob, ServiceOrder)
        .join(ServiceOrder, ServiceOrder.id == ServiceOrderJob.service_order_id)
        .where(ServiceOrderJob.id.in_(job_ids), ServiceOrder.state != ServiceOrderState.CANCELLED, live_job())
    ).all()
    here = _car_here_by_order(db, [order.id for _, order in rows])
    cards = {job.id: JobCard(job=job, order=order, car_here=order.id in here) for job, order in rows}
    for position in db.scalars(
        select(ServiceOrderPosition).where(
            ServiceOrderPosition.job_id.in_(list(cards)), ServiceOrderPosition.kind.in_(_LABOUR)
        )
    ):
        card = cards[position.job_id]
        if position.state is PositionState.DONE:
            card.labour_done += 1
        else:
            card.labour_open += 1
    return cards


def _with_plates(
    db: Session,
    cards: list[JobCard],
    *,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
) -> dict[uuid.UUID, str]:
    """Plates of the cars in the house among `cards` (ADR-085 amended): audited, not counted."""

    here = [card for card in cards if card.car_here and card.order.state in OPEN_STATES]
    in_house = [card.order.vehicle_id for card in here if card.order.vehicle_id is not None]
    plates = (
        current_plates_in_house(db, actor_id=user_id, tenant_id=tenant_id, group_id=group_id, vehicle_ids=in_house)
        if in_house
        else {}
    )
    before_vin = configuration_plates(
        db, tenant_id=tenant_id,
        configuration_ids=[card.order.vehicle_configuration_id for card in here if card.order.vehicle_id is None],
    )
    for card in here:
        card.plate = _plate_of(card.order, plates, before_vin)
    return plates


def _plate_of(
    order: ServiceOrder, plates: dict[uuid.UUID, str], before_vin: dict[uuid.UUID, str]
) -> str | None:
    if order.vehicle_id is not None:
        return plates.get(order.vehicle_id)
    return before_vin.get(order.vehicle_configuration_id) if order.vehicle_configuration_id else None


def _sort_key(card: JobCard) -> tuple[bool, dt.datetime, str, int]:
    first = min((slot.starts_at for slot in card.planned), default=None)
    return (
        first is None,
        first or dt.datetime.max.replace(tzinfo=dt.UTC),
        card.order.order_number,
        card.job.sort_index,
    )


@dataclass(frozen=True)
class MyDay:
    running: ServiceOrderClock | None
    cards: list[JobCard]


def my_day(db: Session, *, tenant_id: uuid.UUID, group_id: uuid.UUID, user_id: uuid.UUID) -> MyDay:
    """P1: his running clock and his jobs of today (planned for him, clocked by him today, or
    where his clock runs), sorted by his first planned start, the unplanned last."""

    now = utcnow()
    day_start, day_end = _day_bounds(now)
    running = clocks.running_clock_of(db, tenant_id=tenant_id, user_id=user_id)
    planned: dict[uuid.UUID, list[PlannedSlot]] = {}
    person = person_of_user(db, dealership_id=tenant_id, user_id=user_id)
    if person is not None:
        mine = str(person.resource_id)
        for booking in db.scalars(
            select(ServiceOrderBooking).where(
                ServiceOrderBooking.tenant_id == tenant_id,
                ServiceOrderBooking.kind == OrderBookingKind.WORK,
                ServiceOrderBooking.status == OrderBookingStatus.BOOKED,
                ServiceOrderBooking.job_id.is_not(None),
                ServiceOrderBooking.starts_at < day_end,
                ServiceOrderBooking.ends_at > day_start,
            )
        ):
            if not any(r.get("resourceId") == mine for r in booking.resources):
                continue
            workplace = next((r.get("label") for r in booking.resources if r.get("kind") == "workplace"), None)
            assert booking.job_id is not None
            planned.setdefault(booking.job_id, []).append(
                PlannedSlot(starts_at=booking.starts_at, ends_at=booking.ends_at, workplace_label=workplace or None)
            )
    clocked_today = set(
        db.scalars(
            select(ServiceOrderClock.job_id).where(
                ServiceOrderClock.tenant_id == tenant_id,
                ServiceOrderClock.user_id == user_id,
                ServiceOrderClock.started_at >= day_start,
                ServiceOrderClock.started_at < day_end,
            )
        )
    )
    job_ids = list(dict.fromkeys([*planned, *clocked_today, *([running.job_id] if running else [])]))
    cards = _cards(db, job_ids)
    for job_id, slots in planned.items():
        if job_id in cards:
            cards[job_id].planned = sorted(slots, key=lambda slot: slot.starts_at)
    if running is not None and running.job_id in cards:
        cards[running.job_id].my_clock_running_since = running.started_at
    ordered = sorted(cards.values(), key=_sort_key)
    _with_plates(db, ordered, tenant_id=tenant_id, group_id=group_id, user_id=user_id)
    return MyDay(running=running, cards=ordered)


def search_in_house(
    db: Session, *, tenant_id: uuid.UUID, group_id: uuid.UUID, user_id: uuid.UUID, query: str
) -> list[JobCard]:
    """Criterion 1: the jobs of the cars in the house (a running stay at the Betrieb, an open
    order) whose order number or current plate contains `query` (spaces and case ignored).
    A query shorter than `MIN_QUERY` answers nothing.

    Plates read out (purpose `workshop_search`): those that match, and those of the cars whose
    order number matches — a query common to every order number («SA», «2026») therefore shows
    every plate of the house, as P1 may (ADR-085 amended)."""

    wanted = "".join(query.split()).upper()
    if len(wanted) < MIN_QUERY:
        return []
    in_house = db.execute(
        select(ServiceOrder.id, ServiceOrder.vehicle_id, ServiceOrder.vehicle_configuration_id, ServiceOrder.order_number)
        .join(ServiceOrderStay, ServiceOrderStay.service_order_id == ServiceOrder.id)
        .join(ServiceStay, ServiceStay.id == ServiceOrderStay.stay_id)
        .where(
            ServiceOrder.tenant_id == tenant_id,
            ServiceOrder.state.in_(OPEN_STATES),
            ServiceStay.departed_at.is_(None),
        )
        .distinct()
    ).all()
    by_number = {row.id for row in in_house if wanted in "".join(row.order_number.split()).upper()}
    with_record = [row for row in in_house if row.vehicle_id is not None]
    # Vehicle compares the plates: of the cars not found by number only the matching are read out.
    others = [row.vehicle_id for row in with_record if row.id not in by_number]
    plate_hits = (
        current_plates_in_house(
            db, actor_id=user_id, tenant_id=tenant_id, group_id=group_id, searched=True,
            vehicle_ids=others, matching=wanted,
        )
        if others
        else {}
    )
    number_cars = {row.vehicle_id for row in with_record if row.id in by_number} - plate_hits.keys()
    plates = plate_hits | (
        current_plates_in_house(
            db, actor_id=user_id, tenant_id=tenant_id, group_id=group_id, searched=True, vehicle_ids=list(number_cars),
        )
        if number_cars
        else {}
    )
    # KAN-862: a car before its VIN is found by its configuration's plate, the workshop's own data.
    before_vin = configuration_plates(
        db, tenant_id=tenant_id,
        configuration_ids=[row.vehicle_configuration_id for row in in_house if row.vehicle_id is None],
    )
    before_vin_hits = {cid for cid, plate in before_vin.items() if wanted in normalised_plate(plate)}
    # A car's other order is found only by its own number or by the car's plate (never by a sister order's number).
    found = [
        row.id
        for row in in_house
        if row.id in by_number
        or (row.vehicle_id is not None and row.vehicle_id in plate_hits)
        or (row.vehicle_id is None and row.vehicle_configuration_id in before_vin_hits)
    ]
    if not found:
        return []
    job_ids = list(db.scalars(select(ServiceOrderJob.id).where(ServiceOrderJob.service_order_id.in_(found), live_job())))
    cards = list(_cards(db, job_ids).values())
    running = clocks.running_clock_of(db, tenant_id=tenant_id, user_id=user_id)
    for card in cards:
        card.plate = _plate_of(card.order, plates, before_vin)
        if running is not None and card.job.id == running.job_id:
            card.my_clock_running_since = running.started_at
    return sorted(cards, key=lambda card: (card.order.order_number, card.job.sort_index))


def card_read(card: JobCard) -> WorkshopJobCardRead:
    return WorkshopJobCardRead(
        job_id=card.job.id,
        job_name=card.job.name,
        job_addition_number=card.job.addition_number,
        service_order_id=card.order.id,
        order_number=card.order.order_number,
        order_state=card.order.state,
        vehicle_id=card.order.vehicle_id,
        vehicle_label=card.order.vehicle_label,
        plate=card.plate,
        car_here=card.car_here,
        answer_state=card.job.answer_state,
        stopped=card.job.stopped_at is not None,
        planned=[
            PlannedSlotRead(starts_at=slot.starts_at, ends_at=slot.ends_at, workplace_label=slot.workplace_label)
            for slot in card.planned
        ],
        my_clock_running_since=card.my_clock_running_since,
        labour_open=card.labour_open,
        labour_done=card.labour_done,
    )
