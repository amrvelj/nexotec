"""«Rechnungsbereit» (KAN-816, ADR-246; build slice 1, sections 3.3 and 3.7, D11; checks 14, 35-38, 43).

**The review** (`review`) is one function that returns every stop and every warning at once;
the dialog D11 and `POST …/ready-for-billing` both use it, so the screen never shows less than
the refusal says.

- *Stops* (decision 72; ruling 185): no job accepted; a job waits for the answer; hours of a
  stopped job not decided; a clock runs; the car not received; work not done, or the check open;
  a position by time without a chosen time. The eighth, «the VIN is missing», comes with
  KAN-862 (an order cannot exist without its car's VIN until then; ruling 185). An invoice
  recipient without payment terms no longer stops (ruling 186).
- *Warnings*: counted time above the offered time; the customer's total above the order's cost
  ceiling «Kostendach»; an accepted job without a position (check 36).

**The time to bill** of a labour position by time (`choose_time`, `reopen_time`): the counted
time, the counted time without what came after the latest failed check, the offered time, or a
typed time; the two counted proposals are rounded up to O17's step where it is set (ruling 179,
check 43). While chosen, the position's time is locked (`refuse_time_locked`); a clock corrected
on the position reopens the choice (decision 81, `reopen_after_correction`).

**The money** (`billing_totals`): the billed jobs are the accepted ones (a job stopped «hours
billed» stays accepted with what was done); a position by time counts its chosen time, else —
before a choice, in the dialog's preview — its offered time. One function for the tab and the
package, so both show the same total to the Rappen (check 14).

**Payment terms** (`payment_terms`, decision 74): with a Kreditsperre of the invoice recipient
«at pick-up» (`on_delivery`, «Bei Abholung»), locked (ruling 1, check 38); else the terms typed
on the order; else the invoice recipient's own; else the Betrieb's default number of days, «aus
Betriebsvorgabe» (ruling 186).

**Confirming** (`make_ready_for_billing`) refuses with every open stop, else stores the package
(never changed afterwards), freezes the order and states `aftersales.service_order.ready_for_billing`
with the package in the same transaction (the order's one payload shape, ADR-202). Nothing
consumes it yet; Finance will.

**Versions and taking back** (KAN-964; ruling 207, ADR-278 (5)/(6), checks 53, 54): each
«Rechnungsbereit» makes the order's next numbered package version. `take_back` returns a ready
order to «accepted» with a reason, while no invoice exists; the version stays, marked taken back
(`service_order_billing_withdrawal`), and the fact `…service_order.ready_for_billing_taken_back`
names it. Finance's call down `record_invoice_issued` (`aftersales.public`) says an invoice was
issued from a version; from then on taking back is refused and only a credit note corrects. Every
package table refuses UPDATE and DELETE in the database (ADR-276).

**The complete package** (KAN-964 criterion 7; ADR-278 (4), ADR-327; check 54, slice 2 check 135):
each version also keeps the day the work was finished (`work_date_of`, D1 = A), the invoice
recipient's address as it is then (billing if usable, else domicile, else «keine Adresse» — the
review warns `…_recipient_without_address`; D2 = A), the car (its record and VIN, and the order's latest mileage
reading then: the latest stay's departure reading, else its arrival reading; the plate waits for
Anto's decision on ADR-085, KAN-964 D4) and per line the
quantity, its unit, the article and the cost (both null until the article position, criterion 1).
Values, never links: changing the contact or the car afterwards changes no version.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import math
import uuid
from decimal import Decimal
from fractions import Fraction
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.aftersales.models.service_billing import (
    PaymentTermsSource,
    ServiceOrderBillingInvoice,
    ServiceOrderBillingPackage,
    ServiceOrderBillingWithdrawal,
    ServiceOrderTimeToBill,
    TimeToBillChoice,
)
from app.aftersales.models.service_clock import ServiceOrderClock
from app.aftersales.models.service_order import (
    JobAnswerState,
    LabourTimeUnit,
    OrderPaymentTerms,
    PositionKind,
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderPosition,
    ServiceOrderQualityCheck,
    ServiceOrderState,
    live_job,
)
from app.aftersales.models.service_stay import ServiceStay
from app.aftersales.services import order_money, workshop_status
from app.aftersales.services.billing_settings import billing_step_minutes
from app.aftersales.services.clocks import counted_minutes
from app.aftersales.services.service_order import publish_order_fact, record_order_change, refuse_frozen
from app.contact.public import InvoiceAddress, contact_display_name, get_contact_or_404, invoice_address
from app.core.base import utcnow
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.money import MoneyLine, PayerTotal, PriceEntry, payer_totals, to_rappen
from app.platform.public import (
    get_active_user_acting_in,
    get_dealership_cash_rounding,
    get_dealership_payment_terms_days,
)
from app.vehicle.public import get_vehicle_summaries

READY_FOR_BILLING_EVENT = "aftersales.service_order.ready_for_billing"
# KAN-964 (ruling 207; slice 2, section 6: «release taken back» with its reason, finding T9).
TAKEN_BACK_EVENT = "aftersales.service_order.ready_for_billing_taken_back"
NOT_READY = "service_order_not_ready_for_billing"
# KAN-964: the order names a vehicle record Vehicle cannot read (a dangling reference).
VEHICLE_RECORD_MISSING = "service_order_billing_vehicle_record_missing"
PAYER = "customer"
_MINUTES = Decimal("0.01")
_MAX_TYPED_MINUTES = Decimal(100000)

# The stops of section 3.7, in the order the dialog lists them.
STOP_VIN_MISSING = "service_order_billing_vin_missing"
STOP_NO_JOB_ACCEPTED = "service_order_billing_no_job_accepted"
STOP_JOB_WAITS = "service_order_billing_job_waits_for_answer"
STOP_STOPPED_HOURS_OPEN = "service_order_billing_stopped_hours_not_decided"
STOP_CLOCK_RUNS = "service_order_billing_clock_running"
STOP_CAR_NOT_RECEIVED = "service_order_billing_car_not_received"
STOP_WORK_NOT_DONE = "service_order_billing_work_not_done"
STOP_CHECK_OPEN = "service_order_billing_check_open"
STOP_TIME_NOT_CHOSEN = "service_order_billing_time_not_chosen"
# The warnings (check 36).
WARN_COUNTED_ABOVE_OFFERED = "service_order_billing_counted_above_offered"
WARN_ABOVE_COST_CEILING = "service_order_billing_above_cost_ceiling"
WARN_JOB_WITHOUT_POSITION = "service_order_billing_job_without_position"
# KAN-964 (D2 = A): the invoice recipient has neither a usable billing nor a domicile address.
WARN_RECIPIENT_WITHOUT_ADDRESS = "service_order_billing_recipient_without_address"

_SENTENCES = {
    STOP_VIN_MISSING: "The car's VIN is missing.",
    STOP_NO_JOB_ACCEPTED: "No job of the order is accepted.",
    STOP_JOB_WAITS: "A job waits for the customer's answer.",
    STOP_STOPPED_HOURS_OPEN: "Whether the hours of a stopped job are billed is not decided.",
    STOP_CLOCK_RUNS: "A clock is running on the order.",
    STOP_CAR_NOT_RECEIVED: "The car has not been received.",
    STOP_WORK_NOT_DONE: "Work on the order is not done.",
    STOP_CHECK_OPEN: "The quality check is open.",
    STOP_TIME_NOT_CHOSEN: "A position by time has no chosen time to bill.",
    WARN_COUNTED_ABOVE_OFFERED: "The counted time is above the offered time.",
    WARN_ABOVE_COST_CEILING: "The customer's total is above the order's cost ceiling.",
    WARN_JOB_WITHOUT_POSITION: "An accepted job has no position.",
    WARN_RECIPIENT_WITHOUT_ADDRESS: "The invoice recipient has no address: the package will say «keine Adresse».",
}


@dataclasses.dataclass(frozen=True)
class Finding:
    code: str
    message: str
    job_ids: tuple[uuid.UUID, ...] = ()
    position_ids: tuple[uuid.UUID, ...] = ()

    def as_details(self) -> dict[str, Any]:
        return {
            "reason": self.code,
            "message": self.message,
            "jobIds": [str(i) for i in self.job_ids],
            "positionIds": [str(i) for i in self.position_ids],
        }


def _finding(code: str, *, jobs: list[uuid.UUID] | None = None, positions: list[uuid.UUID] | None = None) -> Finding:
    return Finding(code=code, message=_SENTENCES[code], job_ids=tuple(jobs or ()), position_ids=tuple(positions or ()))


@dataclasses.dataclass(frozen=True)
class PaymentTerms:
    code: OrderPaymentTerms | None
    days: int | None
    source: PaymentTermsSource
    locked: bool
    # The invoice recipient's own terms, and the order's typed ones (decision 74: shown beside).
    contact_code: OrderPaymentTerms | None
    order_code: OrderPaymentTerms | None


@dataclasses.dataclass(frozen=True)
class TimeFacts:
    """A labour position by time, as the dialog shows its choice (minutes, two decimals)."""

    position: ServiceOrderPosition
    job: ServiceOrderJob
    offered: Decimal
    counted: Decimal
    counted_before_fail: Decimal | None
    proposal_counted: Decimal
    proposal_counted_before_fail: Decimal | None
    chosen: ServiceOrderTimeToBill | None


@dataclasses.dataclass(frozen=True)
class Review:
    stops: tuple[Finding, ...]
    warnings: tuple[Finding, ...]


@dataclasses.dataclass(frozen=True)
class BillingFacts:
    order: ServiceOrder
    jobs: list[ServiceOrderJob]
    positions: list[ServiceOrderPosition]
    times: list[TimeFacts]
    totals: PayerTotal | None
    terms: PaymentTerms
    review: Review
    step_minutes: int | None
    failed_check_at: dt.datetime | None
    # KAN-964 (D2 = A): where an invoice would go now; None → «keine Adresse».
    address: InvoiceAddress | None


# --- the time to bill -------------------------------------------------------------------------


def _round_up(minutes: Decimal, step: int | None) -> Decimal:
    """Ruling 179: rounded up to the step where one is set; else exact (check 43)."""

    if step is None or minutes <= 0:
        return minutes.quantize(_MINUTES)
    return Decimal(math.ceil(minutes / step) * step).quantize(_MINUTES)


def _offered_minutes(position: ServiceOrderPosition) -> Decimal:
    hours = order_money.position_hours(position)
    if hours is None:
        return Decimal("0.00")
    exact = hours * 60
    return (Decimal(exact.numerator) / Decimal(exact.denominator)).quantize(_MINUTES)


def _counted_before(clock: ServiceOrderClock, cut: dt.datetime, now: dt.datetime) -> Decimal:
    """What of the clock was counted before `cut` (a clock running through it is cut there)."""

    if clock.started_at >= cut:
        return Decimal("0.00")
    end = min(clock.stopped_at or now, cut)
    clipped = dataclasses.replace(_ClockSpan.of(clock), stopped_at=end)
    return counted_minutes(clipped, now=now)  # type: ignore[arg-type]


@dataclasses.dataclass(frozen=True)
class _ClockSpan:
    """The parts of a clock `counted_minutes` reads, so a span can be cut without touching the row."""

    started_at: dt.datetime
    stopped_at: dt.datetime | None
    counted_time_factor: Decimal | None

    @classmethod
    def of(cls, clock: ServiceOrderClock) -> _ClockSpan:
        return cls(clock.started_at, clock.stopped_at, clock.counted_time_factor)


def latest_failed_check_at(db: Session, order: ServiceOrder) -> dt.datetime | None:
    return db.scalar(
        select(ServiceOrderQualityCheck.checked_at)
        .where(ServiceOrderQualityCheck.service_order_id == order.id, ServiceOrderQualityCheck.passed.is_(False))
        .order_by(ServiceOrderQualityCheck.checked_at.desc(), ServiceOrderQualityCheck.id.desc())
        .limit(1)
    )


def latest_failed_check_at_of(checks: list[ServiceOrderQualityCheck]) -> dt.datetime | None:
    """`latest_failed_check_at` from the order's checks newest first, as the caller has read them
    (`workshop_status.OrderRows.checks`, KAN-1039)."""

    return next((check.checked_at for check in checks if not check.passed), None)


def _billed_jobs(jobs: list[ServiceOrderJob]) -> list[ServiceOrderJob]:
    """The jobs the customer pays for: accepted, a stop «hours billed» included (decision 54)."""

    return [job for job in jobs if job.answer_state is JobAnswerState.ACCEPTED]


def _time_facts(
    db: Session,
    order: ServiceOrder,
    jobs: list[ServiceOrderJob],
    positions: list[ServiceOrderPosition],
    *,
    step: int | None,
    failed_at: dt.datetime | None,
) -> list[TimeFacts]:
    billed = {job.id: job for job in _billed_jobs(jobs)}
    by_time = [p for p in positions if p.kind is PositionKind.LABOUR_TIME and p.job_id in billed]
    if not by_time:
        return []
    ids = [p.id for p in by_time]
    clocks: dict[uuid.UUID, list[ServiceOrderClock]] = {}
    for clock in db.scalars(select(ServiceOrderClock).where(ServiceOrderClock.position_id.in_(ids))):
        clocks.setdefault(clock.position_id, []).append(clock)
    chosen = {
        row.position_id: row
        for row in db.scalars(select(ServiceOrderTimeToBill).where(ServiceOrderTimeToBill.position_id.in_(ids)))
    }
    now = utcnow()
    out = []
    for position in by_time:
        own = clocks.get(position.id, [])
        counted = sum((counted_minutes(c, now=now) for c in own), Decimal("0.00"))
        before = (
            sum((_counted_before(c, failed_at, now) for c in own), Decimal("0.00")) if failed_at is not None else None
        )
        out.append(
            TimeFacts(
                position=position,
                job=billed[position.job_id],
                offered=_offered_minutes(position),
                counted=counted,
                counted_before_fail=before,
                proposal_counted=_round_up(counted, step),
                proposal_counted_before_fail=_round_up(before, step) if before is not None else None,
                chosen=chosen.get(position.id),
            )
        )
    return out


def chosen_minutes(db: Session, order_id: uuid.UUID) -> dict[uuid.UUID, Decimal]:
    """The chosen time to bill of the order's positions, by position (the order's read prices
    them at it, check 14)."""

    return {
        row.position_id: row.minutes
        for row in db.scalars(select(ServiceOrderTimeToBill).where(ServiceOrderTimeToBill.service_order_id == order_id))
    }


def time_to_bill_of(db: Session, position_id: uuid.UUID) -> ServiceOrderTimeToBill | None:
    return db.scalar(select(ServiceOrderTimeToBill).where(ServiceOrderTimeToBill.position_id == position_id))


def refuse_time_locked(db: Session, position: ServiceOrderPosition) -> None:
    """Table 3.3: once the time to bill is chosen, the position's time is locked until the
    choice is reopened (decisions 68, 73)."""

    if position.kind is PositionKind.LABOUR_TIME and time_to_bill_of(db, position.id) is not None:
        raise ConflictError(
            "The time to bill of this position is chosen; reopen the choice to change its time.",
            details={"reason": "service_order_position_time_to_bill_chosen", "positionId": str(position.id)},
        )


def _labour_by_time(db: Session, order: ServiceOrder, position_id: uuid.UUID) -> ServiceOrderPosition:
    position = db.scalar(
        select(ServiceOrderPosition).where(
            ServiceOrderPosition.id == position_id, ServiceOrderPosition.service_order_id == order.id
        )
    )
    if position is None:
        raise NotFoundError("Position not found.")
    if position.kind is not PositionKind.LABOUR_TIME:
        raise ConflictError(
            "Only a labour position by time has a time to bill.",
            details={"reason": "service_order_time_to_bill_not_by_time"},
        )
    return position


def choose_time(
    db: Session,
    *,
    order: ServiceOrder,
    position_id: uuid.UUID,
    choice: TimeToBillChoice,
    typed_minutes: Decimal | None,
    actor_id: uuid.UUID,
) -> ServiceOrderTimeToBill:
    """Table 3.3, «choose the time to bill». The minutes are worked out here from the choice,
    never taken from the client, except a typed time."""

    refuse_frozen(order)
    position = _labour_by_time(db, order, position_id)
    if time_to_bill_of(db, position.id) is not None:
        raise ConflictError(
            "The time to bill of this position is already chosen; reopen the choice first.",
            details={"reason": "service_order_time_to_bill_chosen", "positionId": str(position.id)},
        )
    jobs = _jobs(db, order)
    if position.job_id not in {job.id for job in _billed_jobs(jobs)}:
        raise ConflictError(
            "The position's job is not accepted, so nothing of it is billed.",
            details={"reason": "service_order_time_to_bill_job_not_billed", "positionId": str(position.id)},
        )
    job = next(j for j in jobs if j.id == position.job_id)
    if (
        position.done_at is None
        and job.stopped_at is None
        and not db.scalar(select(ServiceOrderClock.id).where(ServiceOrderClock.position_id == position.id).limit(1))
    ):
        # Table 3.3: «done, or open with time clocked». A done position without a clock may still
        # choose (the offered or a typed time), and so may any position of a job the customer
        # stopped — it can be neither done nor deleted any more (decision 54) — else it would hold
        # «Rechnungsbereit» for good. What it bills (a typed 0, say) is the advisor's choice.
        raise ConflictError(
            "Nothing has been clocked on this open position yet, so there is no time to bill.",
            details={"reason": "service_order_time_to_bill_nothing_clocked", "positionId": str(position.id)},
        )
    failed_at = latest_failed_check_at(db, order)
    step = billing_step_minutes(db, dealership_id=order.tenant_id, location_id=order.location_id)
    (facts,) = [f for f in _time_facts(db, order, jobs, [position], step=step, failed_at=failed_at)]
    if choice is TimeToBillChoice.TYPED:
        if typed_minutes is None:
            raise UnprocessableEntityError(
                "Type the time to bill.", details={"reason": "service_order_time_to_bill_minutes_required"}
            )
        if typed_minutes < 0 or typed_minutes >= _MAX_TYPED_MINUTES or typed_minutes != typed_minutes.quantize(_MINUTES):
            raise UnprocessableEntityError(
                "The time to bill is minutes from 0, with at most two decimals.",
                details={"reason": "service_order_time_to_bill_minutes_invalid"},
            )
        minutes = typed_minutes.quantize(_MINUTES)
    elif choice is TimeToBillChoice.COUNTED:
        minutes = facts.proposal_counted
    elif choice is TimeToBillChoice.COUNTED_BEFORE_FAIL:
        if facts.proposal_counted_before_fail is None:
            raise ConflictError(
                "No quality check of the order failed, so there is no time before it.",
                details={"reason": "service_order_time_to_bill_no_failed_check"},
            )
        minutes = facts.proposal_counted_before_fail
    else:
        minutes = facts.offered
    now = utcnow()
    row = ServiceOrderTimeToBill(
        tenant_id=order.tenant_id,
        service_order_id=order.id,
        position_id=position.id,
        choice=choice,
        minutes=minutes,
        chosen_at=now,
        chosen_by=actor_id,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(row)
    record_order_change(
        db, order, action="service_order_bill_time_chosen", actor_id=actor_id,
        after={"positionId": str(position.id), "text": position.text, "choice": choice.value, "minutes": str(minutes)},
    )
    db.commit()
    return row


def _drop_choice(db: Session, row: ServiceOrderTimeToBill) -> dict[str, Any]:
    before = {"positionId": str(row.position_id), "choice": row.choice.value, "minutes": str(row.minutes)}
    db.delete(row)
    return before


def reopen_time(db: Session, *, order: ServiceOrder, position_id: uuid.UUID, actor_id: uuid.UUID) -> None:
    """Table 3.3: the choice is reopened; the history keeps what it was."""

    refuse_frozen(order)
    position = _labour_by_time(db, order, position_id)
    row = time_to_bill_of(db, position.id)
    if row is None:
        raise ConflictError(
            "The time to bill of this position is not chosen.",
            details={"reason": "service_order_time_to_bill_not_chosen", "positionId": str(position.id)},
        )
    before = _drop_choice(db, row)
    record_order_change(db, order, action="service_order_bill_time_reopened", actor_id=actor_id, before=before)
    db.commit()


def reopen_after_correction(db: Session, *, position_id: uuid.UUID) -> dict[str, Any] | None:
    """Decision 81: a clock corrected on the position reopens its time to bill, inside the
    correction's transaction (the caller commits and names it in the correction's history row).
    Returns what was chosen, or None."""

    row = time_to_bill_of(db, position_id)
    if row is None:
        return None
    before = _drop_choice(db, row)
    db.flush()
    return before


# --- money and terms --------------------------------------------------------------------------


def _jobs(db: Session, order: ServiceOrder) -> list[ServiceOrderJob]:
    return list(
        db.scalars(
            select(ServiceOrderJob)
            .where(ServiceOrderJob.service_order_id == order.id, live_job())
            .order_by(ServiceOrderJob.sort_index, ServiceOrderJob.id)
        )
    )


@dataclasses.dataclass(frozen=True)
class BilledLine:
    position: ServiceOrderPosition
    job: ServiceOrderJob
    minutes: Decimal | None
    line: MoneyLine | None


def billed_lines(
    jobs: list[ServiceOrderJob], positions: list[ServiceOrderPosition], times: list[TimeFacts]
) -> list[BilledLine]:
    """The positions of the billed jobs, in the order's order; a position by time at its chosen
    time, else (a preview before the choice) its offered time."""

    billed = {job.id: job for job in _billed_jobs(jobs)}
    time_of = {t.position.id: t for t in times}
    out = []
    for position in positions:
        job = billed.get(position.job_id)
        if job is None:
            continue
        minutes: Decimal | None = None
        if position.kind is PositionKind.LABOUR_TIME:
            facts = time_of[position.id]
            minutes = facts.chosen.minutes if facts.chosen is not None else facts.offered
        line = order_money.position_line(position, payer=PAYER, billed_minutes=minutes)
        out.append(BilledLine(position=position, job=job, minutes=minutes, line=line))
    return out


def billing_totals(lines: list[BilledLine], *, cash_rounding: Decimal) -> PayerTotal | None:
    """The customer's total (decisions 15, 32): the one function the tab and the package use."""

    money = [b.line for b in lines if b.line is not None]
    if not money:
        return None
    return payer_totals(money, cash_rounding=cash_rounding)[PAYER]


def payment_terms(db: Session, *, order: ServiceOrder, group_id: uuid.UUID) -> PaymentTerms:
    recipient = get_contact_or_404(db, group_id, order.invoice_recipient_contact_id)
    contact_code = OrderPaymentTerms(recipient.payment_terms) if recipient.payment_terms else None
    common = {"contact_code": contact_code, "order_code": order.payment_terms}
    if recipient.credit_block:
        return PaymentTerms(
            code=OrderPaymentTerms.ON_DELIVERY, days=None, source=PaymentTermsSource.CREDIT_BLOCK, locked=True, **common
        )
    if order.payment_terms is not None:
        return PaymentTerms(code=order.payment_terms, days=None, source=PaymentTermsSource.ORDER, locked=False, **common)
    if contact_code is not None:
        return PaymentTerms(code=contact_code, days=None, source=PaymentTermsSource.CONTACT, locked=False, **common)
    return PaymentTerms(
        code=None,
        days=get_dealership_payment_terms_days(db, order.tenant_id),
        source=PaymentTermsSource.DEALERSHIP_DEFAULT,
        locked=False,
        **common,
    )


def change_terms(
    db: Session,
    *,
    order: ServiceOrder,
    group_id: uuid.UUID,
    actor_id: uuid.UUID,
    cost_ceiling: Decimal | None,
    cost_ceiling_set: bool,
    terms: OrderPaymentTerms | None,
    terms_set: bool,
) -> None:
    """The order's cost ceiling and payment terms (D11; section 3.1, decision 74). The history
    keeps who, when and the value before. With a Kreditsperre the terms are locked (check 38)."""

    refuse_frozen(order)
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    if cost_ceiling_set and cost_ceiling != order.cost_ceiling:
        before["costCeiling"] = str(order.cost_ceiling) if order.cost_ceiling is not None else None
        after["costCeiling"] = str(cost_ceiling) if cost_ceiling is not None else None
        order.cost_ceiling = cost_ceiling
    if terms_set and terms != order.payment_terms:
        if payment_terms(db, order=order, group_id=group_id).locked:
            raise ConflictError(
                "The invoice recipient has a credit block: the payment terms are «at pick-up» and cannot be changed.",
                details={"reason": "service_order_payment_terms_locked"},
            )
        before["paymentTerms"] = order.payment_terms.value if order.payment_terms else None
        after["paymentTerms"] = terms.value if terms else None
        order.payment_terms = terms
    if after:
        record_order_change(db, order, action="service_order_billing_terms_set", actor_id=actor_id,
                            before=before, after=after)
    db.commit()


# --- the review -------------------------------------------------------------------------------


def _review(
    db: Session,
    order: ServiceOrder,
    rows: workshop_status.OrderRows,
    times: list[TimeFacts],
    totals: PayerTotal | None,
    address: InvoiceAddress | None,
) -> Review:
    """Every stop and warning at once (decision 72), from the order's rows as `facts_of` read them
    and the workshop status' own inputs worked out from those rows (KAN-1039: the review asked the
    jobs, the positions, the check and the running clock again)."""

    jobs, positions = rows.jobs, rows.positions
    inputs = workshop_status.inputs_for(db, order, rows=rows)
    stops: list[Finding] = []
    warnings: list[Finding] = []
    # KAN-862 (ADR-242 (5), ruling 185): no order is billed for a car without its VIN.
    if order.vehicle_id is None:
        stops.append(_finding(STOP_VIN_MISSING))
    if not any(job.answer_state is JobAnswerState.ACCEPTED for job in jobs):
        stops.append(_finding(STOP_NO_JOB_ACCEPTED))
    waiting = [job.id for job in jobs if job.answer_state is JobAnswerState.WAITING]
    if waiting:
        stops.append(_finding(STOP_JOB_WAITS, jobs=waiting))
    undecided = [job.id for job in jobs if job.stopped_at is not None and job.hours_billed is None]
    if undecided:
        stops.append(_finding(STOP_STOPPED_HOURS_OPEN, jobs=undecided))
    if inputs.clock_running:
        stops.append(_finding(STOP_CLOCK_RUNS))
    # The car was received: the order has a stay (running or left).
    if not rows.stays:
        stops.append(_finding(STOP_CAR_NOT_RECEIVED))
    labour = workshop_status.counted_labour_of(jobs, positions)
    open_labour = [p.id for p in labour if p.done_at is None]
    if open_labour:
        stops.append(_finding(STOP_WORK_NOT_DONE, positions=open_labour))
    if inputs.check_failed or (inputs.check_needed and not inputs.check_passed):
        stops.append(_finding(STOP_CHECK_OPEN))
    unchosen = [t.position.id for t in times if t.chosen is None]
    if unchosen:
        stops.append(_finding(STOP_TIME_NOT_CHOSEN, positions=unchosen))

    above = [t.position.id for t in times if t.offered > 0 and t.counted > t.offered]
    if above:
        warnings.append(_finding(WARN_COUNTED_ABOVE_OFFERED, positions=above))
    if order.cost_ceiling is not None and totals is not None and totals.rounded_total > order.cost_ceiling:
        warnings.append(_finding(WARN_ABOVE_COST_CEILING))
    with_positions = {p.job_id for p in positions}
    empty = [job.id for job in _billed_jobs(jobs) if job.id not in with_positions]
    if empty:
        warnings.append(_finding(WARN_JOB_WITHOUT_POSITION, jobs=empty))
    if address is None:
        warnings.append(_finding(WARN_RECIPIENT_WITHOUT_ADDRESS))
    return Review(stops=tuple(stops), warnings=tuple(warnings))


def facts_of(db: Session, *, order: ServiceOrder, group_id: uuid.UUID) -> BillingFacts:
    # KAN-1039: the order's jobs, positions, checks and stays are read once and handed on.
    rows = workshop_status.read_rows(db, order)
    jobs, positions = rows.jobs, rows.positions
    step = billing_step_minutes(db, dealership_id=order.tenant_id, location_id=order.location_id)
    failed_at = latest_failed_check_at_of(rows.checks)
    times = _time_facts(db, order, jobs, positions, step=step, failed_at=failed_at)
    lines = billed_lines(jobs, positions, times)
    totals = billing_totals(lines, cash_rounding=get_dealership_cash_rounding(db, order.tenant_id))
    address = invoice_address(db, group_id=group_id, contact_id=order.invoice_recipient_contact_id)
    review = _review(db, order, rows, times, totals, address)
    return BillingFacts(
        order=order, jobs=jobs, positions=positions, times=times, totals=totals,
        terms=payment_terms(db, order=order, group_id=group_id), review=review,
        step_minutes=step, failed_check_at=failed_at, address=address,
    )


def review(db: Session, *, order: ServiceOrder, group_id: uuid.UUID) -> Review:
    return facts_of(db, order=order, group_id=group_id).review


# --- the package ------------------------------------------------------------------------------


def _amount(value: Fraction) -> str:
    return str(to_rappen(value))


def _package_lines(lines: list[BilledLine]) -> list[dict[str, Any]]:
    out = []
    for billed in lines:
        position, line = billed.position, billed.line
        price = order_money.position_price(position)
        quantity, unit = _billed_quantity(billed)
        out.append(
            {
                "positionId": str(position.id),
                "jobId": str(billed.job.id),
                "jobName": billed.job.name,
                "kind": position.kind.value,
                "text": position.text,
                "minutes": str(billed.minutes) if billed.minutes is not None else None,
                # KAN-964 criterion 7 (check 135): the quantity billed in the line's unit
                # (`piece` for a fixed price), the article and the cost per line. Labour and text
                # have no article and no cost; both come with the article position (criterion 1).
                "quantity": str(quantity) if quantity is not None else None,
                "unit": unit,
                "articleId": None,
                "articleNumber": None,
                "cost": None,
                "unitPriceNet": str(price.shown(PriceEntry.NET)) if price else None,
                "unitPriceGross": str(price.shown(PriceEntry.GROSS)) if price else None,
                "vatRate": str(price.vat_rate) if price else None,
                "net": _amount(line.net) if line else None,
                "gross": _amount(line.net * (1 + Fraction(line.price.vat_rate) / 100)) if line else None,
            }
        )
    return out


_QUANTITY = Decimal("0.0001")


def _billed_quantity(billed: BilledLine) -> tuple[Decimal | None, str | None]:
    """The line's quantity as billed and its unit: a position by time in the unit it was entered
    in (hours, or work units at its AW per hour), from the billed minutes; a fixed price is one
    piece; a text has none."""

    position = billed.position
    if position.kind is PositionKind.LABOUR_FIXED:
        return Decimal(1), "piece"
    if position.kind is not PositionKind.LABOUR_TIME or billed.minutes is None or position.time_unit is None:
        return None, None
    hours = Fraction(billed.minutes) / 60
    if position.time_unit is LabourTimeUnit.WORK_UNITS and position.work_units_per_hour is not None:
        hours *= Fraction(position.work_units_per_hour)
    return (Decimal(hours.numerator) / Decimal(hours.denominator)).quantize(_QUANTITY), position.time_unit.value


_ZURICH = ZoneInfo("Europe/Zurich")


def work_date_of(db: Session, *, order: ServiceOrder, jobs: list[ServiceOrderJob],
                 positions: list[ServiceOrderPosition], now: dt.datetime) -> dt.date:
    """D1 = A (Anto, 2026-12-08): «the date of the work» is the day the work was finished — the
    latest «done» or clock end of the billed work, else the «Rechnungsbereit» day; the
    Europe/Zurich calendar day."""

    billed = {job.id for job in _billed_jobs(jobs)}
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


def package_payload(package: ServiceOrderBillingPackage) -> dict[str, Any]:
    """The package as the event and the read carry it."""

    return {
        "packageId": str(package.id),
        # KAN-964: the version within the order (Finance's «released for billing» names it).
        "version": package.version_number,
        # KAN-964: set on `…ready_for_billing_taken_back` only (reason, when, who); null otherwise.
        "takenBack": None,
        "payer": package.payer,
        "madeAt": package.made_at.isoformat(),
        "madeBy": str(package.made_by),
        "invoiceRecipientContactId": str(package.invoice_recipient_contact_id),
        "invoiceRecipientLabel": package.invoice_recipient_label,
        "lines": package.lines,
        "vatLines": package.vat_lines,
        "net": str(package.net),
        "vat": str(package.vat),
        "total": str(package.total),
        "rounding": str(package.rounding),
        "roundedTotal": str(package.rounded_total),
        "paymentTerms": package.payment_terms.value if package.payment_terms else None,
        "paymentTermsDays": package.payment_terms_days,
        "paymentTermsSource": package.payment_terms_source.value,
        # KAN-964 criterion 7: false on a version made before; its fields below are then null.
        "contentsRecorded": package.contents_recorded,
        "workDate": package.work_date.isoformat() if package.work_date else None,
        "invoiceRecipientAddressKind": package.invoice_recipient_address_kind,
        "invoiceRecipientAddress": package.invoice_recipient_address,
        "vehicleId": str(package.vehicle_id) if package.vehicle_id else None,
        "vehicleVin": package.vehicle_vin,
        "vehicleMileage": package.vehicle_mileage,
    }


def packages_of(db: Session, order_id: uuid.UUID) -> list[ServiceOrderBillingPackage]:
    """Every version of the order's package, oldest first (KAN-964: earlier ones stay visible)."""

    return list(
        db.scalars(
            select(ServiceOrderBillingPackage)
            .where(ServiceOrderBillingPackage.service_order_id == order_id)
            .order_by(ServiceOrderBillingPackage.version_number)
        )
    )


def package_of(db: Session, order_id: uuid.UUID) -> ServiceOrderBillingPackage | None:
    """The latest version, or None before the first «Rechnungsbereit»."""

    versions = packages_of(db, order_id)
    return versions[-1] if versions else None


def withdrawals_of(db: Session, order_id: uuid.UUID) -> dict[uuid.UUID, ServiceOrderBillingWithdrawal]:
    """Each version taken back, by its package id (KAN-964)."""

    return {
        row.package_id: row
        for row in db.scalars(
            select(ServiceOrderBillingWithdrawal).where(ServiceOrderBillingWithdrawal.service_order_id == order_id)
        )
    }


def invoices_of(db: Session, order_id: uuid.UUID) -> dict[uuid.UUID, ServiceOrderBillingInvoice]:
    """Each version Finance issued an invoice from, by its package id (KAN-964, ADR-278 (6))."""

    return {
        row.package_id: row
        for row in db.scalars(
            select(ServiceOrderBillingInvoice).where(ServiceOrderBillingInvoice.service_order_id == order_id)
        )
    }


def make_ready_for_billing(
    db: Session, *, order: ServiceOrder, group_id: uuid.UUID, actor_id: uuid.UUID
) -> ServiceOrderBillingPackage:
    """Table 3.1: accepted → ready for billing. Refused with every open stop (check 35); else
    the package is stored, the order frozen (check 37) and the fact stated, one transaction."""

    refuse_frozen(order)
    facts = facts_of(db, order=order, group_id=group_id)
    if facts.review.stops:
        raise ConflictError(
            "The order is not ready for billing: " + " ".join(f.message for f in facts.review.stops),
            details={"reason": NOT_READY, "stops": [f.as_details() for f in facts.review.stops]},
        )
    lines = billed_lines(facts.jobs, facts.positions, facts.times)
    totals = facts.totals or payer_totals([], cash_rounding=get_dealership_cash_rounding(db, order.tenant_id)).get(PAYER)
    zero = Decimal("0.00")
    now = utcnow()
    recipient = get_contact_or_404(db, group_id, order.invoice_recipient_contact_id)
    # KAN-964 criterion 7 (ADR-278 (4)): the car as it is now. The VIN stop above guarantees a
    # vehicle id; a record Vehicle no longer has (a dangling reference) is refused, never a 500.
    vehicle_id = order.vehicle_id
    summary = get_vehicle_summaries(db, [vehicle_id]).get(vehicle_id) if vehicle_id is not None else None
    if vehicle_id is None or summary is None:
        raise ConflictError(
            "The car's record cannot be read: the package cannot name it.",
            details={"reason": VEHICLE_RECORD_MISSING},
        )
    # KAN-964 (ADR-278 (5)): the next version; under the order's row lock (the route holds it).
    earlier = package_of(db, order.id)
    package = ServiceOrderBillingPackage(
        tenant_id=order.tenant_id,
        service_order_id=order.id,
        version_number=earlier.version_number + 1 if earlier is not None else 1,
        made_at=now,
        made_by=actor_id,
        payer=PAYER,
        invoice_recipient_contact_id=order.invoice_recipient_contact_id,
        invoice_recipient_label=contact_display_name(recipient)[:200],
        lines=_package_lines(lines),
        vat_lines=[
            {"rate": str(v.rate), "net": str(v.net), "vat": str(v.vat)} for v in (totals.vat_lines if totals else ())
        ],
        net=totals.net if totals else zero,
        vat=totals.vat if totals else zero,
        total=totals.total if totals else zero,
        rounding=totals.rounding if totals else zero,
        rounded_total=totals.rounded_total if totals else zero,
        payment_terms=facts.terms.code,
        payment_terms_days=facts.terms.days,
        payment_terms_source=facts.terms.source,
        contents_recorded=True,
        work_date=work_date_of(db, order=order, jobs=facts.jobs, positions=facts.positions, now=now),
        invoice_recipient_address_kind=facts.address.kind if facts.address else "none",
        invoice_recipient_address=facts.address.as_dict() if facts.address else None,
        vehicle_id=vehicle_id,
        vehicle_vin=summary.vin,
        vehicle_mileage=mileage_of(workshop_status.read_rows(db, order).stays),
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(package)
    db.flush()
    before_state = order.state.value
    order.state = ServiceOrderState.READY_FOR_BILLING
    order.ready_for_billing_at, order.ready_for_billing_by = now, actor_id
    payload = package_payload(package)
    record_order_change(
        db, order, action="service_order_ready_for_billing", actor_id=actor_id,
        before={"state": before_state},
        after={"state": order.state.value, "roundedTotal": payload["roundedTotal"],
               "warnings": [f.code for f in facts.review.warnings], "packageVersion": package.version_number},
    )
    publish_order_fact(db, order, READY_FOR_BILLING_EVENT, payload)
    db.commit()
    return package


# --- taking «Rechnungsbereit» back (KAN-964; ruling 207, check 53) ------------------------------

NOT_RELEASED = "service_order_not_released_for_billing"
INVOICED = "service_order_billing_invoiced"
TAKE_BACK_REASON_REQUIRED = "service_order_billing_take_back_reason_required"


def take_back(
    db: Session, *, order: ServiceOrder, actor_id: uuid.UUID, reason: str
) -> ServiceOrderBillingWithdrawal:
    """Ruling 207: everybody with the role aftersales takes «Rechnungsbereit» back, with a reason,
    while no invoice exists. The order is accepted again and can be changed; the package stays as
    its version, marked taken back; the next «Rechnungsbereit» makes the next version. Also after
    the car left: the handover that happened stays and no second one is asked (the departure
    gate is not touched). Refused once Finance issued an invoice from the version (ADR-278 (6)).
    The caller holds the order's row (If-Match checked). Commits."""

    cleaned = (reason or "").strip()
    if not cleaned:
        raise UnprocessableEntityError(
            "Say why «Rechnungsbereit» is taken back.", details={"reason": TAKE_BACK_REASON_REQUIRED}
        )
    package = package_of(db, order.id)
    if order.state is not ServiceOrderState.READY_FOR_BILLING or package is None:
        raise ConflictError(
            f"Service order {order.order_number} is not ready for billing, so there is nothing to take back.",
            details={"reason": NOT_RELEASED, "state": order.state.value},
        )
    if package.id in invoices_of(db, order.id):
        raise ConflictError(
            f"An invoice was issued from version {package.version_number} of the package; "
            "only a credit note corrects it now.",
            details={"reason": INVOICED, "version": package.version_number},
        )
    person = get_active_user_acting_in(db, dealership_id=order.tenant_id, user_id=actor_id)
    if person is None:
        raise ConflictError(
            "You do not work in this business, so you cannot take «Rechnungsbereit» back here.",
            details={"reason": "service_order_billing_taker_not_acting"},
        )
    now = utcnow()
    withdrawal = ServiceOrderBillingWithdrawal(
        tenant_id=order.tenant_id,
        package_id=package.id,
        service_order_id=order.id,
        reason=cleaned[:500],
        withdrawn_at=now,
        withdrawn_by=actor_id,
        withdrawn_by_label=person.label[:200],
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(withdrawal)
    db.flush()
    before = {
        "state": order.state.value,
        "readyForBillingAt": order.ready_for_billing_at.isoformat() if order.ready_for_billing_at else None,
        "readyForBillingBy": str(order.ready_for_billing_by) if order.ready_for_billing_by else None,
    }
    order.state = ServiceOrderState.ACCEPTED
    order.ready_for_billing_at = order.ready_for_billing_by = None
    record_order_change(
        db, order, action="service_order_billing_taken_back", actor_id=actor_id, before=before,
        after={"state": order.state.value, "packageVersion": package.version_number, "reason": cleaned},
        reason=cleaned,
    )
    publish_order_fact(
        db, order, TAKEN_BACK_EVENT,
        {**package_payload(package), "takenBack": {
            "reason": cleaned, "takenBackAt": now.isoformat(), "takenBackBy": str(actor_id),
        }},
    )
    db.commit()
    return withdrawal


def record_invoice_issued(
    db: Session, *, tenant_id: uuid.UUID, package_id: uuid.UUID, invoice_id: uuid.UUID
) -> None:
    """ADR-278 (6): Finance's call down — it issued invoice `invoice_id` from this package version.
    Idempotent for the same invoice; a second invoice for the version, a version taken back or a
    version of another Betrieb is refused (404 for another Betrieb, rule 7).

    `db` is a session of its own, opened for this call (ADR-047, rule 12; as Planning's calls
    take one): this commits Aftersales' work on it, and rolls it back on a refusal — never
    Finance's working session, whose work would then be committed or discarded with Aftersales'.
    Finance compensates on its side if this refuses."""

    package = db.scalar(
        select(ServiceOrderBillingPackage)
        .where(ServiceOrderBillingPackage.id == package_id, ServiceOrderBillingPackage.tenant_id == tenant_id)
    )
    if package is None:
        raise NotFoundError(f"Billing package {package_id} was not found.")
    db.scalar(select(ServiceOrder.id).where(ServiceOrder.id == package.service_order_id).with_for_update())
    existing = invoices_of(db, package.service_order_id).get(package.id)
    if existing is not None:
        if existing.invoice_id == invoice_id:
            db.commit()  # a retry: nothing to write, and the order's row lock is released
            return
        db.rollback()
        raise ConflictError(
            "An invoice was already issued from this version of the package.",
            details={"reason": "service_order_billing_package_already_invoiced"},
        )
    if package.id in withdrawals_of(db, package.service_order_id):
        db.rollback()
        raise ConflictError(
            "This version of the package was taken back; no invoice is issued from it.",
            details={"reason": "service_order_billing_package_taken_back"},
        )
    db.add(
        ServiceOrderBillingInvoice(
            tenant_id=tenant_id, package_id=package.id, service_order_id=package.service_order_id,
            invoice_id=invoice_id, issued_at=utcnow(),
        )
    )
    db.commit()
