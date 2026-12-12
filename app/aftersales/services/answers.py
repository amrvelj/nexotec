"""The customer's answer per job (KAN-811, AS1-08; build slice 1, table 3.2;
rulings 30, 48, 49, 167, 172; decisions 31, 54, 64; checks 3 to 8).

| What happens | In state | Result | Refused when |
| --- | --- | --- | --- |
| Record «accepted», with how it came | Draft, waits | Accepted, with who, when and the amount; a job may be accepted before it has a price (ruling 167) | Already accepted; declined; stopped |
| Record «declined» | Draft, waits | Declined | The note is missing; stopped |
| Record «declined» on a job with clocked time | Any (an accepted job, or one waiting again with work running) | The clocks stop, the people are named in the fact `aftersales.service_order_job.stopped`, and the advisor's choice decides — «hours billed» keeps it accepted and stopped, «not billed» declines and stops it (ruling 48, decision 54) | The choice is missing |
| Record «declined» on an accepted job without clocked time | Accepted | Declined: nothing was done, so nothing stops | – |
| A job accepted with a price gets a new line, or a line that costs more | Accepted | Stays accepted: a new line, or the changed line as a whole, goes onto its own job «Ergänzung n», which waits; a line costing no more than agreed is applied as typed (KAN-1005 PR-6; ruling 188, Anto's D4; checks 136, 142, 143; `additions`). Slice 1's reset (ruling 30, check 5) is gone; «accepted before: CHF x» is read only for a job that waited again before it | – |
| An accepted job is changed while somebody is clocked on it | Accepted | Asks first, naming the person (ruling 49) | Not confirmed |
| A stopped job is changed, answered or clocked | Stopped | – | Always (decision 54) |

`record_answers` is the one write path of an answer (it replaced KAN-810's
`accept_job`). Every answer is its own row, `service_order_job_answer`, never
changed; deleting a job (draft, waiting, declined) deletes its answers with
it, and the order's history keeps them. The job's `answer_state` is the
state now. «Wartet auf
Antwort», «Arbeit ohne Antwort» and «accepted before» are worked out on read
(section 3.9), never stored.

**Accepted before a price** (rulings 167, 172): the answer's amount is null,
and positions entered later are the job's content — however many follow,
the job never waits again because of them. The order says who entered each
price and when (`priced_by`/`priced_at` on the position); no screen says the
customer was «shown» a price: a sentence about the past comes from a
recorded event.

**The clock** is KAN-814's. `work_guard` answers «nobody is clocked» until
then, so checks 6 and 8 are built against its two questions here and proved
end to end with KAN-814.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.order_planning import ReleaseCause, ServiceOrderBookingRelease
from app.aftersales.models.service_order import (
    AnswerChannel,
    AnswerResult,
    JobAnswerState,
    PositionKind,
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderJobAnswer,
    ServiceOrderJobAnswerLine,
    ServiceOrderPosition,
)
from app.aftersales.services import additions, booking_releases, order_money, work_guard, workshop_status
from app.aftersales.services.bill_time_reopen import ClockEvent, reopen_after_clock
from app.aftersales.services.service_order import (
    PRODUCER,
    order_follows_accepted_job,
    record_order_change,
    refuse_frozen,
)
from app.core.base import utcnow
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.outbox import OutboxEvent, publish
from app.core.uuid7 import uuid7

JOB_ENTITY_TYPE = "service_order_job"
JOB_STOPPED_EVENT = "aftersales.service_order_job.stopped"
_NOTE_LENGTH = 1000
_ANSWERABLE = frozenset({JobAnswerState.DRAFT, JobAnswerState.WAITING})


@dataclass(frozen=True)
class JobAnswerInput:
    job_id: uuid.UUID
    result: AnswerResult
    note: str | None = None
    # The advisor's choice when an accepted job with clocked time is declined (ruling 48).
    hours_billed: bool | None = None


# --- reading -------------------------------------------------------------------------------------


def answers_of(db: Session, *, order_id: uuid.UUID) -> list[ServiceOrderJobAnswer]:
    """Every answer of the order, oldest first."""

    return list(
        db.scalars(
            select(ServiceOrderJobAnswer)
            .where(ServiceOrderJobAnswer.service_order_id == order_id)
            .order_by(ServiceOrderJobAnswer.recorded_at, ServiceOrderJobAnswer.id)
        )
    )


def last_acceptance(answers: list[ServiceOrderJobAnswer], job_id: uuid.UUID) -> ServiceOrderJobAnswer | None:
    accepted = [a for a in answers if a.job_id == job_id and a.result is AnswerResult.ACCEPTED]
    return accepted[-1] if accepted else None


def accepted_before(job: ServiceOrderJob, answers: list[ServiceOrderJobAnswer]) -> ServiceOrderJobAnswer | None:
    """«Accepted before: CHF x» (ruling 30): a job that waits again after the amount it
    was accepted at changed. Worked out, never stored."""

    if job.answer_state is not JobAnswerState.WAITING:
        return None
    last = last_acceptance(answers, job.id)
    return last if last is not None and last.amount_gross is not None else None


def _job_positions(db: Session, job: ServiceOrderJob) -> list[ServiceOrderPosition]:
    return list(db.scalars(select(ServiceOrderPosition).where(ServiceOrderPosition.job_id == job.id)))


def lines_of(db: Session, *, order_id: uuid.UUID) -> dict[uuid.UUID, list[ServiceOrderJobAnswerLine]]:
    """The lines kept with each answer of the order (ADR-278 (1)), by answer, in the job's
    order as it stood. An answer recorded before KAN-1005 has none."""

    lines: dict[uuid.UUID, list[ServiceOrderJobAnswerLine]] = {}
    for line in db.scalars(
        select(ServiceOrderJobAnswerLine)
        .where(ServiceOrderJobAnswerLine.service_order_id == order_id)
        .order_by(ServiceOrderJobAnswerLine.sort_index, ServiceOrderJobAnswerLine.id)
    ):
        lines.setdefault(line.answer_id, []).append(line)
    return lines


def _keep_lines(
    db: Session, *, answer: ServiceOrderJobAnswer, job: ServiceOrderJob, positions: list[ServiceOrderPosition],
    actor_id: uuid.UUID,
) -> None:
    """ADR-278 (1), check 213: every line of the job is copied beside the answer — text,
    kind, article, quantity, unit, the price as typed and as shown, the VAT rate — so the order shows
    what the customer answered whatever the lines become. A copy, never a link."""

    for position in sorted(positions, key=lambda p: (p.sort_index, p.id)):
        line = order_money.position_line(position, payer=job.billing_category.value)
        figures = order_money.line_figures(line)
        unit = order_money.unit_price_figures(order_money.position_price(position))
        quantity = (
            None if position.kind is PositionKind.TEXT
            else Decimal(1) if position.kind is PositionKind.LABOUR_FIXED
            # KAN-964 PR-4: an article's quantity in its unit.
            else position.quantity if position.kind is PositionKind.ARTICLE
            else position.time_quantity
        )
        db.add(
            ServiceOrderJobAnswerLine(
                tenant_id=answer.tenant_id,
                answer_id=answer.id,
                service_order_id=answer.service_order_id,
                job_id=job.id,
                position_id=position.id,
                replaces_position_id=position.replaces_position_id,
                sort_index=position.sort_index,
                kind=position.kind,
                text=position.text,
                quantity=quantity,
                time_unit=position.time_unit if position.kind is PositionKind.LABOUR_TIME else None,
                work_units_per_hour=position.work_units_per_hour if position.kind is PositionKind.LABOUR_TIME else None,
                # KAN-964 PR-4 (ADR-278 (1)): the article and its unit, as they stood.
                article_id=position.article_id,
                article_number=position.article_number,
                unit_label=position.unit_label,
                unit_price=position.unit_price,
                price_entered=position.price_entered,
                vat_rate=position.vat_rate,
                unit_price_net=unit[0] if unit else None,
                unit_price_gross=unit[1] if unit else None,
                line_net=figures.net if figures else None,
                line_gross=figures.gross if figures else None,
                created_by=actor_id,
                updated_by=actor_id,
            )
        )


# --- the rules -------------------------------------------------------------------------------------


def refuse_stopped(job: ServiceOrderJob) -> None:
    """Decision 54: a stopped job is not changed, answered or clocked again — further work
    is a new position on another job."""

    if job.stopped_at is not None:
        raise ConflictError(
            f"Job «{job.name}» was stopped and can no longer be changed — further work is a new job.",
            details={"reason": "service_order_job_stopped"},
        )


def refuse_unconfirmed_change_while_clocked(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, confirmed: bool
) -> None:
    """Ruling 49, check 6: changing an accepted job's content (its positions, a package)
    while somebody is clocked on it asks first and names the person. Renaming the job is
    not asked: a text moves no amount and needs no new answer (decision 31). The work goes on; if the change moves the amount, the
    job waits for the answer and the order shows «Arbeit ohne Antwort»."""

    if confirmed or job.answer_state is not JobAnswerState.ACCEPTED:
        return
    people = work_guard.people_clocked_on_job(db, tenant_id=order.tenant_id, job_id=job.id)
    if people:
        names = ", ".join(person.label for person in people)
        raise ConflictError(
            f"{names} is working on job «{job.name}» right now — confirm the change first.",
            details={
                "reason": "service_order_job_clocked_confirm",
                "people": [{"userId": str(p.user_id), "label": p.label} for p in people],
            },
        )


def work_without_answer(db: Session, *, order: ServiceOrder, jobs: list[ServiceOrderJob]) -> set[uuid.UUID]:
    """«Arbeit ohne Antwort» (section 3.9): a job that waits for the answer while
    somebody is clocked on it. Worked out from the answers and the running clocks — one
    read for the order's waiting jobs (KAN-1039)."""

    waiting = [job.id for job in jobs if job.answer_state is JobAnswerState.WAITING]
    return work_guard.jobs_with_clock_running(db, tenant_id=order.tenant_id, job_ids=waiting)


def _publish_stopped(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, people: list[work_guard.ClockedPerson]
) -> None:
    """Ruling 48: the people whose clocks the stop ended are told. Aftersales states the
    fact in the stop's own transaction; telling them is platform's staff notification
    `assignment.workshop_job_stopped`, raised by its consumer of this fact (KAN-861,
    ADR-172; `app/platform/consumers.py`)."""

    publish(
        db,
        OutboxEvent(
            event_type=JOB_STOPPED_EVENT,
            tenant_id=order.tenant_id,
            producer=PRODUCER,
            # The job is the entity of this fact (its name says so); one payload shape for the
            # job's events (ADR-202) — the order's events keep theirs.
            aggregate_type=JOB_ENTITY_TYPE,
            aggregate_id=job.id,
            payload={
                "serviceOrderId": str(order.id),
                "orderNumber": order.order_number,
                "jobId": str(job.id),
                "jobName": job.name,
                # KAN-1121: n of «Ergänzung n» beside the plain name, null on any other job (ADR-345).
                "jobAdditionNumber": job.addition_number,
                "hoursBilled": job.hours_billed,
                "stoppedAt": job.stopped_at.isoformat() if job.stopped_at else None,
                "stoppedBy": str(job.stopped_by) if job.stopped_by else None,
                "people": [str(person.user_id) for person in people],
            },
        ),
    )


def _snapshot(job: ServiceOrderJob) -> dict[str, Any]:
    return {
        "jobId": str(job.id),
        "name": job.name,
        "answerState": job.answer_state.value,
        "stopped": job.stopped_at is not None,
        "hoursBilled": job.hours_billed,
    }


def _note(value: str | None) -> str | None:
    note = (value or "").strip()
    if len(note) > _NOTE_LENGTH:
        raise UnprocessableEntityError(
            f"A note has at most {_NOTE_LENGTH} characters.", details={"reason": "service_order_answer_note_too_long"}
        )
    return note or None


def _answer(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, data: JobAnswerInput, channel: AnswerChannel,
    actor_id: uuid.UUID, now: Any, positions: list[ServiceOrderPosition], time_clocked: bool,
    bookings: Callable[[], booking_releases.OrderBookings],
) -> list[ServiceOrderBookingRelease]:
    """One job's answer. `positions`: the job's positions, read once for the whole answer;
    `time_clocked`: a clock entry exists on the job (`work_guard.jobs_with_time_clocked`, asked
    once for the order's jobs); `bookings`: the order's bookings in the planner, read on the
    first decline and shared by every later one (KAN-1072). The order's change is recorded
    without the workshop status: `record_answers` works it out once after the last job
    (KAN-1039)."""

    refuse_stopped(job)
    note = _note(data.note)
    before = _snapshot(job)
    amount = None
    hours_billed = None
    told: list[work_guard.ClockedPerson] = []
    decided: list[ServiceOrderBookingRelease] = []
    released: list[str] = []
    kept: list[str] = []
    if data.result is AnswerResult.ACCEPTED:
        if job.answer_state not in _ANSWERABLE:
            raise ConflictError(
                f"Job «{job.name}» already has the answer «{job.answer_state.value}».",
                details={"reason": "service_order_job_already_answered", "answerState": job.answer_state.value},
            )
        amount = order_money.job_amount(job, positions)
        job.answer_state = JobAnswerState.ACCEPTED
        order_follows_accepted_job(order)
    else:
        if note is None:
            raise UnprocessableEntityError(
                f"A declined job needs a note — job «{job.name}».",
                details={"reason": "service_order_answer_note_required", "jobId": str(job.id)},
            )
        if job.answer_state is JobAnswerState.DECLINED:
            raise ConflictError(
                f"Job «{job.name}» already has the answer «declined».",
                details={"reason": "service_order_job_already_answered", "answerState": job.answer_state.value},
            )
        # KAN-1005 PR-6: the changed lines an «Ergänzung»'s yes took over are its job's lines now and
        # stay as they are; a no or a stop acts on the lines the «Ergänzung» still holds (ruling 48).
        # With none left there is nothing it could decline or stop: refused, never silently empty.
        if (
            job.addition_number is not None
            and job.answer_state is JobAnswerState.ACCEPTED
            and not positions
            and db.scalar(
                select(ServiceOrderJobAnswerLine.id)
                .where(
                    ServiceOrderJobAnswerLine.job_id == job.id,
                    ServiceOrderJobAnswerLine.replaces_position_id.is_not(None),
                )
                .limit(1)
            )
        ):
            raise ConflictError(
                f"«{job.name}»: the changes said yes to are part of the job now — change its lines instead.",
                details={"reason": "service_order_addition_taken_over", "jobId": str(job.id)},
            )
        # Ruling 48 whatever the job's state: a job that waits again while work runs on it
        # («Arbeit ohne Antwort», check 6) has clocked time just as an accepted one does.
        if time_clocked:
            # Ruling 48: work started — the clocks stop, the people are told, and the
            # advisor says whether the hours are billed.
            if data.hours_billed is None:
                raise UnprocessableEntityError(
                    f"Time was clocked on job «{job.name}» — say whether the hours are billed.",
                    details={"reason": "service_order_answer_hours_billed_required", "jobId": str(job.id)},
                )
            hours_billed = data.hours_billed
            # KAN-895 (ruling 233): the clocks about to end ran on after a choice made meanwhile.
            reopen_after_clock(
                db, tenant_id=order.tenant_id, order_id=order.id,
                position_ids=work_guard.positions_with_running_clock(db, tenant_id=order.tenant_id, job_id=job.id),
                actor_id=actor_id, event=ClockEvent.STOPPED,
            )
            told = work_guard.stop_clocks_on_job(db, tenant_id=order.tenant_id, job_id=job.id, actor_id=actor_id)
            job.stopped_at, job.stopped_by, job.hours_billed = now, actor_id, hours_billed
            job.answer_state = JobAnswerState.ACCEPTED if hours_billed else JobAnswerState.DECLINED
            _publish_stopped(db, order=order, job=job, people=told)
        else:
            job.answer_state = JobAnswerState.DECLINED
        # KAN-812 (decision 18, check 20): its work that has not started is released, what
        # has started is kept; carried out after the commit (`booking_releases`).
        order_bookings = bookings()
        decided = booking_releases.decide(
            db, order=order, actor_id=actor_id, job_id=job.id, not_started_only=True,
            cause=ReleaseCause.JOB_STOPPED if job.stopped_at is not None else ReleaseCause.JOB_DECLINED,
            bookings=order_bookings,
        )
        released = [str(row.booking_id) for row in decided]
        kept = [
            str(record.id)
            for record in booking_releases.kept_started(db, order=order, job_id=job.id, bookings=order_bookings)
        ]
    job.answered_at, job.answered_by, job.updated_by = now, actor_id, actor_id
    answer = ServiceOrderJobAnswer(
            id=uuid7(),
            tenant_id=order.tenant_id,
            service_order_id=order.id,
            job_id=job.id,
            result=data.result,
            channel=channel,
            note=note,
            amount_net=amount.net if amount else None,
            amount_gross=amount.gross if amount else None,
            hours_billed=hours_billed,
            recorded_at=now,
            recorded_by=actor_id,
            created_by=actor_id,
            updated_by=actor_id,
    )
    db.add(answer)
    _keep_lines(db, answer=answer, job=job, positions=positions, actor_id=actor_id)
    record_order_change(
        db, order, action="service_order_job_answered", actor_id=actor_id, before=before,
        after={
            **_snapshot(job),
            "result": data.result.value,
            "channel": channel.value,
            "note": note,
            "amountNet": str(amount.net) if amount else None,
            "amountGross": str(amount.gross) if amount else None,
            "orderState": order.state.value,
            "peopleTold": [person.label for person in told],
            # KAN-812: the job's bookings released and kept (started), named in the history.
            "bookingsReleased": released,
            "bookingsKept": kept,
        },
        reason=note,
        refresh=False,
    )
    return decided


def record_answers(
    db: Session, *, order: ServiceOrder, actor_id: uuid.UUID, channel: AnswerChannel, answers: list[JobAnswerInput],
    session_factory: Callable[[], Session],
) -> workshop_status.Refreshed:
    """D8 «Antwort erfassen»: the customer's answers to one or more jobs of the order, as
    they came (desk, phone, message). Whole or not at all. Commits; then the work of a
    declined or stopped job that has not started is released in the planner, each on a
    session of its own (KAN-812, ADR-047).

    KAN-1039: the order's jobs and positions are read once, before the first answer (no answer
    adds or deletes one); each job's answer is recorded (its version step and history row, as
    before), and the workshop status is worked out once after the last, from those rows and the
    order's answers, checks and stays read then. Answers what that refresh read and worked out,
    for the order's read."""

    refuse_frozen(order)
    if not answers:
        raise UnprocessableEntityError(
            "Record an answer for at least one job.", details={"reason": "service_order_answer_empty"}
        )
    job_ids = [a.job_id for a in answers]
    if len(set(job_ids)) != len(job_ids):
        raise UnprocessableEntityError(
            "Each job is answered once per entry.", details={"reason": "service_order_answer_job_twice"}
        )
    every_job = workshop_status.jobs_of(db, order)
    positions = workshop_status.positions_of(db, order)
    jobs = {job.id: job for job in every_job if job.removed_at is None}
    # KAN-1072: asked once for every live job, not only the declined — the order's read at the
    # end of this write needs the same set, and no answer adds or removes a clock entry (a stop
    # ends a running clock; the entry stays).
    clocked = frozenset(work_guard.jobs_with_time_clocked(db, tenant_id=order.tenant_id, job_ids=list(jobs)))
    read: list[booking_releases.OrderBookings] = []

    def bookings() -> booking_releases.OrderBookings:
        if not read:
            read.append(booking_releases.read_bookings(db, order=order))
        return read[0]

    now = utcnow()
    decided: list[ServiceOrderBookingRelease] = []
    for data in answers:
        job = jobs.get(data.job_id)
        if job is None:
            raise NotFoundError(f"Job {data.job_id} was not found.")
        decided += _answer(
            db, order=order, job=job, data=data, channel=channel, actor_id=actor_id, now=now,
            positions=[p for p in positions if p.job_id == job.id], time_clocked=job.id in clocked,
            bookings=bookings,
        )
    # KAN-1005 PR-6: a declined or stopped job is asked nothing more — open copies asking a change
    # of its lines are withdrawn, in one read for every such job (else an «Ergänzung» would wait for
    # ever). A yes to an «Ergänzung» moves each of its copies onto the line it replaces.
    ended = {data.job_id for data in answers
             if jobs[data.job_id].answer_state is JobAnswerState.DECLINED or jobs[data.job_id].stopped_at is not None}
    gone: set[uuid.UUID] = set()
    if ended:
        gone |= additions.withdraw_for_lines(
            db, order=order, position_ids=[p.id for p in positions if p.job_id in ended], actor_id=actor_id,
            why="job declined or stopped",
        )
    taken_over = {data.job_id for data in answers
                  if data.result is AnswerResult.ACCEPTED and jobs[data.job_id].addition_number is not None}
    if taken_over:
        gone |= additions.take_over_on_yes(
            db, order=order, accepted_job_ids=taken_over, positions=positions, jobs=jobs, actor_id=actor_id
        )
    positions = [p for p in positions if p.id not in gone]
    refreshed = replace(
        workshop_status.refresh_with(
            db, order, rows=workshop_status.read_rows(db, order, every_job=every_job, positions=positions)
        ),
        clocked_jobs=clocked,
    )
    db.commit()
    booking_releases.carry_out(session_factory, [row.id for row in decided])
    return refreshed
