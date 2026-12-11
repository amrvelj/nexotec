"""The addition to an accepted job (KAN-1005 PR-6; slice 2, section 3.7: «What an addition is»,
«Asked», «Paying less», «A higher price on an accepted line»; ruling 188, D3 = A; Anto's D4 = B
and its follow-up A, 2026-12-09; decision 166, ADR-259, ADR-332; checks 136, 142, 143, 150).

It replaces slice 1's reset (ruling 30, check 5: any change of amount put the whole accepted job
back to «wartet auf Antwort»). Now:

- **The addition is one function, in CHF** (`additions_of`, decision 166; D4 = B): a line is
  measured by its total — what it costs the customer now against what it cost at what he agreed
  to (`agreed_lines`: the line kept with his last yes, or a replacement of it he accepted since).
  Unit price and quantity on their own decide nothing. A new priced line counts in full. Worked out
  each time, never stored. This ticket reads no limit and no cost ceiling (AS2-09): every addition
  to a job accepted **with a price** is asked.
- **Paying less never resets** (check 142): a changed line whose total is not above the agreed
  one is applied as typed; a removed line is nothing. A job accepted before it had a price takes
  positions without a new answer (check 150).
- **An asked addition is its own job «Ergänzung n»** (D3 = A, check 136), which alone waits:
  - a new priced line goes onto it as a line of its own, billed with it on a yes;
  - a changed line whose total is above the agreed one (more hours, a higher price, or both —
    check 143) is asked **as a whole** (D4 follow-up A): the line goes back to what it was before
    the change, and a copy with the new figures goes onto the «Ergänzung», naming the line it
    replaces (`replaces_position_id`). A second change of the line updates that copy. A yes moves
    the copy's figures onto the line in place — its clocks and its time to bill stay with it — and
    the copy goes; a no leaves the line as it was. A line changed back to the agreed total, or
    removed, or its job declined, stopped or removed, withdraws an open copy.

An answer recorded before KAN-1005 PR-1 kept no lines: its job's lines count as agreed as they
stood just before the change (nothing else is known of them; ADR-332).
"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.aftersales.models.service_order import (
    AnswerResult,
    JobAnswerState,
    PositionKind,
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderJobAnswer,
    ServiceOrderJobAnswerLine,
    ServiceOrderPosition,
)
from app.aftersales.services import billing, order_money
from app.aftersales.services.service_order import ENTITY_TYPE as ORDER_ENTITY_TYPE
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.errors import ConflictError
from app.core.money import MoneyLine, payer_totals

# What a change of a position may touch, and what a replacement carries over (KAN-810's fields).
LINE_FIELDS = (
    "text", "labour_category_id", "labour_category_label", "labour_category_label_refreshed_at",
    "time_quantity", "time_unit", "work_units_per_hour", "unit_price", "price_entered", "vat_rate",
    "rate_source", "labour_rate_id", "rate_valid_from", "priced_at", "priced_by", "check_needed",
    # KAN-964 PR-4: an article line's article, quantity, unit, price source, cost and «in the house».
    "article_id", "article_number", "article_label", "article_label_refreshed_at", "quantity", "unit_label",
    "price_source", "unit_cost", "in_house",
)


# What moves the line's total: a change of only the text or «Prüfung nötig» asks nothing.
MONEY_FIELDS = ("labour_category_id", "time_quantity", "time_unit", "work_units_per_hour", "unit_price",
                "price_entered", "vat_rate", "quantity")


def line_state(position: ServiceOrderPosition) -> dict[str, Any]:
    """The position's line as it stands (to put back, or to copy)."""

    return {name: getattr(position, name) for name in LINE_FIELDS}


def put_state(position: ServiceOrderPosition, state: dict[str, Any]) -> None:
    for name, value in state.items():
        setattr(position, name, value)


# --- the one function (decision 166, D4 = B) ---------------------------------------------------


@dataclass(frozen=True)
class LineAddition:
    """What a line adds to an accepted job now, against what the customer agreed to."""

    position_id: uuid.UUID
    # The line was not there at the yes: it counts in full.
    new_line: bool
    # What it costs now above the agreed total, net, to the Rappen (the new line's whole total).
    more_net: Decimal


def line_net(position: ServiceOrderPosition, payer: str) -> Decimal | None:
    """The line's total net, to the Rappen, as the order shows it; None for a text or no price."""

    figures = order_money.line_figures(order_money.position_line(position, payer=payer))
    return figures.net if figures else None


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


def agreed_lines(db: Session, *, acceptance: ServiceOrderJobAnswer) -> dict[uuid.UUID, Decimal | None] | None:
    """What the customer agreed to per line, as its total net: the line kept with his last yes, or
    — newer — the copy of it he accepted on an «Ergänzung» since (its answer line names the line it
    replaced). None for a yes recorded before KAN-1005 PR-1, which kept no lines."""

    kept = list(db.scalars(select(ServiceOrderJobAnswerLine).where(ServiceOrderJobAnswerLine.answer_id == acceptance.id)))
    if not kept:
        return None
    agreed: dict[uuid.UUID, Decimal | None] = {line.position_id: line.line_net for line in kept}
    replaced = db.scalars(
        select(ServiceOrderJobAnswerLine)
        .join(ServiceOrderJobAnswer, ServiceOrderJobAnswer.id == ServiceOrderJobAnswerLine.answer_id)
        .where(
            ServiceOrderJobAnswerLine.replaces_position_id.in_(list(agreed)),
            ServiceOrderJobAnswer.result == AnswerResult.ACCEPTED,
            ServiceOrderJobAnswer.recorded_at >= acceptance.recorded_at,
        )
        .order_by(ServiceOrderJobAnswer.recorded_at, ServiceOrderJobAnswer.id)
    )
    for line in replaced:
        assert line.replaces_position_id is not None
        agreed[line.replaces_position_id] = line.line_net
    return agreed


def agreed_line(
    replaced: ServiceOrderPosition, *, job: ServiceOrderJob, answers: list[ServiceOrderJobAnswer],
    lines_by_answer: dict[uuid.UUID, list[ServiceOrderJobAnswerLine]], payer: str,
) -> MoneyLine | None:
    """`agreed_lines` for one line, from the answers the read holds already (no query), as the
    exact money line the customer agreed to — kept with the job's last yes, or a copy of it he
    accepted since. A yes that kept no lines (before KAN-1005 PR-1): the line as it stands, which a
    change asked leaves as it was. None for a text or an unpriced line."""

    accepted = sorted(
        (a for a in answers if a.result is AnswerResult.ACCEPTED), key=lambda a: (a.recorded_at, a.id)
    )
    of_job = [a for a in accepted if a.job_id == job.id]
    kept = {line.position_id: line for line in lines_by_answer.get(of_job[-1].id, [])} if of_job else {}
    if replaced.id in kept:
        agreed = kept[replaced.id]
        since = of_job[-1].recorded_at
        for answer in accepted:
            if answer.recorded_at < since:
                continue
            for line in lines_by_answer.get(answer.id, []):
                if line.replaces_position_id == replaced.id:
                    agreed = line
        exact = order_money.kept_line(agreed, payer=payer)
        if exact is not None:
            return exact
    return order_money.position_line(replaced, payer=payer)


def addition_more(
    job: ServiceOrderJob, positions: list[ServiceOrderPosition],
    agreed_of: Callable[[ServiceOrderPosition], MoneyLine | None],
) -> tuple[Decimal, Decimal] | None:
    """Anto's D4 follow-up A: what an «Ergänzung» costs more than accepted, net and gross — a new
    line in full, a copy less what was agreed for the line it replaces (`agreed_of`), summed by the
    one money calculation (net summed, VAT once). None for another job or nothing priced."""

    if job.addition_number is None:
        return None
    by_id = {position.id: position for position in positions}
    payer = job.billing_category.value
    lines: list[MoneyLine] = []
    for position in positions:
        if position.job_id != job.id:
            continue
        line = order_money.position_line(position, payer=payer)
        if line is None:
            continue
        lines.append(line)
        replaced = by_id.get(position.replaces_position_id) if position.replaces_position_id else None
        was = agreed_of(replaced) if replaced is not None else None
        if was is not None:
            lines.append(dataclasses.replace(was, quantity=-Fraction(was.quantity)))
    if not lines:
        return None
    (total,) = payer_totals(lines, cash_rounding=Decimal("0.01")).values()
    return total.net, total.total


def additions_of(
    positions: list[ServiceOrderPosition], agreed: dict[uuid.UUID, Decimal | None], *, payer: str
) -> list[LineAddition]:
    """Decision 166, D4 = B: what each line adds now, in CHF — its total now minus the total the
    customer agreed to; a new priced line counts in full. Pure, worked out each time, never
    stored. A text, a line costing no more than agreed, or a removed line adds nothing (check 142)."""

    out = []
    for position in positions:
        if position.kind is PositionKind.TEXT:
            continue
        now = line_net(position, payer)
        if now is None:
            continue
        if position.id not in agreed:
            out.append(LineAddition(position_id=position.id, new_line=True, more_net=now))
            continue
        before = agreed[position.id] or Decimal(0)
        if now > before:
            out.append(LineAddition(position_id=position.id, new_line=False, more_net=now - before))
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


def _open_addition(db: Session, job: ServiceOrderJob) -> ServiceOrderJob | None:
    return db.scalar(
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


def addition_job(db: Session, *, order: ServiceOrder, job: ServiceOrderJob, actor_id: uuid.UUID) -> ServiceOrderJob:
    """The job an asked addition to `job` goes onto: its open «Ergänzung» (not yet answered,
    removed or stopped), else a new one, numbered per order over every job ever opened so — a
    number is never reused. It waits for the customer's answer. The order's row is locked by
    the write (If-Match on the order), and the partial unique index keeps the number unique."""

    open_one = _open_addition(db, job)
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
    agreed = agreed_lines(db, acceptance=acceptance) or {}
    if not any(a.new_line for a in additions_of(new_lines, agreed, payer=job.billing_category.value)):
        return job
    return addition_job(db, order=order, job=job, actor_id=actor_id)


# --- a changed line, asked as a whole (D4 follow-up A, check 143) ----------------------------------


@dataclass(frozen=True)
class Settled:
    """What a change of a line on an accepted job became (for the order's version and history)."""

    # The copy on the «Ergänzung» that now asks the change (new or updated).
    replacement: ServiceOrderPosition | None = None
    # An open copy was withdrawn (the line changed back to no more than agreed).
    withdrew: bool = False


def open_replacement(db: Session, position_id: uuid.UUID) -> ServiceOrderPosition | None:
    """The copy waiting on an open «Ergänzung» that replaces the line, if any."""

    return db.scalar(
        select(ServiceOrderPosition)
        .join(ServiceOrderJob, ServiceOrderJob.id == ServiceOrderPosition.job_id)
        .where(
            ServiceOrderPosition.replaces_position_id == position_id,
            ServiceOrderJob.answer_state.in_((JobAnswerState.DRAFT, JobAnswerState.WAITING)),
            ServiceOrderJob.removed_at.is_(None),
        )
        .limit(1)
    )


def _withdraw(
    db: Session, *, order: ServiceOrder, copies: list[ServiceOrderPosition], actor_id: uuid.UUID, why: str
) -> None:
    """Open copies go; an «Ergänzung» left with nothing is removed (never deleted: its number
    stays taken), so nothing waits for an answer about a change no longer meant."""

    emptied: set[uuid.UUID] = set()
    for copy in copies:
        record_audit_event(
            db, entity_type=ORDER_ENTITY_TYPE, entity_id=order.id, tenant_id=order.tenant_id,
            action="service_order_change_withdrawn", actor_id=actor_id,
            before={"positionId": str(copy.id), "jobId": str(copy.job_id),
                    "replacesPositionId": str(copy.replaces_position_id), "text": copy.text},
            reason=why,
        )
        emptied.add(copy.job_id)
        db.delete(copy)
    db.flush()
    for job_id in emptied:
        if db.scalar(select(func.count()).where(ServiceOrderPosition.job_id == job_id)) == 0:
            addition = db.get(ServiceOrderJob, job_id)
            assert addition is not None
            addition.removed_at, addition.removed_by, addition.updated_by = utcnow(), actor_id, actor_id


def withdraw_for_lines(
    db: Session, *, order: ServiceOrder, position_ids: list[uuid.UUID], actor_id: uuid.UUID, why: str
) -> set[uuid.UUID]:
    """A line removed, or its job declined, stopped or removed: the open copies replacing it go.
    Answers the ids of the copies deleted."""

    if not position_ids:
        return set()
    copies = list(
        db.scalars(
            select(ServiceOrderPosition)
            .join(ServiceOrderJob, ServiceOrderJob.id == ServiceOrderPosition.job_id)
            .where(
                ServiceOrderPosition.replaces_position_id.in_(position_ids),
                ServiceOrderJob.answer_state.in_((JobAnswerState.DRAFT, JobAnswerState.WAITING)),
                ServiceOrderJob.removed_at.is_(None),
            )
            .order_by(ServiceOrderPosition.id)
        )
    )
    _withdraw(db, order=order, copies=copies, actor_id=actor_id, why=why)
    return {copy.id for copy in copies}


def _refuse_copy_not_more(db: Session, *, copy: ServiceOrderPosition, before: dict[str, Any]) -> None:
    """A copy edited on its «Ergänzung» still asks a change that costs more than what was agreed
    for the line it replaces (`agreed_lines`, as `additions_of` measures it); taken down to it or below, it would ask nothing — the line itself is changed back
    instead, which withdraws the copy."""

    if all(before[name] == getattr(copy, name) for name in MONEY_FIELDS):
        return
    replaced = db.get(ServiceOrderPosition, copy.replaces_position_id)
    replaced_job = db.get(ServiceOrderJob, replaced.job_id) if replaced is not None else None
    if replaced is None or replaced_job is None:
        return
    payer = replaced_job.billing_category.value
    acceptance = acceptance_that_asks(db, replaced_job)
    agreed_by_line = agreed_lines(db, acceptance=acceptance) if acceptance is not None else None
    agreed = (
        agreed_by_line[replaced.id]
        if agreed_by_line is not None and replaced.id in agreed_by_line
        else line_net(replaced, payer)
    )
    now = line_net(copy, payer)
    if now is not None and agreed is not None and now <= agreed:
        raise ConflictError(
            "This line asks a change of an accepted line; at no more than accepted it asks nothing — "
            "change the accepted line instead.",
            details={"reason": "service_order_addition_not_more", "positionId": str(copy.id)},
        )


def settle_change(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, position: ServiceOrderPosition,
    before: dict[str, Any], actor_id: uuid.UUID,
) -> Settled:
    """After a line of `job` was changed in place (not yet flushed): when the change is asked and
    the line now costs more than the customer agreed to, the line goes back to `before` (what it
    was before this change) and a copy with the new figures asks the change on the «Ergänzung»
    (a second change updates that copy). At or below the agreed total it is applied as typed, and
    an open copy is withdrawn. Does not commit."""

    if position.replaces_position_id is not None:
        _refuse_copy_not_more(db, copy=position, before=before)
    acceptance = acceptance_that_asks(db, job)
    if acceptance is None:
        return Settled()
    existing = open_replacement(db, position.id)
    if all(before[name] == getattr(position, name) for name in MONEY_FIELDS):
        # Only the text or «Prüfung nötig»: nothing is asked or withdrawn; an open copy follows.
        if existing is not None:
            existing.text, existing.check_needed, existing.updated_by = position.text, position.check_needed, actor_id
        return Settled()
    payer = job.billing_category.value
    agreed = agreed_lines(db, acceptance=acceptance)
    if agreed is None or position.id not in agreed:
        # A yes recorded before the lines were kept: the line as it stood just before the change.
        now_state = line_state(position)
        put_state(position, before)
        measure = line_net(position, payer)
        put_state(position, now_state)
        agreed = {**(agreed or {}), position.id: measure}
    found = additions_of([position], agreed, payer=payer)
    if not found:
        if existing is not None:
            _withdraw(db, order=order, copies=[existing], actor_id=actor_id, why="changed back")
        return Settled(withdrew=existing is not None)
    changed = line_state(position)
    put_state(position, before)
    if existing is not None:
        put_state(existing, changed)
        existing.updated_by = actor_id
        copy = existing
    else:
        target = addition_job(db, order=order, job=job, actor_id=actor_id)
        last = db.scalar(select(func.max(ServiceOrderPosition.sort_index)).where(ServiceOrderPosition.job_id == target.id))
        copy = ServiceOrderPosition(
            tenant_id=order.tenant_id, service_order_id=order.id, job_id=target.id,
            sort_index=(last or 0) + 1, kind=position.kind, replaces_position_id=position.id,
            created_by=actor_id, updated_by=actor_id,
        )
        put_state(copy, changed)
        db.add(copy)
    db.flush()
    record_audit_event(
        db, entity_type=ORDER_ENTITY_TYPE, entity_id=order.id, tenant_id=order.tenant_id,
        action="service_order_change_asked", actor_id=actor_id,
        after={"positionId": str(copy.id), "jobId": str(copy.job_id), "replacesPositionId": str(position.id),
               "text": copy.text, "moreNet": str(found[0].more_net)},
    )
    return Settled(replacement=copy)


def take_over_on_yes(
    db: Session, *, order: ServiceOrder, accepted_job_ids: set[uuid.UUID], positions: list[ServiceOrderPosition],
    jobs: dict[uuid.UUID, ServiceOrderJob], actor_id: uuid.UUID,
) -> set[uuid.UUID]:
    """A yes to an «Ergänzung»: each copy in it moves its figures onto the line it replaces, in
    place — the line keeps its clocks, «done» and time to bill — and the copy goes. The answer
    already kept the copy as answered (with the line it replaces), so what was agreed stays
    readable. A copy whose line is gone stays as a line of its own. A line whose job is no longer
    accepted, or was stopped (decision 54) — also in this same answer — is not changed: its copy
    is withdrawn. A chosen time to bill on the line is reopened, as a clock correction does
    (decision 81): the agreed time changed. Call after the answer's lines are kept; does not
    commit. Answers the ids of the copies taken over or withdrawn (deleted)."""

    taken: set[uuid.UUID] = set()
    by_id = {p.id: p for p in positions}
    for copy in [p for p in positions if p.job_id in accepted_job_ids and p.replaces_position_id is not None]:
        line = by_id.get(copy.replaces_position_id) if copy.replaces_position_id else None
        if line is None:
            copy.replaces_position_id = None
            continue
        owner = jobs.get(line.job_id)
        if owner is None or owner.answer_state is not JobAnswerState.ACCEPTED or owner.stopped_at is not None:
            _withdraw(db, order=order, copies=[copy], actor_id=actor_id, why="job declined or stopped")
            taken.add(copy.id)
            continue
        reopened = billing.reopen_after_correction(db, position_id=line.id)
        before = {"text": line.text, "time": str(line.time_quantity) if line.time_quantity is not None else None,
                  "unitPrice": str(line.unit_price) if line.unit_price is not None else None}
        put_state(line, line_state(copy))
        line.updated_by = actor_id
        record_audit_event(
            db, entity_type=ORDER_ENTITY_TYPE, entity_id=order.id, tenant_id=order.tenant_id,
            action="service_order_change_taken", actor_id=actor_id, before=before,
            after={"positionId": str(line.id), "fromPositionId": str(copy.id), "text": line.text,
                   "time": str(line.time_quantity) if line.time_quantity is not None else None,
                   "unitPrice": str(line.unit_price) if line.unit_price is not None else None,
                   "timeToBillReopened": reopened},
        )
        taken.add(copy.id)
        db.delete(copy)
    return taken
