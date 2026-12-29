"""The workshop order as the screens read it (KAN-810): the order with its
jobs, positions and two-part total, a row of the list, the rate proposal,
and the history — the platform audit trail of the order (exit criterion 6).
Reads only."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from decimal import Decimal
from fractions import Fraction
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.order_planning import (
    NoShowMenuRefusal,
    OrderBookingKind,
    OrderBookingStatus,
    ServiceOrderBooking,
    ServiceOrderNoShow,
)
from app.aftersales.models.service_order import (
    ArticlePriceSource,
    JobAnswerState,
    PositionKind,
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderJobAnswerLine,
    ServiceOrderPosition,
    ServiceOrderState,
)
from app.aftersales.models.service_stay import ServiceOrderStay, ServiceStay, WorkshopStatus
from app.aftersales.models.stay_payment import ServiceStayPayment
from app.aftersales.schemas.service_order import (
    AmountRead,
    AppointmentSlotRead,
    CancellationRead,
    HistoryEntryRead,
    HistoryRead,
    JobAnswerLineRead,
    JobAnswerRead,
    JobPlanningRead,
    JobRead,
    LabourRateProposalRead,
    LabourTimeRead,
    NoShowRead,
    OrderArticleProposalRead,
    OrderArticleRead,
    OrderBookingRead,
    OrderBookingResourceRead,
    OrderPlanningRead,
    OrderTotalsRead,
    PartyRead,
    PayerTotalRead,
    PositionArticleRead,
    PositionCostRead,
    PositionRead,
    QualityCheckRead,
    QualityCheckRefusal,
    RemovedJobRead,
    ServiceOrderRead,
    ServiceOrderSummary,
    StayOrderRead,
    StayPaymentRead,
    StayRead,
    UnitPriceRead,
    VatLineRead,
)
from app.aftersales.schemas.work_needs import (
    HoursToPlanRead,
    HoursToPlanSource,
    JobNeedsRead,
    JobNeedsState,
    NamedEntryRead,
)
from app.aftersales.services import (
    additions,
    appointment,
    billing,
    departure,
    job_needs,
    no_shows,
    order_bookings,
    order_money,
    quality_checks,
    work_guard,
    workshop_status,
)
from app.aftersales.services import answers as answer_service
from app.aftersales.services.car_before_vin import configuration_plates
from app.aftersales.services.car_mileage import mileage_now
from app.aftersales.services.positions import RateProposal, TimeUnitInForce
from app.aftersales.services.service_order import ENTITY_TYPE, answerable_order_ids, waiting_for_answer_ids
from app.aftersales.services.work_needs import NamedEntry, NeedSet
from app.contact.public import contact_phone_to_call
from app.core.audit import list_audit_events
from app.core.base import utcnow
from app.core.money import MoneyLine, PayerTotal, Price, to_rappen
from app.parts.public import ArticleForLine
from app.platform.public import get_dealership_cash_rounding, get_group_display_labels
from app.vehicle.public import current_plates, stammnummern


def _unit_price(price: Price | None) -> UnitPriceRead | None:
    figures = order_money.unit_price_figures(price)
    if price is None or figures is None:
        return None
    return UnitPriceRead(amount=price.amount, entered=price.entered, vat_rate=price.vat_rate, net=figures[0],
                         gross=figures[1])


_TIME_SHOWN = Decimal("0.01")
# The workshop statuses of a car that is not in the house; a cancelled order whose car never came has none (KAN-950).
_CAR_NOT_HERE = (None, WorkshopStatus.NOT_PLANNED, WorkshopStatus.PLANNED, WorkshopStatus.HANDED_OVER)


def _answer_line(line: ServiceOrderJobAnswerLine) -> JobAnswerLineRead:
    """ADR-278 (1): a kept line, read back as it was kept — never worked out again."""

    unit_price = None
    if line.unit_price is not None and line.price_entered is not None and line.vat_rate is not None:
        assert line.unit_price_net is not None and line.unit_price_gross is not None
        unit_price = UnitPriceRead(
            amount=line.unit_price, entered=line.price_entered, vat_rate=line.vat_rate,
            net=line.unit_price_net, gross=line.unit_price_gross,
        )
    quantity = line.quantity
    if quantity is not None and line.kind is not PositionKind.ARTICLE:
        # KAN-964 PR-4 widened the column to an article's three decimals; a labour time was typed
        # with two (ruling 183) and reads as it was typed.
        quantity = quantity.quantize(_TIME_SHOWN)
    return JobAnswerLineRead(
        id=line.id, position_id=line.position_id, kind=line.kind, text=line.text, quantity=quantity,
        time_unit=line.time_unit, work_units_per_hour=line.work_units_per_hour, unit_price=unit_price,
        line_net=line.line_net, line_gross=line.line_gross, replaces_position_id=line.replaces_position_id,
        article_id=line.article_id, article_number=line.article_number, unit=line.unit_label,
    )


def _article(position: ServiceOrderPosition) -> PositionArticleRead | None:
    if position.kind is not PositionKind.ARTICLE:
        return None
    assert position.article_id is not None and position.article_number is not None
    assert position.article_label is not None and position.unit_label is not None
    return PositionArticleRead(
        article_id=position.article_id, number=position.article_number, name=position.article_label,
        unit=position.unit_label, in_house=position.in_house,
    )


def _cost(position: ServiceOrderPosition, *, sees_cost: bool) -> PositionCostRead | None:
    """Decisions 103, 104: the line's cost, net; «cost missing» counts 0 (section 3.3). Null for
    a reader without «see purchase prices and cost» (check 153) and on labour and text."""

    if not sees_cost or position.kind is not PositionKind.ARTICLE or position.quantity is None:
        return None
    unit_cost = position.unit_cost if position.unit_cost is not None else Decimal("0.0000")
    return PositionCostRead(
        unit_cost=unit_cost, line_cost=to_rappen(Fraction(position.quantity) * Fraction(unit_cost)),
        missing=position.unit_cost is None,
    )


def article_read(article: ArticleForLine, *, sees_cost: bool) -> OrderArticleRead:
    """KAN-964 PR-4: an article for the line dialog. Without «see purchase prices and cost» the
    purchase price and a proposal worked out from it are left out (ruling 198)."""

    from_purchase = article.price_source == ArticlePriceSource.PURCHASE_MARKUP.value
    proposal = None
    if (
        article.proposed_price is not None and article.price_entered is not None and article.price_source is not None
        and (sees_cost or not from_purchase)
    ):
        proposal = OrderArticleProposalRead(
            amount=article.proposed_price, entered=article.price_entered,
            source=ArticlePriceSource(article.price_source),
        )
    return OrderArticleRead(
        article_id=article.article_id, number=article.number, name=article.name, unit=article.unit_name,
        unit_takes_decimals=article.unit_takes_decimals, article_group_name=article.article_group_name,
        may_add_without_asking=article.may_add_without_asking, in_house=article.in_house,
        kept_on_shelf=article.kept_on_shelf, is_unchecked=article.is_unchecked, proposal=proposal,
        purchase_price=article.purchase_price if sees_cost else None,
    )


def _position(
    position: ServiceOrderPosition,
    payer: str,
    users: dict | None = None,
    held: frozenset[uuid.UUID] = frozenset(),
    billed_minutes: Decimal | None = None,
    replaced: ServiceOrderPosition | None = None,
    replaced_agreed: MoneyLine | None = None,
    sees_cost: bool = False,
) -> PositionRead:
    hours = order_money.position_hours(position)
    time = None
    if position.time_quantity is not None and position.time_unit is not None:
        shown = order_money.shown_hours(hours)
        assert shown is not None
        time = LabourTimeRead(
            quantity=position.time_quantity, unit=position.time_unit,
            work_units_per_hour=position.work_units_per_hour, hours=shown,
        )
    line = order_money.line_figures(order_money.position_line(position, payer=payer, billed_minutes=billed_minutes))
    # KAN-1005 PR-6 (D4 follow-up A): «+CHF x mehr als angenommen» — against what was agreed.
    agreed = order_money.line_figures(replaced_agreed) if replaced is not None else None
    agreed_gross = agreed.gross if agreed is not None else None
    return PositionRead(
        id=position.id,
        job_id=position.job_id,
        sort_index=position.sort_index,
        kind=position.kind,
        state=position.state,
        text=position.text,
        labour_category_id=position.labour_category_id,
        labour_category_label=position.labour_category_label,
        time=time,
        check_needed=position.check_needed,
        holds_failed_check=position.id in held,
        unit_price=_unit_price(order_money.position_price(position)),
        line_net=line.net if line else None,
        line_gross=line.gross if line else None,
        time_to_bill_minutes=billed_minutes,
        replaces_position_id=position.replaces_position_id,
        replaces_text=replaced.text if replaced is not None else None,
        replaces_line_gross=agreed_gross,
        replaces_more_gross=line.gross - agreed_gross if line and agreed_gross is not None else None,
        rate_source=position.rate_source,
        labour_rate_id=position.labour_rate_id,
        rate_valid_from=position.rate_valid_from,
        priced_at=position.priced_at,
        priced_by=position.priced_by,
        priced_by_label=(users or {}).get(position.priced_by) if position.priced_by else None,
        done_at=position.done_at,
        done_by=position.done_by,
        done_by_label=(users or {}).get(position.done_by) if position.done_by else None,
        done_recorded_by_label=position.done_recorded_by_label,
        done_reason=position.done_reason,
        article=_article(position),
        quantity=position.quantity,
        price_source=position.price_source,
        cost=_cost(position, sees_cost=sees_cost),
    )


def _amount(net, gross) -> AmountRead | None:
    return AmountRead(net=net, gross=gross) if net is not None and gross is not None else None


def _payer_total(total: PayerTotal) -> PayerTotalRead:
    return PayerTotalRead(
        payer=total.payer,  # type: ignore[arg-type]  # the billing category's value
        net=total.net,
        vat_lines=[VatLineRead(rate=v.rate, net=v.net, vat=v.vat) for v in total.vat_lines],
        vat=total.vat,
        total=total.total,
        rounding=total.rounding,
        rounded_total=total.rounded_total,
    )


def _user_labels(db: Session, *, order: ServiceOrder, group_id: uuid.UUID, user_ids: set[uuid.UUID]) -> dict:
    if not user_ids:
        return {}
    _, users = get_group_display_labels(
        db, group_id=group_id, dealership_id=order.tenant_id, dealership_ids=set(), user_ids=user_ids
    )
    return users


def summary(
    order: ServiceOrder, *, waiting: bool, answerable: bool, no_show_refusal: NoShowMenuRefusal | None = None
) -> ServiceOrderSummary:
    return ServiceOrderSummary(
        id=order.id,
        version=order.version,
        order_number=order.order_number,
        state=order.state,
        order_date=order.order_date,
        location_id=order.location_id,
        location_label=order.location_label,
        contact=PartyRead(contact_id=order.contact_id, label=order.contact_label),
        vehicle_id=order.vehicle_id,
        vehicle_configuration_id=order.vehicle_configuration_id,
        vin_missing=order.vehicle_id is None,
        vehicle_label=order.vehicle_label,
        vehicle_vin=order.vehicle_vin,
        advisor_user_id=order.advisor_user_id,
        advisor_label=order.advisor_label,
        waiting_for_answer=waiting,
        has_answerable_job=answerable,
        created_at=order.created_at,
        # KAN-813: the projection's, through the order's read-only expression.
        workshop_status=order.workshop_status,  # type: ignore[attr-defined]
        drop_off_at=order.drop_off_at,
        pick_up_at=order.pick_up_at,
        no_show_refusal=no_show_refusal,
        # KAN-815: the order's read-only expression over its latest check.
        quality_check_failed=bool(order.quality_check_failed),  # type: ignore[attr-defined]
        # KAN-817 (check 41): a cancelled order whose car the projection still sees in the house.
        car_still_here=order.state is ServiceOrderState.CANCELLED
        and order.workshop_status not in _CAR_NOT_HERE,  # type: ignore[attr-defined]
        invoice_recipient=PartyRead(contact_id=order.invoice_recipient_contact_id, label=order.invoice_recipient_label),
        driver=(
            PartyRead(contact_id=order.driver_contact_id, label=order.driver_label or "")
            if order.driver_contact_id
            else None
        ),
        cost_ceiling=order.cost_ceiling,
        ready_for_billing_at=order.ready_for_billing_at,
        cancelled_at=order.cancelled_at,
        cancel_reason=order.cancel_reason,
        updated_at=order.updated_at,
    )


def summaries(db: Session, orders: list[ServiceOrder]) -> list[ServiceOrderSummary]:
    ids = [order.id for order in orders]
    waiting = waiting_for_answer_ids(db, ids)
    answerable = answerable_order_ids(db, ids)
    refusals = appointment.no_show_refusals(db, orders)
    return [
        summary(order, waiting=order.id in waiting, answerable=order.id in answerable, no_show_refusal=refusals[order.id])
        for order in orders
    ]


def _stay_read(db: Session, *, order: ServiceOrder, group_id: uuid.UUID, stays: list[ServiceStay]) -> StayRead | None:
    running = [stay for stay in stays if stay.departed_at is None]
    stay: ServiceStay | None = running[-1] if running else (stays[-1] if stays else None)
    if stay is None:
        return None
    labels = _user_labels(
        db, order=order, group_id=group_id, user_ids={u for u in (stay.arrived_by, stay.departed_by) if u}
    )
    businesses = departure.business_parties(db, group_id=group_id, order=order) if stay.departed_at is None else (False, False)
    held = db.execute(
        select(ServiceOrder.id, ServiceOrder.order_number, ServiceOrder.state)
        .join(ServiceOrderStay, ServiceOrderStay.service_order_id == ServiceOrder.id)
        .where(ServiceOrderStay.stay_id == stay.id)
        .order_by(ServiceOrder.order_number)
    ).all()
    # KAN-1005: a payment is recorded only at a handover, so a running stay has none (no read).
    # KAN-1073: with a Kreditsperre, what the payment must cover — every live order that leaves.
    held_orders = _held_orders(db, stay.id) if stay.departed_at is None else []
    needs_payment = stay.departed_at is None and departure.credit_blocked(db, group_id=group_id, held=held_orders)
    payments = _payments(db, stay.id) if stay.departed_at is not None else []
    return StayRead(
        id=stay.id,
        arrived_at=stay.arrived_at,
        arrived_by=stay.arrived_by,
        arrived_by_label=labels.get(stay.arrived_by) if stay.arrived_by else None,
        arrival_channel=stay.arrival_channel,
        arrival_mileage=stay.arrival_mileage,
        previous_mileage=stay.previous_mileage,
        mileage_below_previous=stay.previous_mileage is not None and stay.arrival_mileage < stay.previous_mileage,
        key_tag=stay.key_tag,
        parking_place=stay.parking_place,
        remark=stay.arrival_remark,
        departed_at=stay.departed_at,
        orders=[StayOrderRead(id=row.id, order_number=row.order_number, state=row.state) for row in held],
        departure_kind=stay.departure_kind,
        departed_by=stay.departed_by,
        departed_by_label=labels.get(stay.departed_by) if stay.departed_by else None,
        taken_by_kind=stay.taken_by_kind,
        taken_by_name=stay.taken_by_name,
        key_handed_over=stay.key_handed_over,
        departure_mileage=stay.departure_mileage,
        departure_previous_mileage=stay.departure_previous_mileage,
        handover_previous_mileage=departure.last_known_mileage(db, stay) if stay.departed_at is None else None,
        departure_mileage_below_previous=(
            stay.departure_mileage is not None
            and stay.departure_previous_mileage is not None
            and stay.departure_mileage < stay.departure_previous_mileage
        ),
        payment_received=stay.payment_received,
        payments=payments,
        payment_amount_unknown=bool(stay.payment_received) and not payments,
        handover_needs_payment=needs_payment,
        handover_total=departure.leaving_total(db, held_orders) if needs_payment else None,
        contact_is_business=businesses[0],
        driver_is_business=businesses[1],
    )


def _payments(db: Session, stay_id: uuid.UUID) -> list[StayPaymentRead]:
    entries = list(
        db.scalars(
            select(ServiceStayPayment)
            .where(ServiceStayPayment.stay_id == stay_id)
            .order_by(ServiceStayPayment.taken_at, ServiceStayPayment.id)
        )
    )
    corrected_by = {entry.corrects_payment_id: entry.id for entry in entries if entry.corrects_payment_id}
    return [
        StayPaymentRead(
            id=entry.id, amount=entry.amount, method=entry.method, taken_by=entry.taken_by,
            taken_by_label=entry.taken_by_label, taken_at=entry.taken_at, corrects_payment_id=entry.corrects_payment_id,
            correction_reason=entry.correction_reason, corrected_by_id=corrected_by.get(entry.id),
        )
        for entry in entries
    ]


def _held_orders(db: Session, stay_id: uuid.UUID) -> list[ServiceOrder]:
    return list(
        db.scalars(
            select(ServiceOrder)
            .join(ServiceOrderStay, ServiceOrderStay.service_order_id == ServiceOrder.id)
            .where(ServiceOrderStay.stay_id == stay_id)
            .order_by(ServiceOrder.id)
        )
    )


def _check_refusal(
    db: Session,
    order: ServiceOrder,
    *,
    inputs: workshop_status.StatusInputs | None,
    rows: workshop_status.OrderRows,
) -> QualityCheckRefusal | None:
    code = quality_checks.refusal(db, order, inputs=inputs, rows=rows)
    return QualityCheckRefusal(code) if code is not None else None


def order_read(
    db: Session,
    *,
    order: ServiceOrder,
    group_id: uuid.UUID,
    refreshed: workshop_status.Refreshed | None = None,
    reader_id: uuid.UUID | None = None,
    sees_cost: bool = False,
) -> ServiceOrderRead:
    """The whole order (D3). `refreshed`: what the write that ends here read and worked out in its
    last `workshop_status.refresh_with`, current because the write added or deleted none of those
    rows after it (KAN-1039); else read here. `reader_id`: the user reading it, for
    `qualityCheckSelf` (ruling 227) — asked only while a check is offered. `sees_cost`: the reader
    holds «see purchase prices and cost» (KAN-964 PR-4, check 153): an article line's cost is shown."""

    # KAN-996: every table of the order is read once here and handed to the parts that need it —
    # the stays, the quality checks, the no-show refusal, the clocked jobs — so the read's
    # statement count stays the same however many jobs and positions the order holds. One
    # exception, constant per order: while a check is offered, whether the reader clocked on the
    # order is asked once more of the clocks (`qualityCheckSelf`, ruling 227, KAN-1103).
    now = utcnow()
    rows = refreshed.rows if refreshed is not None else workshop_status.read_rows(db, order)
    # KAN-1005 (D1 = A): the removed jobs come with the same read, kept apart from the live ones —
    # every part below reads the live jobs only (ADR-278 (2)).
    every_job = rows.every_job
    jobs = rows.jobs
    removed = sorted((job for job in every_job if job.removed_at is not None), key=lambda job: (job.removed_at, job.id))
    positions = rows.positions
    payer_of = {job.id: job.billing_category.value for job in jobs}
    billed = billing.chosen_minutes(db, order.id)
    totals = order_money.order_totals(
        jobs, positions, cash_rounding=get_dealership_cash_rounding(db, order.tenant_id), billed_minutes=billed
    )
    cancellation = None
    if order.cancelled_at is not None:
        labels = _user_labels(db, order=order, group_id=group_id,
                              user_ids={order.cancelled_by} if order.cancelled_by else set())
        cancellation = CancellationRead(
            cancelled_at=order.cancelled_at,
            cancelled_by=order.cancelled_by,
            cancelled_by_label=labels.get(order.cancelled_by) if order.cancelled_by else None,
            reason=order.cancel_reason or "",
        )
    answers = rows.answers
    answer_lines = answer_service.lines_of(db, order_id=order.id)
    users = _user_labels(
        db, order=order, group_id=group_id,
        user_ids={p.priced_by for p in positions if p.priced_by} | {p.done_by for p in positions if p.done_by}
        | {a.recorded_by for a in answers if a.recorded_by}
        | {job.removed_by for job in removed if job.removed_by},
    )
    position_by_id = {p.id: p for p in positions}
    without_answer = answer_service.work_without_answer(db, order=order, jobs=jobs)
    checks = rows.checks
    held = frozenset(p.id for p in workshop_status.fail_positions_of(every_job, positions, checks))
    clocked_jobs = (
        refreshed.clocked_jobs
        if refreshed is not None and refreshed.clocked_jobs is not None
        else work_guard.jobs_with_time_clocked(db, tenant_id=order.tenant_id, job_ids=[job.id for job in jobs])
    )

    job_by_id = {job.id: job for job in every_job}
    # KAN-1389: the live jobs' needs in one read, none while no job was given needs (KAN-996).
    needs = job_needs.needs_of_jobs(db, jobs)

    def agreed_of(replaced: ServiceOrderPosition) -> MoneyLine | None:
        return additions.agreed_line(
            replaced, job=job_by_id[replaced.job_id], answers=answers, lines_by_answer=answer_lines,
            payer=job_by_id[replaced.job_id].billing_category.value,
        )

    def answers_read(job: ServiceOrderJob) -> list[JobAnswerRead]:
        return [
            JobAnswerRead(
                id=a.id, result=a.result, channel=a.channel, note=a.note,
                amount=_amount(a.amount_net, a.amount_gross), hours_billed=a.hours_billed,
                recorded_at=a.recorded_at, recorded_by=a.recorded_by,
                recorded_by_label=users.get(a.recorded_by) if a.recorded_by else None,
                lines=[_answer_line(line) for line in answer_lines.get(a.id, [])],
            )
            for a in answers
            if a.job_id == job.id
        ]

    def removed_read(job: ServiceOrderJob) -> RemovedJobRead:
        assert job.removed_at is not None
        return RemovedJobRead(
            id=job.id, name=job.name, billing_category=job.billing_category, removed_at=job.removed_at,
            removed_by=job.removed_by, removed_by_label=users.get(job.removed_by) if job.removed_by else None,
            answers=answers_read(job), addition_number=job.addition_number,
        )

    def job_read(job: ServiceOrderJob) -> JobRead:
        amount = order_money.job_amount(job, positions)
        before = answer_service.accepted_before(job, answers)
        return JobRead(
            id=job.id,
            sort_index=job.sort_index,
            name=job.name,
            billing_category=job.billing_category,
            answer_state=job.answer_state,
            answered_at=job.answered_at,
            answered_by=job.answered_by,
            positions=[
                _position(p, payer_of[job.id], users, held, billed.get(p.id), replaced,
                          agreed_of(replaced) if replaced is not None else None, sees_cost=sees_cost)
                for p in positions
                if p.job_id == job.id
                for replaced in [position_by_id.get(p.replaces_position_id) if p.replaces_position_id else None]
            ],
            amount=_amount(amount.net, amount.gross) if amount else None,
            accepted_before=_amount(before.amount_net, before.amount_gross) if before else None,
            answers=answers_read(job),
            stopped=job.stopped_at is not None,
            hours_billed=job.hours_billed,
            time_clocked=job.id in clocked_jobs,
            work_without_answer=job.id in without_answer,
            addition_of_job_id=job.addition_of_job_id,
            addition_number=job.addition_number,
            addition_more=_amount(*more) if (more := additions.addition_more(job, positions, agreed_of)) else None,
            needs=_job_needs_read(job, needs[job.id]),
        )

    db.refresh(order, ["workshop_status", "quality_check_failed"])
    no_show_refusal = appointment.no_show_refusals(db, [order], now=now)[order.id]
    stays = rows.stays
    base = summary(
        order,
        waiting=any(job.answer_state.value == "waiting" for job in jobs),
        answerable=any(job.stopped_at is None for job in jobs),
        no_show_refusal=no_show_refusal,
    )
    check_refusal = _check_refusal(db, order, inputs=refreshed.inputs if refreshed is not None else None, rows=rows)
    return ServiceOrderRead(
        **base.model_dump(),
        jobs=[job_read(job) for job in jobs],
        removed_jobs=[removed_read(job) for job in removed],
        totals=OrderTotalsRead(
            accepted=[_payer_total(t) for t in totals.accepted], open=[_payer_total(t) for t in totals.open]
        ),
        cancellation=cancellation,
        work_without_answer=bool(without_answer),
        stay=_stay_read(db, order=order, group_id=group_id, stays=stays),
        # KAN-1653: the newer of Vehicle's latest reading and the one this order's own stay took.
        vehicle_mileage=mileage_now(db, vehicle_id=order.vehicle_id, stays=stays),
        vehicle_plate=_plate(db, order=order, group_id=group_id),
        vehicle_stammnummer=(
            stammnummern(db, vehicle_ids=[order.vehicle_id]).get(order.vehicle_id)
            if order.vehicle_id is not None else None
        ),
        contact_phone=contact_phone_to_call(db, order.contact_id),
        planning=planning_read(
            db, order=order, group_id=group_id, jobs=jobs, positions=positions,
            stays=stays, no_show_refusal=no_show_refusal, now=now, needs=needs,
        ),
        quality_checks=[
            QualityCheckRead(id=c.id, passed=c.passed, note=c.note, checked_by=c.checked_by,
                             checked_by_label=c.checked_by_label, checked_at=c.checked_at,
                             self_check=c.self_check, self_check_reason=c.self_check_reason)
            for c in checks
        ],
        quality_check_refusal=check_refusal,
        quality_check_self=check_refusal is None and quality_checks.reader_clocked(db, order, reader_id),
    )


def _plate(db: Session, *, order: ServiceOrder, group_id: uuid.UUID) -> str | None:
    """KAN-1334: the plate at the top of the order — a known car's current plate in the caller's
    group's register (ADR-361); a car before its VIN is known by its configuration's plate
    (`aftersales-car-before-vin.md`), as the technician's phone reads it."""

    if order.vehicle_id is not None:
        return current_plates(db, group_id=group_id, vehicle_ids=[order.vehicle_id]).get(order.vehicle_id)
    if order.vehicle_configuration_id is None:
        return None
    return configuration_plates(
        db, tenant_id=order.tenant_id, configuration_ids=[order.vehicle_configuration_id]
    ).get(order.vehicle_configuration_id)


# --- the order in the planner (KAN-812) ---------------------------------------------------------


def _resources(row: ServiceOrderBooking) -> list[OrderBookingResourceRead]:
    return [
        OrderBookingResourceRead(resource_id=r["resourceId"], kind=r["kind"], label=r.get("label") or "")
        for r in row.resources
    ]


def _booking_read(row: ServiceOrderBooking, now: dt.datetime) -> OrderBookingRead:
    return OrderBookingRead(
        booking_id=row.booking_id,
        job_id=row.job_id,
        kind=row.kind,
        status=row.status,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        resources=_resources(row),
        person_count=row.person_count,
        replan_cause=row.replan_cause,
        replan_since=row.replan_since,
        started=row.starts_at <= now,
    )


def _slot(at: dt.datetime | None, booking_id: uuid.UUID | None, rows: dict) -> AppointmentSlotRead:
    row = rows.get(booking_id) if booking_id else None
    if row is None or row.status is not OrderBookingStatus.BOOKED:
        return AppointmentSlotRead(at=at, booking_id=booking_id, reserved=False, resources=[])
    return AppointmentSlotRead(at=at, booking_id=booking_id, reserved=True, resources=_resources(row))


_HOUR = Fraction(3600)


def _person_hours(rows: list[ServiceOrderBooking]) -> Decimal:
    seconds = sum(
        (Fraction(int((row.ends_at - row.starts_at).total_seconds())) * row.person_count for row in rows), Fraction(0)
    )
    return order_money.shown_hours(seconds / _HOUR) or Decimal(0)


def _no_show_read(row: ServiceOrderNoShow, users: dict) -> NoShowRead:
    return NoShowRead(
        id=row.id,
        missed_drop_off_at=row.missed_drop_off_at,
        marked_at=row.marked_at,
        marked_by=row.marked_by,
        marked_by_label=users.get(row.marked_by) if row.marked_by else None,
        ended_at=row.ended_at,
        ended_reason=row.ended_reason,
    )


def _entry(entry: NamedEntry | None) -> NamedEntryRead | None:
    return NamedEntryRead(id=entry.id, name=entry.label) if entry is not None else None


def _job_needs_read(job: ServiceOrderJob, needs: NeedSet) -> JobNeedsRead:
    """KAN-1389 (section 3.1): the job's needs as stored, and what the planner says of them."""

    return JobNeedsRead(
        technician_type=_entry(needs.technician_type),
        qualifications=[NamedEntryRead(id=entry.id, name=entry.label) for entry in needs.qualifications],
        workplace_type=_entry(needs.workplace_type),
        no_workplace_needed=needs.no_workplace_needed,
        state=JobNeedsState(job_needs.needs_state(job, needs)),
        source=job.needs_source,
        work_kind=(
            NamedEntryRead(id=job.work_kind_id, name=job.work_kind_label or "") if job.work_kind_id is not None else None
        ),
    )


def _hours_to_plan_read(
    job: ServiceOrderJob, positions: list[ServiceOrderPosition], grid_minutes: Callable[[], int | None]
) -> HoursToPlanRead:
    hours, source = job_needs.hours_to_plan(job, positions, grid_minutes=grid_minutes)
    return HoursToPlanRead(hours=hours, source=HoursToPlanSource(source) if source is not None else None)


def planning_read(
    db: Session,
    *,
    order: ServiceOrder,
    group_id: uuid.UUID,
    jobs: list[ServiceOrderJob],
    positions: list[ServiceOrderPosition],
    stays: list[ServiceStay],
    no_show_refusal: NoShowMenuRefusal | None,
    now: dt.datetime,
    needs: dict[uuid.UUID, NeedSet],
) -> OrderPlanningRead:
    """PL3 (criterion 1) and the marks of section 3.9 (criterion 5), from
    Aftersales' projection of the order's bookings, its times and its stay. KAN-1389: per job
    whether its needs are known and its hours to plan (section 3.1)."""

    grid_minutes = job_needs.order_grid_minutes(db, order)

    rows = order_bookings.bookings_of(db, order.id)
    by_id = {row.booking_id: row for row in rows}
    car_here = any(stay.departed_at is None for stay in stays)
    car_left = bool(stays) and not car_here
    history = no_shows.history(db, order.id)
    open_no_show = next((row for row in history if row.ended_at is None), None)
    users = _user_labels(db, order=order, group_id=group_id, user_ids={r.marked_by for r in history if r.marked_by})
    worked_out = appointment.marks(
        order=order, bookings=rows, car_here=car_here, car_left=car_left, no_show_open=open_no_show is not None, now=now
    )

    def job_planning(job: ServiceOrderJob) -> JobPlanningRead:
        work = [row for row in rows if row.kind is OrderBookingKind.WORK and row.job_id == job.id]
        booked = order_bookings.booked(work)
        hours = [order_money.position_hours(p) for p in positions if p.job_id == job.id]
        sold = [h for h in hours if h is not None]
        people = {r["resourceId"] for row in booked for r in row.resources if r.get("kind") == "person"}
        return JobPlanningRead(
            job_id=job.id,
            hours_sold=order_money.shown_hours(sum(sold, Fraction(0))) if sold else None,
            hours_planned=_person_hours(booked),
            people=len(people),
            bookable=job.answer_state is not JobAnswerState.DECLINED and job.stopped_at is None,
            bookings=[_booking_read(row, now) for row in work],
            needs_state=JobNeedsState(job_needs.needs_state(job, needs[job.id])),
            hours_to_plan=_hours_to_plan_read(job, positions, grid_minutes),
        )

    return OrderPlanningRead(
        drop_off=_slot(order.drop_off_at, order.drop_off_booking_id, by_id),
        pick_up=_slot(order.pick_up_at, order.pick_up_booking_id, by_id),
        planned=order_bookings.was_planned(rows, car_came=bool(stays)),
        planned_finish_at=worked_out.planned_finish_at,
        late=worked_out.late,
        pick_up_at_risk=worked_out.pick_up_at_risk,
        pick_up_overdue=worked_out.pick_up_overdue,
        replan_count=sum(1 for row in order_bookings.booked(rows) if row.replan_cause),
        no_show=_no_show_read(open_no_show, users) if open_no_show else None,
        no_show_history=[_no_show_read(row, users) for row in history],
        no_show_possible=no_show_refusal is None,
        no_show_refusal=no_show_refusal,
        jobs=[job_planning(job) for job in jobs],
        detached_bookings=[
            _booking_read(row, now)
            for row in rows
            if row.kind is OrderBookingKind.WORK and row.job_id not in {job.id for job in jobs}
        ],
    )


def proposal_read(proposal: RateProposal, unit: TimeUnitInForce) -> LabourRateProposalRead:
    price = (
        Price(amount=proposal.amount, entered=proposal.entered, vat_rate=proposal.vat_rate)
        if proposal.found and proposal.amount is not None and proposal.entered is not None
        and proposal.vat_rate is not None
        else None
    )
    return LabourRateProposalRead(
        labour_category_id=proposal.category_id,
        found=proposal.found,
        source=proposal.source,
        labour_rate_id=proposal.rate_id,
        valid_from=proposal.valid_from,
        unit_price=_unit_price(price),
        time_unit=unit.unit,
        work_units_per_hour=unit.work_units_per_hour,
    )


# The figures only «see purchase prices and cost» shows (ruling 198, check 153; ADR-351): an article
# line's history row keeps its cost, as the audit log keeps what happened — the read leaves it out.
_COST_KEYS = frozenset({"unitCost", "cost", "lineCost", "costMissing"})


def _without_cost(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _without_cost(v) for k, v in value.items() if k not in _COST_KEYS}
    if isinstance(value, list):
        return [_without_cost(v) for v in value]
    return value


def history(db: Session, *, order: ServiceOrder, group_id: uuid.UUID, sees_cost: bool) -> HistoryRead:
    events = list_audit_events(db, entity_type=ENTITY_TYPE, entity_id=order.id, tenant_id=order.tenant_id)
    labels = _user_labels(db, order=order, group_id=group_id,
                          user_ids={e.actor_id for e in events if e.actor_id is not None})
    return HistoryRead(
        items=[
            HistoryEntryRead(
                id=e.id,
                action=e.action,
                actor_id=e.actor_id,
                actor_label=labels.get(e.actor_id) if e.actor_id else None,
                before=e.before if sees_cost else _without_cost(e.before),
                after=e.after if sees_cost else _without_cost(e.after),
                reason=e.reason,
                created_at=e.created_at,
            )
            for e in events
        ]
    )
