"""The money of a workshop order (KAN-810; ADR-212, ADR-215; checks 12, 47).

Every figure comes from the one money calculation in `app.core.money`:

- a position's **unit price** is a `Price` — the amount as typed, net or
  gross, at the VAT rate it was typed under; the other figure follows
  (decision 15);
- a labour position **by time** is a `MoneyLine` of its hours at the hourly
  price: the hours are exact (`labour_hours`: 9 AW at 12 per hour is ¾ h),
  so the amount is hours × the hourly rate, whatever unit shows the time
  (ruling 183). A **fixed-price** labour position is one line of one at its
  price. A text position carries no money. An **article** position (KAN-964
  PR-4) is a `MoneyLine` of its quantity in the article's unit at its price per
  unit;
- the order's **total** is `payer_totals` per payer (the billing category;
  one in this slice), in two parts: the jobs already accepted, and the jobs
  still open (draft or waiting for the answer). A declined job counts in
  neither.

Pure: no database. The service hands the rows in.
"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Iterable, Mapping
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

from app.aftersales.models.service_order import (
    JobAnswerState,
    LabourTimeUnit,
    PositionKind,
    ServiceOrderJob,
    ServiceOrderJobAnswerLine,
    ServiceOrderPosition,
)
from app.core.money import MoneyLine, PayerTotal, Price, PriceEntry, labour_hours, payer_totals, to_rappen

_HOURS_SHOWN = Decimal("0.0001")


def position_hours(position: ServiceOrderPosition) -> Fraction | None:
    """The position's time in hours, exact, from the unit it was typed in."""

    if position.time_quantity is None or position.time_unit is None:
        return None
    if position.time_unit is LabourTimeUnit.WORK_UNITS:
        assert position.work_units_per_hour is not None, "a time in work units keeps its work units per hour"
        return labour_hours(position.time_quantity, position.work_units_per_hour)
    return Fraction(position.time_quantity)


def shown_hours(hours: Fraction | None) -> Decimal | None:
    """Hours as a screen shows them beside a time typed in work units: four decimals."""

    if hours is None:
        return None
    return (Decimal(hours.numerator) / Decimal(hours.denominator)).quantize(_HOURS_SHOWN, rounding=ROUND_HALF_UP)


def position_price(position: ServiceOrderPosition) -> Price | None:
    if position.unit_price is None or position.price_entered is None or position.vat_rate is None:
        return None
    return Price(amount=position.unit_price, entered=position.price_entered, vat_rate=position.vat_rate)


def position_line(
    position: ServiceOrderPosition, *, payer: str, billed_minutes: Decimal | None = None
) -> MoneyLine | None:
    """The position as a money line, or None for text and an unpriced position. A labour
    position by time whose time to bill is chosen (KAN-816, table 3.3: «the quantity is then
    locked») counts `billed_minutes`, not its offered time."""

    price = position_price(position)
    if price is None or position.kind is PositionKind.TEXT:
        return None
    if position.kind is PositionKind.ARTICLE:
        assert position.quantity is not None, "an article line keeps its quantity"
        return MoneyLine(quantity=position.quantity, price=price, payer=payer)
    if position.kind is PositionKind.LABOUR_TIME:
        if billed_minutes is not None:
            return MoneyLine(quantity=Fraction(billed_minutes) / 60, price=price, payer=payer)
        hours = position_hours(position)
        if hours is None:
            return None
        return MoneyLine(quantity=hours, price=price, payer=payer)
    return MoneyLine(quantity=1, price=price, payer=payer)


def kept_line(line: ServiceOrderJobAnswerLine, *, payer: str) -> MoneyLine | None:
    """A line kept with an answer (ADR-278 (1)) as the exact money line it was, from its figures as
    typed — what `position_line` made of the position then (KAN-1005 PR-6: what was agreed, summed
    by the one money calculation, never from the kept line's rounded figures)."""

    if line.kind is PositionKind.TEXT or line.unit_price is None or line.price_entered is None or line.vat_rate is None:
        return None
    price = Price(amount=line.unit_price, entered=line.price_entered, vat_rate=line.vat_rate)
    if line.kind is PositionKind.ARTICLE:
        assert line.quantity is not None, "a kept article line keeps its quantity"
        return MoneyLine(quantity=line.quantity, price=price, payer=payer)
    if line.kind is not PositionKind.LABOUR_TIME:
        return MoneyLine(quantity=1, price=price, payer=payer)
    if line.quantity is None or line.time_unit is None:
        return None
    if line.time_unit is LabourTimeUnit.WORK_UNITS:
        assert line.work_units_per_hour is not None, "a time in work units keeps its work units per hour"
        return MoneyLine(quantity=labour_hours(line.quantity, line.work_units_per_hour), price=price, payer=payer)
    return MoneyLine(quantity=Fraction(line.quantity), price=price, payer=payer)


@dataclasses.dataclass(frozen=True)
class LineFigures:
    """A position's line amount net and gross, to the Rappen, for the screen.
    The order's total never adds these up: it is `payer_totals` on the exact lines."""

    net: Decimal
    gross: Decimal


def line_figures(line: MoneyLine | None) -> LineFigures | None:
    if line is None:
        return None
    exact_net = line.net
    exact_gross = Fraction(line.quantity) * line.price.gross
    return LineFigures(net=to_rappen(exact_net), gross=to_rappen(exact_gross))


def unit_price_figures(price: Price | None) -> tuple[Decimal, Decimal] | None:
    """(net, gross) per unit as shown: the typed one as typed, the other to four decimals."""

    if price is None:
        return None
    return price.shown(PriceEntry.NET), price.shown(PriceEntry.GROSS)


_ACCEPTED = frozenset({JobAnswerState.ACCEPTED})
_OPEN = frozenset({JobAnswerState.DRAFT, JobAnswerState.WAITING})


@dataclasses.dataclass(frozen=True)
class OrderTotals:
    """The order's total in two parts (exit criterion 4): what the customer
    has accepted, and what is still open. Each part holds one total per payer."""

    accepted: tuple[PayerTotal, ...]
    open: tuple[PayerTotal, ...]


def order_totals(
    jobs: Iterable[ServiceOrderJob],
    positions: Iterable[ServiceOrderPosition],
    *,
    cash_rounding: Decimal,
    billed_minutes: Mapping[uuid.UUID, Decimal] | None = None,
) -> OrderTotals:
    """`billed_minutes`: the chosen time to bill per position (KAN-816), so the order's total
    and the package's are one to the Rappen (check 14). A job's amount for the customer's
    answer (`job_amount`, ruling 30) never reads it."""

    billed_minutes = billed_minutes or {}
    job_list = list(jobs)
    state_of = {job.id: job.answer_state for job in job_list}
    payer_of = {job.id: job.billing_category.value for job in job_list}
    accepted: list[MoneyLine] = []
    still_open: list[MoneyLine] = []
    position_list = list(positions)
    by_id = {position.id: position for position in position_list}
    for position in position_list:
        line = position_line(position, payer=payer_of[position.job_id], billed_minutes=billed_minutes.get(position.id))
        if line is None:
            continue
        state = state_of[position.job_id]
        if state in _ACCEPTED:
            accepted.append(line)
        elif state in _OPEN:
            still_open.append(line)
            # KAN-1005 PR-6: a copy asking a change of an accepted line adds only what it costs
            # more — on a yes it replaces that line, so the line's own amount is taken off here.
            # The order's own arithmetic: on a yes the line goes from what it counts now (a chosen
            # time to bill included) to the copy at its offered figures (the yes reopens that time).
            replaced = by_id.get(position.replaces_position_id) if position.replaces_position_id else None
            if replaced is not None and state_of.get(replaced.job_id) in _ACCEPTED:
                was = position_line(replaced, payer=payer_of[replaced.job_id],
                                    billed_minutes=billed_minutes.get(replaced.id))
                if was is not None:
                    still_open.append(dataclasses.replace(was, quantity=-Fraction(was.quantity)))
    return OrderTotals(
        accepted=tuple(payer_totals(accepted, cash_rounding=cash_rounding).values()),
        open=tuple(payer_totals(still_open, cash_rounding=cash_rounding).values()),
    )


@dataclasses.dataclass(frozen=True)
class JobAmount:
    """A job's amount as the customer says yes to it (KAN-811, ruling 30): its net sum
    and its total incl. VAT, to the Rappen, before the cash rounding (which belongs to
    the payer's total, never to a job)."""

    net: Decimal
    gross: Decimal


def job_amount(job: ServiceOrderJob, positions: Iterable[ServiceOrderPosition]) -> JobAmount | None:
    """The job's amount, or None while no position of it carries a price (ruling 167)."""

    lines = [
        line
        for position in positions
        if position.job_id == job.id
        and (line := position_line(position, payer=job.billing_category.value)) is not None
    ]
    if not lines:
        return None
    (total,) = payer_totals(lines, cash_rounding=Decimal("0.01")).values()
    return JobAmount(net=total.net, gross=total.total)
