"""The addition to an accepted job, and the «Preisänderung» (KAN-1005 PR-6; slice 2, section 3.7:
«What an addition is», «Asked», «Paying less», «A higher price on an accepted line»; ruling 188,
D3 = A; ruling 101, decision 167; decision 166, ADR-259, ADR-332; checks 136, 142, 143, 150).

It replaces slice 1's reset (ruling 30, check 5: any change of amount put the whole accepted job
back to «wartet auf Antwort»). Now:

- **The addition is one function** (`additions_of`, decision 166): per line, what it costs the
  customer now against what it cost at his last yes — the lines kept with that answer
  (`service_order_job_answer_line`, ADR-278 (1)), matched by position. A quantity above the
  answered one is an addition of the extra quantity; a new line counts in full; a higher price
  per unit is a price change; a lower quantity, a lower price or a removed line is nothing.
  Worked out each time from today's lines and the kept ones, never stored. This ticket reads no
  limit and no cost ceiling (AS2-09): every addition to a job accepted **with a price** is asked.
- **An asked addition is its own job** (D3 = A, check 136): the extra quantity, or the new line,
  goes onto a job «Ergänzung n: <name>» (`addition_of_job_id`, `addition_number`), which waits
  for the answer. The accepted line keeps the answered quantity; the accepted job stays accepted
  and can be clocked. A second addition to the same job joins its open «Ergänzung» job (one not
  yet answered, removed or stopped) instead of opening another.
- **Paying less never resets** (check 142): a lower quantity or price, or a removed line, leaves
  the job accepted and is applied as typed; a quantity that goes down and back up to the
  answered figure is no addition — the answered figure is the measure, never the last one.
- **A higher price** (check 143) is its own item, `service_order_price_change`: the line keeps
  the price the customer accepted (so the order, the tab and the package bill it, one total:
  check 14), and the new price waits beside it for the answer. A quantity and a price raised
  together are both: the extra quantity at the new price on the «Ergänzung», and a price change
  on the answered quantity.
- **A job accepted before it had a price** (rulings 167, 172; check 150) takes positions
  without a new answer, as before.

An answer recorded before KAN-1005 PR-1 kept no lines: its job's lines count as answered as they
stood just before the change (nothing else is known of them; ADR-332).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.aftersales.models.price_change import (
    PRICE_CHANGE_NOTE_LENGTH,
    PriceChangeResult,
    ServiceOrderPriceChange,
    ServiceOrderPriceChangeAnswer,
)
from app.aftersales.models.service_order import (
    AnswerChannel,
    AnswerResult,
    JobAnswerState,
    LabourTimeUnit,
    PositionKind,
    RateSource,
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderJobAnswer,
    ServiceOrderJobAnswerLine,
    ServiceOrderPosition,
)
from app.aftersales.services import order_money
from app.aftersales.services.service_order import ENTITY_TYPE as ORDER_ENTITY_TYPE
from app.aftersales.services.service_order import record_order_change, refuse_frozen
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.money import Price, PriceEntry
from app.core.uuid7 import uuid7

_TIME_PLACES = Decimal("0.01")


# --- the one function (decision 166) -------------------------------------------------------------


@dataclass(frozen=True)
class Answered:
    """A line as the customer answered it: its hours (labour by time) and its price."""

    hours: Fraction | None
    price: Price | None
    # Where the price came from when a «Preisänderung» set it (its rate source, rate row and
    # valid-from); None for the price of the yes itself, whose answer line keeps no source.
    source: tuple[RateSource, uuid.UUID | None, Any] | None = None


@dataclass(frozen=True)
class LineAddition:
    """What a line adds to an accepted job now, against the customer's last yes."""

    position_id: uuid.UUID
    # The line was not there at the yes: it counts in full.
    new_line: bool
    # Hours above the answered ones (labour by time); None when not more.
    extra_hours: Fraction | None
    # The price per unit is higher than the answered one.
    price_raised: bool


def acceptance_that_asks(db: Session, job: ServiceOrderJob) -> ServiceOrderJobAnswer | None:
    """The customer's last yes to the job when a change of it is asked: the job is accepted,
    neither stopped nor removed, and had a price at the yes (rulings 167, 172: a job accepted
    before it had a price takes positions without a new answer — check 150). Else None; a job
    that is not accepted asks nothing of the database."""

    if job.answer_state is not JobAnswerState.ACCEPTED or job.stopped_at is not None or job.removed_at is not None:
        return None
    last = db.scalar(
        select(ServiceOrderJobAnswer)
        .where(ServiceOrderJobAnswer.job_id == job.id, ServiceOrderJobAnswer.result == AnswerResult.ACCEPTED)
        .order_by(ServiceOrderJobAnswer.recorded_at.desc(), ServiceOrderJobAnswer.id.desc())
        .limit(1)
    )
    return last if last is not None and last.amount_net is not None else None


def _line_hours(line: ServiceOrderJobAnswerLine) -> Fraction | None:
    if line.kind is not PositionKind.LABOUR_TIME or line.quantity is None or line.time_unit is None:
        return None
    if line.time_unit is LabourTimeUnit.WORK_UNITS:
        assert line.work_units_per_hour is not None
        return Fraction(line.quantity) / Fraction(line.work_units_per_hour)
    return Fraction(line.quantity)


def _line_price(line: ServiceOrderJobAnswerLine) -> Price | None:
    if line.unit_price is None or line.price_entered is None or line.vat_rate is None:
        return None
    return Price(amount=line.unit_price, entered=line.price_entered, vat_rate=line.vat_rate)


def answered_lines(db: Session, acceptance: ServiceOrderJobAnswer) -> dict[uuid.UUID, Answered] | None:
    """The lines kept with the yes, by position; None for a yes recorded before KAN-1005 PR-1,
    which kept no lines."""

    lines = list(db.scalars(select(ServiceOrderJobAnswerLine).where(ServiceOrderJobAnswerLine.answer_id == acceptance.id)))
    if not lines:
        return None
    return {line.position_id: Answered(hours=_line_hours(line), price=_line_price(line)) for line in lines}


def agreed_lines(
    db: Session, *, acceptance: ServiceOrderJobAnswer, job: ServiceOrderJob
) -> dict[uuid.UUID, Answered] | None:
    """What the customer agreed to per line: the lines kept with his last yes, each with the
    price of a «Preisänderung» he accepted since, if any (the newest). None for a yes recorded
    before KAN-1005 PR-1, which kept no lines."""

    kept = answered_lines(db, acceptance)
    if kept is None:
        return None
    accepted = db.execute(
        select(ServiceOrderPriceChange)
        .join(ServiceOrderPriceChangeAnswer, ServiceOrderPriceChangeAnswer.price_change_id == ServiceOrderPriceChange.id)
        .where(
            ServiceOrderPriceChange.job_id == job.id,
            ServiceOrderPriceChangeAnswer.result == PriceChangeResult.ACCEPTED,
            ServiceOrderPriceChange.raised_at >= acceptance.recorded_at,
        )
        .order_by(ServiceOrderPriceChange.raised_at, ServiceOrderPriceChange.id)
    ).scalars()
    for change in accepted:
        if change.position_id in kept:
            kept[change.position_id] = Answered(
                hours=kept[change.position_id].hours,
                price=Price(amount=change.new_unit_price, entered=change.new_price_entered, vat_rate=change.new_vat_rate),
                source=(change.new_rate_source, change.new_labour_rate_id, change.new_rate_valid_from),
            )
    return kept


def _higher(new: Price | None, old: Price | None) -> bool:
    """A higher price per unit, as the screen shows it (net, four decimals)."""

    if new is None or old is None:
        return False
    return new.shown(PriceEntry.NET) > old.shown(PriceEntry.NET)


def additions_of(
    positions: list[ServiceOrderPosition], answered: dict[uuid.UUID, Answered]
) -> list[LineAddition]:
    """Decision 166, ADR-259: what each line of an accepted job adds now against the lines kept
    with the customer's yes. Pure, worked out each time, never stored. A text adds nothing; a
    lower quantity or price, or a removed line, is nothing (check 142)."""

    out = []
    for position in positions:
        if position.kind is PositionKind.TEXT:
            continue
        price = order_money.position_price(position)
        before = answered.get(position.id)
        if before is None:
            if price is not None:
                out.append(LineAddition(position_id=position.id, new_line=True, extra_hours=None, price_raised=False))
            continue
        hours = order_money.position_hours(position)
        extra = hours - before.hours if hours is not None and before.hours is not None and hours > before.hours else None
        raised = _higher(price, before.price)
        if extra is not None or raised:
            out.append(LineAddition(position_id=position.id, new_line=False, extra_hours=extra, price_raised=raised))
    return out


# --- the «Ergänzung» job (D3 = A, check 136) ---------------------------------------------------


def _job_snapshot(job: ServiceOrderJob) -> dict[str, Any]:
    return {
        "jobId": str(job.id),
        "name": job.name,
        "billingCategory": job.billing_category.value,
        "answerState": job.answer_state.value,
        "additionOfJobId": str(job.addition_of_job_id) if job.addition_of_job_id else None,
        "additionNumber": job.addition_number,
    }


def addition_job(db: Session, *, order: ServiceOrder, job: ServiceOrderJob, actor_id: uuid.UUID) -> ServiceOrderJob:
    """The job an asked addition to `job` goes onto: its open «Ergänzung» (not yet answered,
    removed or stopped), else a new one, numbered per order over every job ever opened so — a
    number is never reused. It waits for the customer's answer. The order's row is locked by
    the write (If-Match on the order), and the partial unique index keeps the number unique."""

    open_one = db.scalar(
        select(ServiceOrderJob)
        .where(
            ServiceOrderJob.addition_of_job_id == job.id,
            ServiceOrderJob.answer_state.in_((JobAnswerState.DRAFT, JobAnswerState.WAITING)),
            ServiceOrderJob.removed_at.is_(None),
            ServiceOrderJob.stopped_at.is_(None),
        )
        .order_by(ServiceOrderJob.addition_number)
        .limit(1)
    )
    if open_one is not None:
        return open_one
    number = db.scalar(
        select(func.max(ServiceOrderJob.addition_number)).where(ServiceOrderJob.service_order_id == order.id)
    )
    last = db.scalar(select(func.max(ServiceOrderJob.sort_index)).where(ServiceOrderJob.service_order_id == order.id))
    new = ServiceOrderJob(
        tenant_id=order.tenant_id,
        service_order_id=order.id,
        sort_index=(last or 0) + 1,
        name=job.name,
        billing_category=job.billing_category,
        answer_state=JobAnswerState.WAITING,
        addition_of_job_id=job.id,
        addition_number=(number or 0) + 1,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(new)
    db.flush()
    record_audit_event(
        db, entity_type=ORDER_ENTITY_TYPE, entity_id=order.id, tenant_id=order.tenant_id,
        action="service_order_addition_opened", actor_id=actor_id, after=_job_snapshot(new),
    )
    return new


def target_job(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, new_lines: list[ServiceOrderPosition],
    actor_id: uuid.UUID,
) -> ServiceOrderJob:
    """Where new lines for `job` go (built, not yet added): when the one function finds a new
    line that counts (a priced one) on a job whose change is asked, onto its «Ergänzung» (check
    136); else onto the job itself (a draft or waiting job; a job accepted before it had a price,
    check 150; a text)."""

    acceptance = acceptance_that_asks(db, job)
    if acceptance is None:
        return job
    answered = agreed_lines(db, acceptance=acceptance, job=job) or {}
    if not any(addition.new_line for addition in additions_of(new_lines, answered)):
        return job
    return addition_job(db, order=order, job=job, actor_id=actor_id)


def _in_unit(hours: Fraction, position: ServiceOrderPosition) -> Decimal:
    """Hours in the position's unit, to the two decimals a time is kept with."""

    value = hours
    if position.time_unit is LabourTimeUnit.WORK_UNITS:
        assert position.work_units_per_hour is not None, "a time in work units keeps its work units per hour"
        value = hours * Fraction(position.work_units_per_hour)
    return (Decimal(value.numerator) / Decimal(value.denominator)).quantize(_TIME_PLACES, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class PriceFacts:
    """A position's price and where it came from, as it stood before a change."""

    unit_price: Decimal | None
    price_entered: PriceEntry | None
    vat_rate: Decimal | None
    rate_source: Any
    labour_rate_id: uuid.UUID | None
    rate_valid_from: Any
    priced_at: Any
    priced_by: uuid.UUID | None

    @classmethod
    def of(cls, position: ServiceOrderPosition) -> PriceFacts:
        return cls(
            unit_price=position.unit_price, price_entered=position.price_entered, vat_rate=position.vat_rate,
            rate_source=position.rate_source, labour_rate_id=position.labour_rate_id,
            rate_valid_from=position.rate_valid_from, priced_at=position.priced_at, priced_by=position.priced_by,
        )

    @classmethod
    def agreed(cls, measure: Answered, *, before: PriceFacts, actor_id: uuid.UUID) -> PriceFacts:
        """The agreed price as the line goes back to it. The line's previous facts when that was
        the same price; else the agreed price priced now by the actor (section 3.2: who entered
        the price, and when), with the source of the «Preisänderung» that set it — or «typed» for
        the price of the yes itself, whose answer line keeps no source (ADR-332)."""

        price = measure.price
        assert price is not None
        if before.price() == price:
            return before
        source, rate_id, valid_from = measure.source or (RateSource.TYPED, None, None)
        return cls(
            unit_price=price.amount, price_entered=price.entered, vat_rate=price.vat_rate,
            rate_source=source, labour_rate_id=rate_id, rate_valid_from=valid_from,
            priced_at=utcnow(), priced_by=actor_id,
        )

    def price(self) -> Price | None:
        if self.unit_price is None or self.price_entered is None or self.vat_rate is None:
            return None
        return Price(amount=self.unit_price, entered=self.price_entered, vat_rate=self.vat_rate)

    def put_on(self, position: ServiceOrderPosition) -> None:
        position.unit_price, position.price_entered, position.vat_rate = (
            self.unit_price, self.price_entered, self.vat_rate,
        )
        position.rate_source, position.labour_rate_id, position.rate_valid_from = (
            self.rate_source, self.labour_rate_id, self.rate_valid_from,
        )
        position.priced_at, position.priced_by = self.priced_at, self.priced_by


@dataclass(frozen=True)
class Settled:
    """What a change of a line on an accepted job became (for the history row)."""

    addition_position: ServiceOrderPosition | None
    price_change: ServiceOrderPriceChange | None
    # An open «Preisänderung» of the line was withdrawn (its price typed again, or lower).
    withdrew: bool = False


def settle_change(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, position: ServiceOrderPosition,
    before_hours: Fraction | None, before_price: PriceFacts, actor_id: uuid.UUID, price_sent: bool = False,
) -> Settled:
    """`price_sent`: the change typed a price, whatever it is. A price typed at or below the
    agreed one withdraws the line's open «Preisänderung» even when the line's own price does not
    move (the advisor takes back a raise typed by mistake); the same raised price typed again
    keeps the open item as it is.

    After a line of `job` was changed in place (not yet flushed): when the change is asked, the
    one function measures the line against what the customer agreed to — the hours of his last
    yes, the price of that yes or of a «Preisänderung» he accepted since — never against the
    line's last figure. The extra quantity moves to the «Ergänzung» (the line keeps the answered
    quantity, check 136); a price above the agreed one becomes a «Preisänderung» and the line
    goes back to the agreed price (check 143); anything at or below it is applied as typed
    (check 142). An open price change of the line is withdrawn when its price changes again.
    Does not commit."""

    new_price = PriceFacts.of(position)
    price_moved = new_price != before_price
    still_open = _open_change(db, order=order, position_id=position.id)
    withdrew = False
    # The raise typed again: the open item stands, and the line goes back to the agreed price
    # once an extra quantity (asked at the price typed) has been split off below.
    keep_open = still_open is not None and _same_price(new_price, still_open)
    if still_open is not None and not keep_open and (price_moved or price_sent):
        withdrew = True
    if withdrew:
        withdraw_open(db, order=order, position_id=position.id, actor_id=actor_id)
    acceptance = acceptance_that_asks(db, job)
    if acceptance is None:
        if keep_open:
            before_price.put_on(position)
        return Settled(addition_position=None, price_change=None, withdrew=withdrew)
    agreed = agreed_lines(db, acceptance=acceptance, job=job)
    # A yes recorded before the lines were kept: the line as it stood just before the change.
    measure = (agreed or {}).get(position.id) or Answered(hours=before_hours, price=before_price.price())
    found = additions_of([position], {position.id: measure})
    addition = found[0] if found else None
    moved = None
    if addition is not None and addition.extra_hours is not None:
        assert measure.hours is not None
        target = addition_job(db, order=order, job=job, actor_id=actor_id)
        moved = _split_off(db, order=order, target=target, position=position, extra_hours=addition.extra_hours,
                           answered_hours=measure.hours, actor_id=actor_id)
    change = None
    if keep_open:
        before_price.put_on(position)
    elif addition is not None and addition.price_raised and price_moved:
        agreed_facts = PriceFacts.agreed(measure, before=before_price, actor_id=actor_id)
        change = _raise(db, order=order, job=job, position=position, old=agreed_facts, new=new_price, actor_id=actor_id)
        agreed_facts.put_on(position)
    return Settled(addition_position=moved, price_change=change, withdrew=withdrew)


def _open_change(db: Session, *, order: ServiceOrder, position_id: uuid.UUID) -> ServiceOrderPriceChange | None:
    answered = select(ServiceOrderPriceChangeAnswer.price_change_id)
    return db.scalar(
        select(ServiceOrderPriceChange)
        .where(
            ServiceOrderPriceChange.service_order_id == order.id,
            ServiceOrderPriceChange.position_id == position_id,
            ServiceOrderPriceChange.id.not_in(answered),
        )
        .order_by(ServiceOrderPriceChange.raised_at.desc(), ServiceOrderPriceChange.id.desc())
        .limit(1)
    )


def _same_price(facts: PriceFacts, change: ServiceOrderPriceChange) -> bool:
    return (facts.unit_price, facts.price_entered, facts.vat_rate) == (
        change.new_unit_price, change.new_price_entered, change.new_vat_rate,
    )


def _split_off(
    db: Session, *, order: ServiceOrder, target: ServiceOrderJob, position: ServiceOrderPosition,
    extra_hours: Fraction, answered_hours: Fraction, actor_id: uuid.UUID,
) -> ServiceOrderPosition:
    """D3 = A: the line keeps the answered quantity; the extra goes onto the «Ergänzung» as a
    line of its own, at the price now typed, in the unit and with the category of the line."""

    position.time_quantity = _in_unit(answered_hours, position)
    last = db.scalar(select(func.max(ServiceOrderPosition.sort_index)).where(ServiceOrderPosition.job_id == target.id))
    extra = ServiceOrderPosition(
        tenant_id=order.tenant_id,
        service_order_id=order.id,
        job_id=target.id,
        sort_index=(last or 0) + 1,
        kind=position.kind,
        text=position.text,
        labour_category_id=position.labour_category_id,
        labour_category_label=position.labour_category_label,
        labour_category_label_refreshed_at=position.labour_category_label_refreshed_at,
        time_quantity=_in_unit(extra_hours, position),
        time_unit=position.time_unit,
        work_units_per_hour=position.work_units_per_hour,
        unit_price=position.unit_price,
        price_entered=position.price_entered,
        vat_rate=position.vat_rate,
        rate_source=position.rate_source,
        labour_rate_id=position.labour_rate_id,
        rate_valid_from=position.rate_valid_from,
        priced_at=utcnow(),
        priced_by=actor_id,
        check_needed=position.check_needed,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(extra)
    db.flush()
    record_audit_event(
        db, entity_type=ORDER_ENTITY_TYPE, entity_id=order.id, tenant_id=order.tenant_id,
        action="service_order_position_addition", actor_id=actor_id,
        after={"positionId": str(extra.id), "jobId": str(target.id), "fromPositionId": str(position.id),
               "text": extra.text, "time": str(extra.time_quantity),
               "timeUnit": extra.time_unit.value if extra.time_unit else None,
               "keptTime": str(position.time_quantity), "additionNumber": target.addition_number},
    )
    return extra


# --- «Preisänderung» (check 143) -----------------------------------------------------------------


def _figures(price: Price) -> tuple[Decimal, Decimal]:
    return price.shown(PriceEntry.NET), price.shown(PriceEntry.GROSS)


def _raise(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, position: ServiceOrderPosition,
    old: PriceFacts, new: PriceFacts, actor_id: uuid.UUID,
) -> ServiceOrderPriceChange:
    old_price, new_price = old.price(), new.price()
    assert old_price is not None and new_price is not None and new.rate_source is not None
    old_net, old_gross = _figures(old_price)
    new_net, new_gross = _figures(new_price)
    change = ServiceOrderPriceChange(
        id=uuid7(),
        tenant_id=order.tenant_id,
        service_order_id=order.id,
        job_id=job.id,
        position_id=position.id,
        position_text=position.text,
        old_unit_price=old_price.amount, old_price_entered=old_price.entered, old_vat_rate=old_price.vat_rate,
        old_net=old_net, old_gross=old_gross,
        new_unit_price=new_price.amount, new_price_entered=new_price.entered, new_vat_rate=new_price.vat_rate,
        new_net=new_net, new_gross=new_gross,
        new_rate_source=new.rate_source, new_labour_rate_id=new.labour_rate_id,
        new_rate_valid_from=new.rate_valid_from,
        diff_net=new_net - old_net, diff_gross=new_gross - old_gross,
        raised_at=utcnow(), raised_by=actor_id,
        created_by=actor_id, updated_by=actor_id,
    )
    db.add(change)
    record_audit_event(
        db, entity_type=ORDER_ENTITY_TYPE, entity_id=order.id, tenant_id=order.tenant_id,
        action="service_order_price_raised", actor_id=actor_id,
        after=price_change_snapshot(change),
    )
    return change


def price_change_snapshot(change: ServiceOrderPriceChange) -> dict[str, Any]:
    return {
        "priceChangeId": str(change.id),
        "positionId": str(change.position_id),
        "jobId": str(change.job_id),
        "text": change.position_text,
        "oldNet": str(change.old_net), "oldGross": str(change.old_gross),
        "newNet": str(change.new_net), "newGross": str(change.new_gross),
        "diffNet": str(change.diff_net), "diffGross": str(change.diff_gross),
    }


def changes_of(
    db: Session, *, order_id: uuid.UUID
) -> list[tuple[ServiceOrderPriceChange, ServiceOrderPriceChangeAnswer | None]]:
    """Every price change of the order with what became of it (None: open), oldest first — one
    statement, so the order's read keeps its count (KAN-996)."""

    return [
        (change, answer)
        for change, answer in db.execute(
            select(ServiceOrderPriceChange, ServiceOrderPriceChangeAnswer)
            .outerjoin(
                ServiceOrderPriceChangeAnswer,
                ServiceOrderPriceChangeAnswer.price_change_id == ServiceOrderPriceChange.id,
            )
            .where(ServiceOrderPriceChange.service_order_id == order_id)
            .order_by(ServiceOrderPriceChange.raised_at, ServiceOrderPriceChange.id)
        ).tuples()
    ]


def withdraw_open(db: Session, *, order: ServiceOrder, position_id: uuid.UUID, actor_id: uuid.UUID) -> None:
    """The line's price changed again, or the line went, before an answer: its open price
    change is withdrawn — nobody is asked about a price no longer meant."""

    _withdraw(db, order=order, position_ids=[position_id], actor_id=actor_id)


def _withdraw(db: Session, *, order: ServiceOrder, position_ids: list[uuid.UUID], actor_id: uuid.UUID) -> None:
    """One read for all the lines named, then one answer «withdrawn» per open item."""

    if not position_ids:
        return
    answered = select(ServiceOrderPriceChangeAnswer.price_change_id)
    for change in db.scalars(
        select(ServiceOrderPriceChange).where(
            ServiceOrderPriceChange.service_order_id == order.id,
            ServiceOrderPriceChange.position_id.in_(position_ids),
            ServiceOrderPriceChange.id.not_in(answered),
        )
        .order_by(ServiceOrderPriceChange.raised_at, ServiceOrderPriceChange.id)
    ):
        db.add(
            ServiceOrderPriceChangeAnswer(
                tenant_id=order.tenant_id, service_order_id=order.id, price_change_id=change.id,
                result=PriceChangeResult.WITHDRAWN, recorded_at=utcnow(), recorded_by=actor_id,
                created_by=actor_id, updated_by=actor_id,
            )
        )
        record_audit_event(
            db, entity_type=ORDER_ENTITY_TYPE, entity_id=order.id, tenant_id=order.tenant_id,
            action="service_order_price_withdrawn", actor_id=actor_id,
            after=price_change_snapshot(change),
        )


def withdraw_open_of_job(
    db: Session, *, order: ServiceOrder, positions: list[ServiceOrderPosition], actor_id: uuid.UUID
) -> None:
    """A job declined, stopped or removed: its lines' open price changes are withdrawn — nothing
    on it is asked any more (decision 54), so nothing may wait for an answer."""

    _withdraw(db, order=order, position_ids=[position.id for position in positions], actor_id=actor_id)


def open_changes(
    changes: list[tuple[ServiceOrderPriceChange, ServiceOrderPriceChangeAnswer | None]],
    jobs: list[ServiceOrderJob], positions: list[ServiceOrderPosition],
) -> list[ServiceOrderPriceChange]:
    """The price changes still waiting for the answer on a line of a live accepted job — what
    stops «Rechnungsbereit» (`service_order_billing_price_change_open`)."""

    # A stopped job is never changed or answered again (decision 54): what it held is withdrawn
    # when it stops; one stopped before that is not waited for either.
    accepted = {
        job.id for job in jobs
        if job.answer_state is JobAnswerState.ACCEPTED and job.removed_at is None and job.stopped_at is None
    }
    present = {p.id for p in positions if p.job_id in accepted}
    return [c for c, answer in changes if answer is None and c.position_id in present]


def answer_price_change(
    db: Session, *, order: ServiceOrder, price_change_id: uuid.UUID, actor_id: uuid.UUID,
    result: AnswerResult, channel: AnswerChannel, note: str | None,
) -> None:
    """The customer's answer to a «Preisänderung», at the desk, with the job answer's fields.
    Yes: the line takes the new price as it was typed (or proposed). No: the old price stays;
    the difference is the Betrieb's cost, read from the declined item. Moves the order's version
    once, with its history row. Does not commit."""

    refuse_frozen(order)
    change = db.scalar(
        select(ServiceOrderPriceChange).where(
            ServiceOrderPriceChange.id == price_change_id,
            ServiceOrderPriceChange.service_order_id == order.id,
            ServiceOrderPriceChange.tenant_id == order.tenant_id,
        )
    )
    if change is None:
        raise NotFoundError(f"Price change {price_change_id} was not found.")
    done = db.scalar(
        select(ServiceOrderPriceChangeAnswer).where(ServiceOrderPriceChangeAnswer.price_change_id == change.id)
    )
    if done is not None:
        raise ConflictError(
            "This price change has already been answered.",
            details={"reason": "service_order_price_change_already_answered", "result": done.result.value},
        )
    position = db.get(ServiceOrderPosition, change.position_id)
    job = db.get(ServiceOrderJob, change.job_id)
    if position is None or job is None or job.removed_at is not None or position.job_id != job.id:
        raise NotFoundError(f"Price change {price_change_id} was not found.")
    if job.stopped_at is not None:
        raise ConflictError(
            f"Job «{job.name}» was stopped and can no longer be changed — further work is a new job.",
            details={"reason": "service_order_job_stopped"},
        )
    if job.answer_state is not JobAnswerState.ACCEPTED:
        raise ConflictError(
            f"Job «{job.name}» is no longer accepted, so its price change is not asked any more.",
            details={"reason": "service_order_price_change_job_not_accepted"},
        )
    text = (note or "").strip() or None
    if text is not None and len(text) > PRICE_CHANGE_NOTE_LENGTH:
        raise UnprocessableEntityError(
            f"A note has at most {PRICE_CHANGE_NOTE_LENGTH} characters.",
            details={"reason": "service_order_answer_note_too_long"},
        )
    if result is AnswerResult.DECLINED and text is None:
        raise UnprocessableEntityError(
            "A declined price change needs a note.", details={"reason": "service_order_price_change_note_required"}
        )
    now = utcnow()
    db.add(
        ServiceOrderPriceChangeAnswer(
            tenant_id=order.tenant_id, service_order_id=order.id, price_change_id=change.id,
            result=PriceChangeResult(result.value), channel=channel, note=text, recorded_at=now,
            recorded_by=actor_id, created_by=actor_id, updated_by=actor_id,
        )
    )
    before = {"positionId": str(position.id), "unitPrice": str(position.unit_price),
              "priceEntered": position.price_entered.value if position.price_entered else None}
    if result is AnswerResult.ACCEPTED:
        position.unit_price, position.price_entered = change.new_unit_price, change.new_price_entered
        position.vat_rate, position.rate_source = change.new_vat_rate, change.new_rate_source
        position.labour_rate_id, position.rate_valid_from = change.new_labour_rate_id, change.new_rate_valid_from
        position.priced_at, position.priced_by = now, actor_id
        position.updated_by = actor_id
    record_order_change(
        db, order, action="service_order_price_answered", actor_id=actor_id, before=before,
        after={**price_change_snapshot(change), "result": result.value, "channel": channel.value, "note": text,
               "unitPrice": str(position.unit_price)},
        reason=text,
    )
