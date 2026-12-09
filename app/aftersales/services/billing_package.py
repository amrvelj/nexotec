"""What the billing package keeps beside its money (KAN-964 criterion 7; ADR-278 (4), ADR-327;
slice 1 check 54): each line's quantity in its unit, the date of the work (Anto's D1 = A) and the
car's mileage at «Rechnungsbereit». Split from `billing.py` (KAN-617's size ratchet); `billing`
builds the package with these.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from fractions import Fraction
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.aftersales.models.service_clock import ServiceOrderClock
from app.aftersales.models.service_order import LabourTimeUnit, PositionKind, ServiceOrder, ServiceOrderPosition
from app.aftersales.models.service_stay import ServiceStay

_QUANTITY = Decimal("0.0001")


def billed_quantity(position: ServiceOrderPosition, minutes: Decimal | None) -> tuple[Decimal | None, str | None]:
    """The line's quantity as billed and its unit: a position by time in the unit it was entered
    in (hours, or work units at its AW per hour), from the billed `minutes`; a fixed price is one
    piece; a text has none."""

    if position.kind is PositionKind.LABOUR_FIXED:
        return Decimal(1), "piece"
    if position.kind is not PositionKind.LABOUR_TIME or minutes is None or position.time_unit is None:
        return None, None
    hours = Fraction(minutes) / 60
    if position.time_unit is LabourTimeUnit.WORK_UNITS and position.work_units_per_hour is not None:
        hours *= Fraction(position.work_units_per_hour)
    return (Decimal(hours.numerator) / Decimal(hours.denominator)).quantize(_QUANTITY), position.time_unit.value


_ZURICH = ZoneInfo("Europe/Zurich")


def work_date_of(db: Session, *, order: ServiceOrder, billed_job_ids: set[uuid.UUID],
                 positions: list[ServiceOrderPosition], now: dt.datetime) -> dt.date:
    """D1 = A (Anto, 2026-12-08): «the date of the work» is the day the work was finished — the
    latest «done» or clock end of the billed work, else the «Rechnungsbereit» day; the
    Europe/Zurich calendar day."""

    billed = billed_job_ids
    ends = [p.done_at for p in positions if p.job_id in billed and p.done_at is not None]
    if billed:
        clock_end = db.scalar(
            select(func.max(ServiceOrderClock.stopped_at)).where(
                ServiceOrderClock.service_order_id == order.id, ServiceOrderClock.job_id.in_(billed)
            )
        )
        if clock_end is not None:
            ends.append(clock_end)
    finished = max(_aware(e) for e in ends) if ends else _aware(now)
    return finished.astimezone(_ZURICH).date()


def _aware(moment: dt.datetime) -> dt.datetime:
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=dt.UTC)


def mileage_of(stays: list[ServiceStay]) -> int | None:
    """Check 54, «the car with its mileage as it was at that moment»: the order's latest reading at
    «Rechnungsbereit» — its latest stay's departure reading when the car has left, else that
    stay's arrival reading. `stays`: the order's stays, latest arrival last."""

    if not stays:
        return None
    latest = stays[-1]
    return latest.departure_mileage if latest.departure_mileage is not None else latest.arrival_mileage
