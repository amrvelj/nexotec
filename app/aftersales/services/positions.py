"""Jobs and positions on the workshop order (KAN-810; build slice 1, tables 3.2
and 3.3; rulings 177, 178, 183; checks 11, 12, 47, 48).

Table 3.3, as far as this slice goes («done» and «time to bill» come with
KAN-814 and KAN-816):

| What happens | In state | Result | Refused when |
| --- | --- | --- | --- |
| Add or change | Open | The typed price leads (decision 15); up to four decimals per unit (decision 23) | The order is frozen; the job is stopped (KAN-811) |
| Delete | Open | Gone | Time was clocked on it (decision 64) |

A change of an accepted job's positions follows the customer's answer
(KAN-811, `answers.py`): it asks first while somebody is clocked on the job
(ruling 49); since KAN-1005 PR-6 an addition to a job accepted with a price is
its own job «Ergänzung n», and a line costing more is asked there as a whole (`additions.py`,
ruling 188) — the reset of ruling 30 is gone.

A job (table 3.2) gets a name and the billing category; it is deleted only
while draft, waiting or declined, and never with clocked time. Recording the
customer's answer is `answers.py` (KAN-811).

**Labour.** A position names its labour category. By time, the time is typed
in the Betrieb's unit at the order's location (O18/O19 through
`platform.public.labour_time_unit`) and kept with that unit and its work
units per hour (check 48); the amount is hours × the hourly price (ruling
183). The price, when none is typed, is the rate «which applies here»
(`platform.public.labour_rate_for`: the invoice recipient's agreement first,
else the category rate at the order's location on the order's day) as it was
typed in Dealer Administration, net or gross (ruling 177) — and the position
keeps where it came from (check 11). A typed price is kept as typed, net or
gross (check 12). A fixed price is always typed.

**An article** (KAN-964 PR-4; slice 2, section 3.3; ADR-275 (1)): one line per
item, naming Parts' article (`parts.public.article_for_line`, at the order's
location) with its quantity in the article's unit (the one rule for a quantity,
`parts.public.check_quantity`: above zero, whole unless the unit takes
decimals). A price left out is the one Parts proposes now, in the order of
decision 105, kept as Parts keeps it — net or with VAT (P7, check 105) — with its
source (ruling 18); a typed price leads, as for labour. The line keeps the
article's purchase price as its cost per unit (decisions 103, 104; ruling 192),
none: «cost missing». A later price on the article changes no line (check 106).
The money is the one calculation (`order_money.position_line`: quantity × price),
so an article added to an accepted job is an addition like any priced line
(`additions.target_job`, `settle_change`).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.aftersales.models.order_planning import ReleaseCause
from app.aftersales.models.service_order import (
    LABEL_LENGTH,
    UNIT_LABEL_LENGTH,
    ArticlePriceSource,
    BillingCategory,
    JobAnswerState,
    LabourTimeUnit,
    PositionKind,
    PositionState,
    RateSource,
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderJobAnswer,
    ServiceOrderPosition,
    live_job,
)
from app.aftersales.models.work_needs import ServiceOrderJobQualification
from app.aftersales.services import (
    additions,
    answers,
    billing,
    booking_releases,
    work_ends,
    work_guard,
    workshop_status,
)
from app.aftersales.services.service_order import record_order_change, refuse_frozen
from app.core.base import utcnow
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.money import UNIT_PRICE_PLACES, PriceEntry
from app.parts.public import ArticleForLine, article_for_line, check_quantity
from app.platform.public import (
    LabourRateSource,
    get_dealership_or_404,
    labour_category_labels,
    labour_rate_for,
    labour_time_unit,
)

_TIME_PLACES = 2
_DELETABLE_JOB_STATES = frozenset({JobAnswerState.DRAFT, JobAnswerState.WAITING, JobAnswerState.DECLINED})
_LABOUR = frozenset({PositionKind.LABOUR_FIXED, PositionKind.LABOUR_TIME})


def _places(value: Decimal) -> int:
    exponent = value.as_tuple().exponent
    return -exponent if isinstance(exponent, int) and exponent < 0 else 0


# --- jobs -----------------------------------------------------------------------------------


def get_job_or_404(db: Session, *, order: ServiceOrder, job_id: uuid.UUID) -> ServiceOrderJob:
    job = db.scalar(
        select(ServiceOrderJob).where(
            ServiceOrderJob.id == job_id, ServiceOrderJob.service_order_id == order.id, live_job()
        )
    )
    if job is None:
        raise NotFoundError(f"Job {job_id} was not found.")
    return job


def _job_snapshot(job: ServiceOrderJob) -> dict[str, Any]:
    return {
        "jobId": str(job.id),
        "name": job.name,
        "billingCategory": job.billing_category.value,
        "answerState": job.answer_state.value,
    }


def _name(value: str, what: str) -> str:
    name = value.strip()
    if not name:
        raise UnprocessableEntityError(f"{what} needs a name.", details={"reason": "service_order_job_name_required"})
    return name


def stage_job(
    db: Session, *, order: ServiceOrder, actor_id: uuid.UUID, name: str, billing_category: BillingCategory,
    refresh: bool = True,
) -> ServiceOrderJob:
    """A new job after the order's others, in the caller's transaction: `add_job` commits it, and a
    package put onto the order commits it with its positions (KAN-1667). `refresh`: as
    `record_order_change` takes it."""

    refuse_frozen(order)
    last = db.scalar(select(func.max(ServiceOrderJob.sort_index)).where(ServiceOrderJob.service_order_id == order.id))
    job = ServiceOrderJob(
        tenant_id=order.tenant_id,
        service_order_id=order.id,
        sort_index=(last or 0) + 1,
        name=_name(name, "A job"),
        billing_category=billing_category,
        answer_state=JobAnswerState.DRAFT,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(job)
    db.flush()
    record_order_change(
        db, order, action="service_order_job_added", actor_id=actor_id, after=_job_snapshot(job), refresh=refresh
    )
    return job


def add_job(
    db: Session, *, order: ServiceOrder, actor_id: uuid.UUID, name: str, billing_category: BillingCategory
) -> ServiceOrderJob:
    job = stage_job(db, order=order, actor_id=actor_id, name=name, billing_category=billing_category)
    db.commit()
    return job


def rename_job(db: Session, *, order: ServiceOrder, job: ServiceOrderJob, actor_id: uuid.UUID, name: str) -> None:
    refuse_frozen(order)
    answers.refuse_stopped(job)
    before = _job_snapshot(job)
    job.name = _name(name, "A job")
    job.updated_by = actor_id
    if job.name != before["name"]:
        record_order_change(
            db, order, action="service_order_job_changed", actor_id=actor_id, before=before, after=_job_snapshot(job)
        )
    db.commit()


def delete_job(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, actor_id: uuid.UUID,
    session_factory: Callable[[], Session],
) -> None:
    """Table 3.2: gone while draft, waiting or declined; never with clocked time (decision 64), nor
    while it holds a failed check open (KAN-891: declining it ends the fail, deleting does not).
    ADR-278 (2), check 213 (KAN-1005): a job that has an answer is never deleted — it is marked
    removed, and stays with its answers, their lines and its history; its positions go (what
    the customer answered is kept in the answer's lines). A job without an answer is deleted —
    unless it is an «Ergänzung» (KAN-1005 PR-6): removed too, so its number is never reused.
    KAN-812 (decision 18, check 20): its work that has not started is released in the planner
    after the commit, each on a session of its own; what has started is kept."""

    refuse_frozen(order)
    if job.answer_state not in _DELETABLE_JOB_STATES:
        raise ConflictError(
            f"Job «{job.name}» has been accepted and cannot be deleted — record the customer's answer instead.",
            details={"reason": "service_order_job_accepted"},
        )
    if work_guard.time_clocked_on_job(db, tenant_id=order.tenant_id, job_id=job.id):
        raise ConflictError(
            f"Time has been clocked on job «{job.name}», so it cannot be deleted — decline it instead.",
            details={"reason": "service_order_job_time_clocked"},
        )
    refuse_fail_held(db, order=order, job=job)
    before = _job_snapshot(job)
    decided = booking_releases.decide(
        db, order=order, cause=ReleaseCause.JOB_DELETED, actor_id=actor_id, job_id=job.id, not_started_only=True
    )
    kept = booking_releases.kept_started(db, order=order, job_id=job.id)
    job_positions = list(db.scalars(select(ServiceOrderPosition).where(ServiceOrderPosition.job_id == job.id)))
    # KAN-1005 PR-6: a removed job's lines are asked nothing more — open copies replacing them go.
    additions.withdraw_for_lines(
        db, order=order, position_ids=[p.id for p in job_positions], actor_id=actor_id, why="job removed"
    )
    for position in job_positions:
        db.delete(position)
    answered = db.scalar(select(ServiceOrderJobAnswer.id).where(ServiceOrderJobAnswer.job_id == job.id).limit(1))
    # KAN-1005 PR-6: an «Ergänzung» job is kept as removed too, so its number is never given again.
    keep = answered is not None or job.addition_number is not None
    db.flush()
    if not keep:
        # KAN-1389: its needs go with it (a removed job keeps them, as it keeps its answers).
        db.execute(delete(ServiceOrderJobQualification).where(ServiceOrderJobQualification.job_id == job.id))
        db.delete(job)
    else:
        job.removed_at, job.removed_by, job.updated_by = utcnow(), actor_id, actor_id
    record_order_change(
        db, order, action="service_order_job_deleted", actor_id=actor_id, before=before,
        after={"bookingsReleased": [str(row.booking_id) for row in decided],
               "bookingsKept": [str(record.id) for record in kept],
               # ADR-278 (2): kept, marked removed, with its answers.
               "removed": keep},
    )
    db.commit()
    booking_releases.carry_out(session_factory, [row.id for row in decided])


# --- the labour rate and the unit -------------------------------------------------------------


@dataclass(frozen=True)
class RateProposal:
    """The rate «which applies here» for a category on this order (check 11)."""

    category_id: uuid.UUID
    found: bool
    source: RateSource | None
    rate_id: uuid.UUID | None
    valid_from: Any
    amount: Decimal | None
    entered: PriceEntry | None
    vat_rate: Decimal | None


_SOURCE = {LabourRateSource.AGREEMENT: RateSource.AGREEMENT, LabourRateSource.CATEGORY_RATE: RateSource.CATEGORY_RATE}


def _vat_rate(db: Session, order: ServiceOrder) -> Decimal | None:
    return get_dealership_or_404(db, order.tenant_id).vat_rate


def _category_label(db: Session, order: ServiceOrder, category_id: uuid.UUID) -> str:
    label = labour_category_labels(db, dealership_id=order.tenant_id, category_ids=[category_id]).get(category_id)
    if label is None:
        raise UnprocessableEntityError(
            "This labour category is not one of this business's.",
            details={"reason": "service_order_labour_category_unknown"},
        )
    return label.name[:200]


def propose_rate(db: Session, *, order: ServiceOrder, category_id: uuid.UUID) -> RateProposal:
    _category_label(db, order, category_id)
    return _proposal(db, order=order, category_id=category_id, vat_rate=_vat_rate(db, order))


def _proposal(db: Session, *, order: ServiceOrder, category_id: uuid.UUID, vat_rate: Decimal | None) -> RateProposal:
    """`propose_rate` for a category the caller has checked, with the Betrieb's VAT rate it has
    read (KAN-1039: adding a position asked both twice)."""

    answer = labour_rate_for(
        db,
        dealership_id=order.tenant_id,
        category_id=category_id,
        location_id=order.location_id,
        on=order.order_date,
        invoice_recipient_contact_id=order.invoice_recipient_contact_id,
    )
    if not answer.found or answer.source is None:
        return RateProposal(category_id, False, None, None, None, None, None, vat_rate)
    return RateProposal(
        category_id=category_id,
        found=True,
        source=_SOURCE[answer.source],
        rate_id=answer.rate_id,
        valid_from=answer.valid_from,
        amount=answer.amount,
        entered=answer.entered,
        vat_rate=vat_rate,
    )


@dataclass(frozen=True)
class TimeUnitInForce:
    unit: LabourTimeUnit
    work_units_per_hour: Decimal | None


def time_unit_in_force(db: Session, *, order: ServiceOrder) -> TimeUnitInForce:
    """O18/O19 at the order's location (ruling 183): hours, or work units with their number per hour."""

    unit = labour_time_unit(db, dealership_id=order.tenant_id, location_id=order.location_id)
    if unit.unit == LabourTimeUnit.WORK_UNITS.value:
        return TimeUnitInForce(LabourTimeUnit.WORK_UNITS, unit.work_units_per_hour)
    return TimeUnitInForce(LabourTimeUnit.HOURS, None)


# --- positions ---------------------------------------------------------------------------------


@dataclass
class PositionInput:
    """What the advisor typed, for a new position or a change (`*_set` says a
    field was sent at all, so «left out» and «cleared» differ)."""

    text: str | None = None
    labour_category_id: uuid.UUID | None = None
    time: Decimal | None = None
    time_unit: LabourTimeUnit | None = None
    unit_price: Decimal | None = None
    price_entered: PriceEntry | None = None
    # «Prüfung nötig» (section 3.6, KAN-815): labour only; None on a change = left out.
    check_needed: bool | None = None
    # KAN-964 PR-4: an article position's article (on a new line only) and its quantity.
    article_id: uuid.UUID | None = None
    quantity: Decimal | None = None
    category_set: bool = False
    time_set: bool = False
    quantity_set: bool = False
    price_set: bool = False
    entered_set: bool = False
    unit_set: bool = False


def get_position_or_404(db: Session, *, order: ServiceOrder, position_id: uuid.UUID) -> ServiceOrderPosition:
    position = db.scalar(
        select(ServiceOrderPosition).where(
            ServiceOrderPosition.id == position_id, ServiceOrderPosition.service_order_id == order.id
        )
    )
    if position is None:
        raise NotFoundError(f"Position {position_id} was not found.")
    return position


def _snapshot(position: ServiceOrderPosition) -> dict[str, Any]:
    return {
        "positionId": str(position.id),
        "jobId": str(position.job_id),
        "kind": position.kind.value,
        "text": position.text,
        "labourCategoryId": str(position.labour_category_id) if position.labour_category_id else None,
        "time": str(position.time_quantity) if position.time_quantity is not None else None,
        "timeUnit": position.time_unit.value if position.time_unit else None,
        "workUnitsPerHour": str(position.work_units_per_hour) if position.work_units_per_hour is not None else None,
        "unitPrice": str(position.unit_price) if position.unit_price is not None else None,
        "priceEntered": position.price_entered.value if position.price_entered else None,
        "vatRate": str(position.vat_rate) if position.vat_rate is not None else None,
        "rateSource": position.rate_source.value if position.rate_source else None,
        "labourRateId": str(position.labour_rate_id) if position.labour_rate_id else None,
        "checkNeeded": bool(position.check_needed),
        # KAN-964 PR-4: the article line's own.
        "articleId": str(position.article_id) if position.article_id else None,
        "articleNumber": position.article_number,
        "quantity": str(position.quantity) if position.quantity is not None else None,
        "unit": position.unit_label,
        "priceSource": position.price_source.value if position.price_source else None,
        "unitCost": str(position.unit_cost) if position.unit_cost is not None else None,
        "inHouse": bool(position.in_house),
    }


def _refuse_shape(kind: PositionKind, *, category_id: uuid.UUID | None, time: Decimal | None,
                  price: Decimal | None, entered: PriceEntry | None, check_needed: bool | None = None,
                  article_id: uuid.UUID | None = None, quantity: Decimal | None = None) -> None:
    """What each kind holds. A refusal names the field."""

    def refuse(field: str, message: str) -> None:
        raise UnprocessableEntityError(message, details={"reason": "service_order_position_incomplete", "field": field})

    if kind is PositionKind.ARTICLE:
        if category_id is not None or time is not None:
            refuse("kind", "An article position carries no labour category or time.")
        if check_needed:
            refuse("checkNeeded", "Only labour can need a quality check.")
        if article_id is None:
            refuse("articleId", "An article position names its article.")
        if quantity is None:
            refuse("quantity", "An article position needs its quantity.")
        if price is not None and entered is None:
            refuse("priceEntered", "A typed price says whether it is net or with VAT.")
        return
    if article_id is not None or quantity is not None:
        refuse("kind", "Only an article position names an article and a quantity.")
    if kind is PositionKind.TEXT:
        if category_id is not None or time is not None or price is not None:
            refuse("kind", "A text position carries no labour category, time or price.")
        if check_needed:
            refuse("checkNeeded", "Only labour can need a quality check.")
        return
    if category_id is None:
        refuse("labourCategoryId", "A labour position names its labour category.")
    if kind is PositionKind.LABOUR_TIME and time is None:
        refuse("time", "Labour by time needs its time.")
    if kind is PositionKind.LABOUR_FIXED and price is None:
        refuse("unitPrice", "Labour at a fixed price needs its price.")
    if price is not None and entered is None:
        refuse("priceEntered", "A typed price says whether it is net or with VAT.")


def _check_time(value: Decimal) -> None:
    if value <= 0:
        raise UnprocessableEntityError(
            "A labour time is above zero.", details={"reason": "service_order_time_not_positive"}
        )
    if _places(value) > _TIME_PLACES:
        raise UnprocessableEntityError(
            f"A labour time has at most {_TIME_PLACES} decimals.",
            details={"reason": "service_order_time_too_many_decimals"},
        )


def _check_price(value: Decimal) -> None:
    if value < 0:
        raise UnprocessableEntityError("A price is not below zero.", details={"reason": "service_order_price_negative"})
    if _places(value) > UNIT_PRICE_PLACES:
        raise UnprocessableEntityError(
            f"A price has at most {UNIT_PRICE_PLACES} decimals.",
            details={"reason": "service_order_price_too_many_decimals"},
        )


ARTICLE_UNKNOWN = "service_order_article_unknown"
ARTICLE_INACTIVE = "service_order_article_inactive"
ARTICLE_PRICE_MISSING = "service_order_article_price_missing"


def _article(
    db: Session, order: ServiceOrder, article_id: uuid.UUID, *, for_a_new_line: bool
) -> ArticleForLine:
    """The article as a line takes it at the order's location, now. Another Betrieb's id is
    refused like one that names nothing (rule 7). A new line refuses an inactive or merged
    article (section 3.1: «not offered on orders»); a line that has it keeps working with it."""

    article = article_for_line(db, dealership_id=order.tenant_id, article_id=article_id, location_id=order.location_id)
    if article is None:
        raise UnprocessableEntityError(
            "This article is not one of this business's.",
            details={"reason": ARTICLE_UNKNOWN, "field": "articleId"},
        )
    if for_a_new_line and not article.is_active:
        raise ConflictError(
            "This article is no longer active, so it is not put on an order.",
            details={"reason": ARTICLE_INACTIVE, "field": "articleId"},
        )
    return article


def apply_article(position: ServiceOrderPosition, article: ArticleForLine) -> None:
    """The one rule for what a new article line copies (also the catalogue's, KAN-964 PR-6). The article's copies on a new line (rule 2's pattern), its unit, «in the house» and its
    cost per unit — the purchase price in force now (decisions 103, 104; ruling 192)."""

    position.article_id = article.article_id
    position.article_number = article.number
    position.article_label = article.name[:LABEL_LENGTH]
    position.article_label_refreshed_at = utcnow()
    position.unit_label = article.unit_name[:UNIT_LABEL_LENGTH]
    position.in_house = article.in_house
    position.unit_cost = article.purchase_price


def _apply_quantity(position: ServiceOrderPosition, quantity: Decimal, article: ArticleForLine) -> None:
    """Decision 189 through Parts' one rule for a quantity field: above zero, whole unless the
    article's unit takes decimals, three decimals at most."""

    position.quantity = check_quantity(quantity, takes_decimals=article.unit_takes_decimals, field="quantity")


def _apply_time(db: Session, order: ServiceOrder, position: ServiceOrderPosition, data: PositionInput) -> None:
    """The time in the unit in force at the order's location, kept with that unit (check 48)."""

    if data.time is None:
        position.time_quantity = position.time_unit = position.work_units_per_hour = None
        return
    _check_time(data.time)
    in_force = time_unit_in_force(db, order=order)
    if data.time_unit is not None and data.time_unit is not in_force.unit:
        raise ConflictError(
            f"Labour time is entered in {in_force.unit.value.replace('_', ' ')} here now — check the time and enter it again.",
            details={"reason": "service_order_time_unit_changed", "timeUnit": in_force.unit.value},
        )
    position.time_quantity = data.time
    position.time_unit = in_force.unit
    position.work_units_per_hour = in_force.work_units_per_hour


def _unit_would_move(db: Session, order: ServiceOrder, position: ServiceOrderPosition, time: Decimal | None) -> bool:
    """Whether `_apply_time` would keep `time` in another unit than the position's (KAN-895)."""

    if time is None or position.time_quantity is None:
        return False
    in_force = time_unit_in_force(db, order=order)
    return (in_force.unit, in_force.work_units_per_hour) != (position.time_unit, position.work_units_per_hour)


def _apply_price(
    db: Session, order: ServiceOrder, position: ServiceOrderPosition, data: PositionInput, *, actor_id: uuid.UUID,
    category_checked: bool = False, article: ArticleForLine | None = None,
) -> None:
    """The typed price leads (check 12); without one, labour by time takes the rate
    which applies here and names its source (check 11), and an article the price Parts
    proposes now with its source (decision 105, ruling 18; `article` is required then).
    `category_checked`: the caller has just read the position's category as one of this
    Betrieb's (`_category_label`)."""

    if position.kind is PositionKind.TEXT:
        position.unit_price = position.price_entered = position.vat_rate = None
        position.rate_source = position.labour_rate_id = position.rate_valid_from = None
        return
    vat_rate = _vat_rate(db, order)
    if vat_rate is None:
        raise ConflictError(
            "No VAT rate is set for this business yet, so no price can be entered.",
            details={"reason": "service_order_vat_rate_not_set"},
        )
    if position.kind is PositionKind.ARTICLE:
        if data.unit_price is not None:
            _check_price(data.unit_price)
            position.unit_price, position.price_entered = data.unit_price, data.price_entered
            position.price_source = ArticlePriceSource.TYPED
        else:
            assert article is not None, "an article's price is proposed from the article"
            if article.proposed_price is None or article.price_entered is None or article.price_source is None:
                raise ConflictError(
                    "No price is kept for this article at this location — type the price.",
                    details={"reason": ARTICLE_PRICE_MISSING, "field": "unitPrice"},
                )
            position.unit_price, position.price_entered = article.proposed_price, article.price_entered
            position.price_source = ArticlePriceSource(article.price_source)
    elif data.unit_price is not None:
        _check_price(data.unit_price)
        position.unit_price, position.price_entered = data.unit_price, data.price_entered
        position.rate_source, position.labour_rate_id, position.rate_valid_from = RateSource.TYPED, None, None
    else:
        assert position.labour_category_id is not None
        if not category_checked:
            _category_label(db, order, position.labour_category_id)
        proposal = _proposal(db, order=order, category_id=position.labour_category_id, vat_rate=vat_rate)
        if not proposal.found or proposal.amount is None:
            raise ConflictError(
                "No labour rate applies to this category at this location on the order's day — type the price.",
                details={"reason": "service_order_labour_rate_missing"},
            )
        position.unit_price, position.price_entered = proposal.amount, proposal.entered
        position.rate_source, position.labour_rate_id = proposal.source, proposal.rate_id
        position.rate_valid_from = proposal.valid_from
    position.vat_rate = vat_rate
    position.priced_at = utcnow()
    position.priced_by = actor_id


def add_position(
    db: Session,
    *,
    order: ServiceOrder,
    job: ServiceOrderJob,
    actor_id: uuid.UUID,
    kind: PositionKind,
    data: PositionInput,
    confirmed: bool = False,
) -> tuple[ServiceOrderPosition, workshop_status.Refreshed]:
    """`confirmed`: the advisor confirmed a change while somebody is clocked on the job (check 6).
    Commits. KAN-1039: the order's rows are read once, after the position is in; the workshop
    status works from them (only the job and the order change after that read). KAN-1005 PR-6:
    a new priced line on a job accepted with a price lands on its «Ergänzung». Answers the position and what the refresh read and worked out, for the order's
    read."""

    refuse_frozen(order)
    answers.refuse_stopped(job)
    answers.refuse_unconfirmed_change_while_clocked(db, order=order, job=job, confirmed=confirmed)
    _refuse_shape(kind, category_id=data.labour_category_id, time=data.time, price=data.unit_price,
                  entered=data.price_entered, check_needed=data.check_needed, article_id=data.article_id,
                  quantity=data.quantity)
    article = None
    if kind is PositionKind.ARTICLE:
        assert data.article_id is not None
        article = _article(db, order, data.article_id, for_a_new_line=True)
    # An article line's text is the article's name unless the advisor typed one.
    text = (data.text or "").strip() or (article.name[:1000] if article is not None else "")
    if not text:
        raise UnprocessableEntityError(
            "A position needs its text.", details={"reason": "service_order_position_incomplete", "field": "text"}
        )
    position = ServiceOrderPosition(
        tenant_id=order.tenant_id,
        service_order_id=order.id,
        job_id=job.id,
        kind=kind,
        text=text,
        created_by=actor_id,
        updated_by=actor_id,
    )
    if kind in _LABOUR:
        assert data.labour_category_id is not None
        position.labour_category_id = data.labour_category_id
        position.labour_category_label = _category_label(db, order, data.labour_category_id)
        position.labour_category_label_refreshed_at = utcnow()
        _apply_time(db, order, position, data)
        position.check_needed = bool(data.check_needed)
    if article is not None:
        assert data.quantity is not None
        apply_article(position, article)
        _apply_quantity(position, data.quantity, article)
    _apply_price(db, order, position, data, actor_id=actor_id, category_checked=kind in _LABOUR, article=article)
    # KAN-1005 PR-6 (D3 = A, check 136): a new priced line on a job accepted with a price is an
    # asked addition (the one function, `additions.additions_of`) — it goes onto the job's
    # «Ergänzung», which alone waits for the answer. A text moves no amount (decision 31).
    target = additions.target_job(db, order=order, job=job, new_lines=[position], actor_id=actor_id)
    last = db.scalar(select(func.max(ServiceOrderPosition.sort_index)).where(ServiceOrderPosition.job_id == target.id))
    position.job_id, position.sort_index = target.id, (last or 0) + 1
    db.add(position)
    db.flush()
    # The history row keeps the position as entered (KAN-1039 review): taken before `read_rows`,
    # which reloads the rows as stored («100.0000» for a typed «100»).
    after = _snapshot(position)
    rows = workshop_status.read_rows(db, order)
    record_order_change(db, order, action="service_order_position_added", actor_id=actor_id, after=after, refresh=False)
    refreshed = workshop_status.refresh_with(db, order, rows=rows)
    db.commit()
    return position, refreshed


def _price_facts(position: ServiceOrderPosition) -> tuple[Any, ...]:
    return (position.unit_price, position.price_entered, position.rate_source, position.labour_rate_id,
            position.price_source)


def _refuse_change_shape(position: ServiceOrderPosition, data: PositionInput) -> None:
    """A change sends only what the position's kind holds, as a new position does."""

    def refuse(field: str, message: str) -> None:
        raise UnprocessableEntityError(message, details={"reason": "service_order_position_incomplete", "field": field})

    if position.kind is PositionKind.TEXT and (
        data.category_set or data.time_set or data.price_set or data.entered_set or data.unit_set
    ):
        refuse("kind", "A text position carries no labour category, time or price.")
    if position.kind is PositionKind.TEXT and data.check_needed:
        refuse("checkNeeded", "Only labour can need a quality check.")
    if position.kind is PositionKind.ARTICLE:
        if data.category_set or data.time_set or data.unit_set:
            refuse("kind", "An article position carries no labour category or time.")
        if data.check_needed:
            refuse("checkNeeded", "Only labour can need a quality check.")
        if data.quantity_set and data.quantity is None:
            refuse("quantity", "An article position needs its quantity.")
        if data.price_set and data.unit_price is not None and data.price_entered is None:
            refuse("priceEntered", "A typed price says whether it is net or with VAT.")
    elif data.quantity_set:
        refuse("kind", "Only an article position has a quantity.")
    if data.entered_set and not data.price_set:
        refuse("unitPrice", "Whether a price is net or with VAT is sent with the price.")
    # KAN-838: a time unit is checked against the time it came with (ADR-226), never
    # relabelled; sent alone it would change nothing, so it is refused, not ignored.
    if data.unit_set and not data.time_set:
        refuse("time", "The time unit is sent with the time it was typed in.")


def refuse_done(position: ServiceOrderPosition) -> None:
    """Table 3.3 (KAN-814): a position is added, changed or deleted while it is open — a
    done one is opened again first."""

    if position.state is PositionState.DONE:
        raise ConflictError(
            "This position is done — open it again before changing it.",
            details={"reason": "service_order_position_done"},
        )


def _job_of(db: Session, position: ServiceOrderPosition) -> ServiceOrderJob:
    job = db.get(ServiceOrderJob, position.job_id)
    assert job is not None, "a position belongs to a job"
    return job


def change_position(
    db: Session, *, order: ServiceOrder, position: ServiceOrderPosition, actor_id: uuid.UUID, data: PositionInput,
    confirmed: bool = False,
) -> ServiceOrderPosition:
    """A change keeps what was not sent.

    - A time sent again is read in the unit in force now; a time not sent keeps the unit
      it was typed in (check 48). A time change keeps the position's hourly price and
      its source: the amount is the new hours × the kept rate. A rate proposed once is
      never asked again behind the advisor's back (ruling 178) — after a change of the
      invoice recipient too.
    - A price sent leads (check 12); `unitPrice: null` on labour by time takes the rate
      which applies now. A category changed takes that category's rate for a proposed
      price and keeps a typed one.
    - `pricedAt`/`pricedBy` move only when the price itself changes (section 3.2).
    - On a job accepted with a price (KAN-1005 PR-6): the quantity above the answered one goes
      onto its «Ergänzung» as a whole when the line now costs more than agreed, else it is applied —
      the job stays accepted (checks 136, 142, 143); a text alone moves nothing.
    - A done position is not changed (table 3.3, KAN-814).
    """

    refuse_frozen(order)
    refuse_done(position)
    job = _job_of(db, position)
    answers.refuse_stopped(job)
    answers.refuse_unconfirmed_change_while_clocked(db, order=order, job=job, confirmed=confirmed)
    _refuse_change_shape(position, data)
    if data.check_needed is False:
        refuse_fail_held(db, order=order, position=position)
    before = _snapshot(position)
    # KAN-1005 PR-6: the line before the change — what it goes back to when the change is asked.
    before_line = additions.line_state(position)
    if data.text is not None:
        text = data.text.strip()
        if not text:
            raise UnprocessableEntityError(
                "A position needs its text.", details={"reason": "service_order_position_incomplete", "field": "text"}
            )
        position.text = text
    if position.kind is PositionKind.ARTICLE:
        _change_article_line(db, order, position, data, actor_id=actor_id)
    elif position.kind is not PositionKind.TEXT:
        category_id = data.labour_category_id if data.category_set else position.labour_category_id
        time = data.time if data.time_set else position.time_quantity
        category_changed = data.category_set and category_id != position.labour_category_id
        if data.price_set:
            price, entered = data.unit_price, data.price_entered
        elif position.rate_source is RateSource.TYPED:
            price, entered = position.unit_price, position.price_entered
        else:
            price, entered = None, None
        _refuse_shape(position.kind, category_id=category_id, time=time, price=price, entered=entered)
        if category_changed:
            assert category_id is not None
            position.labour_category_id = category_id
            position.labour_category_label = _category_label(db, order, category_id)
            position.labour_category_label_refreshed_at = utcnow()
        if data.time_set:
            if data.time != position.time_quantity or _unit_would_move(db, order, position, data.time):
                # KAN-816: a chosen time to bill locks the position's time (table 3.3) — its unit
                # too (KAN-895): the same quantity sent again after the location's unit changed
                # (hours ↔ AW, or AW per hour) would be kept in the unit in force.
                billing.refuse_time_locked(db, position)
            _apply_time(db, order, position, PositionInput(time=data.time, time_unit=data.time_unit))
        if data.price_set or (category_changed and position.rate_source is not RateSource.TYPED):
            priced = (_price_facts(position), position.priced_at, position.priced_by, position.vat_rate)
            _apply_price(
                db, order, position, PositionInput(unit_price=price, price_entered=entered), actor_id=actor_id,
                category_checked=category_changed,
            )
            if _price_facts(position) == priced[0]:
                # The same price sent again is no new price: who priced it, and when, stay.
                position.priced_at, position.priced_by, position.vat_rate = priced[1], priced[2], priced[3]
        if data.check_needed is not None:
            # KAN-815: «Prüfung nötig» moves no amount, so the job's answer stays.
            position.check_needed = data.check_needed
    position.updated_by = actor_id
    settled = None
    if _snapshot(position) != before:
        # KAN-1005 PR-6 (D4): a line that now costs more than agreed is asked as a whole on the
        # «Ergänzung» and goes back to what it was; anything else is applied — the job stays accepted.
        settled = additions.settle_change(
            db, order=order, job=job, position=position, before=before_line, actor_id=actor_id,
        )
    after = _snapshot(position)
    # A change asked on the «Ergänzung» leaves the line as it was, yet changes the order: the
    # version moves and the history says so (ADR-224).
    if after != before or (settled is not None and (settled.replacement is not None or settled.withdrew)):
        record_order_change(
            db, order, action="service_order_position_changed", actor_id=actor_id, before=before, after=after
        )
    db.commit()
    return position


def _change_article_line(
    db: Session, order: ServiceOrder, position: ServiceOrderPosition, data: PositionInput, *, actor_id: uuid.UUID
) -> None:
    """An article line's quantity and price (KAN-964 PR-4). The article itself is not changed —
    another article is another line. `unitPrice: null` takes the price Parts proposes now; a
    typed one leads. The quantity follows the article's unit as it is now."""

    if not (data.quantity_set or data.price_set):
        return
    assert position.article_id is not None
    article = _article(db, order, position.article_id, for_a_new_line=False)
    if data.quantity_set and data.quantity is not None and data.quantity != position.quantity:
        _apply_quantity(position, data.quantity, article)
    if data.price_set:
        priced = (_price_facts(position), position.priced_at, position.priced_by, position.vat_rate)
        _apply_price(
            db, order, position, PositionInput(unit_price=data.unit_price, price_entered=data.price_entered),
            actor_id=actor_id, article=article,
        )
        if _price_facts(position) == priced[0]:
            position.priced_at, position.priced_by, position.vat_rate = priced[1], priced[2], priced[3]


CHECK_STILL_FAILED = "service_order_check_failed_open"


def refuse_fail_held(
    db: Session, *, order: ServiceOrder, position: ServiceOrderPosition | None = None,
    job: ServiceOrderJob | None = None,
) -> None:
    """A failed check stays open until a pass or the customer's no or stop (Anto, 2026-12-01,
    KAN-891 Q3 option A): «Prüfung nötig» on a position holding it is not unticked, and neither the
    position nor its job is deleted — each would end «Kontrolle nicht bestanden» without anybody
    passing the work (`workshop_status.fail_positions`)."""

    held = workshop_status.fail_positions(db, order)
    if (position is not None and any(p.id == position.id for p in held)) or (
        job is not None and any(p.job_id == job.id for p in held)
    ):
        raise ConflictError(
            "A failed quality check is still open on this work; it stays until a check passes or the work is declined.",
            details={"reason": CHECK_STILL_FAILED},
        )


def delete_position(
    db: Session, *, order: ServiceOrder, position: ServiceOrderPosition, actor_id: uuid.UUID, confirmed: bool = False
) -> uuid.UUID | None:
    """Table 3.3: gone, unless time was clocked on it (decision 64), or it holds a failed check
    open (KAN-891).

    KAN-876 (Anto's answer A, 2026-12-01): deleting the job's last open labour position, when a
    labour position of the job is left and every one left is done, ends the job's work in the
    planner like a «done» (decision 85): a `service_order_work_end` row is decided in this
    transaction, and its id is returned for the route to carry out after the commit
    (`work_ends.carry_out`). Otherwise None."""

    refuse_frozen(order)
    refuse_done(position)
    job = _job_of(db, position)
    answers.refuse_stopped(job)
    answers.refuse_unconfirmed_change_while_clocked(db, order=order, job=job, confirmed=confirmed)
    if work_guard.time_clocked_on_position(db, tenant_id=order.tenant_id, position_id=position.id):
        raise ConflictError(
            "Time has been clocked on this position, so it cannot be deleted.",
            details={"reason": "service_order_position_time_clocked"},
        )
    refuse_fail_held(db, order=order, position=position)
    before = _snapshot(position)
    open_labour, position_id = position.kind in work_ends.LABOUR_KINDS, position.id
    db.delete(position)
    # KAN-1005 PR-6: a removed line is paying less (check 142) — the job stays accepted; an open
    # copy asking a change of it is withdrawn.
    additions.withdraw_for_lines(db, order=order, position_ids=[position_id], actor_id=actor_id, why="line removed")
    # An «Ergänzung» left with nothing to ask is removed (never deleted: its number stays taken).
    if job.addition_number is not None and job.answer_state in (JobAnswerState.DRAFT, JobAnswerState.WAITING):
        db.flush()
        if db.scalar(select(func.count()).where(ServiceOrderPosition.job_id == job.id)) == 0:
            job.removed_at, job.removed_by, job.updated_by = utcnow(), actor_id, actor_id
    record_order_change(db, order, action="service_order_position_deleted", actor_id=actor_id, before=before)
    work_end = (
        work_ends.decide_on_delete(db, order=order, job=job, position_id=position_id, at=utcnow(), actor_id=actor_id)
        if open_labour
        else None
    )
    db.commit()
    return work_end.id if work_end is not None else None
