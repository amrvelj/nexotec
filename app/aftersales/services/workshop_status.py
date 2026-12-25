"""The workshop status of an order (KAN-813 criterion 5; build slice 1,
section 3.9; ADR-213).

not planned, planned, car here, in work, work done, checked, ready for pick-up,
handed over — **worked out, never set**: from the bookings (KAN-950), the stay
(here, left), the clocks and the positions done (KAN-814), the check (KAN-815) and
the commercial state of the order. `work_out` is the one rule; `refresh` writes
its answer into the projection `service_order_workshop_status` that the
order list reads, and is the projection's only writer
(`test_kan813_stay.py::test_no_write_path_sets_the_workshop_status`).

`refresh` runs inside every write that changes an input: every change of
the order goes through `service_order.record_order_change`, which calls it,
and the creation of an order and the arrival of its car call it too. A booking that
changes in the planner outside such a write (a release carried out after the commit,
a fact of the planner page) goes through `apply_bookings`.

KAN-1039: `refresh` reads each of the order's tables once (`read_rows`) and works every input out
of those rows (`counted_labour_of`, `labour_to_check_of`, `current_check`, `fail_positions_of`); a
write that has read them itself hands them over (`rows=`), and gets them back with the inputs
(`refresh_with`) for the order's read at its end. Nothing is kept beyond the request.
"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.aftersales.models.service_clock import ServiceOrderClock
from app.aftersales.models.service_order import (
    AnswerResult,
    JobAnswerState,
    PositionKind,
    PositionState,
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderJobAnswer,
    ServiceOrderPosition,
    ServiceOrderQualityCheck,
    ServiceOrderState,
    live_job,
)
from app.aftersales.models.service_stay import (
    ServiceOrderStay,
    ServiceOrderWorkshopStatus,
    ServiceStay,
    WorkshopStatus,
)
from app.aftersales.services import order_bookings, work_guard
from app.aftersales.services.order_bookings import BookingState
from app.core.base import utcnow

_LABOUR = frozenset({PositionKind.LABOUR_FIXED, PositionKind.LABOUR_TIME})


@dataclasses.dataclass(frozen=True)
class StatusInputs:
    order_state: ServiceOrderState
    car_here: bool
    car_left: bool
    clock_running: bool
    labour_count: int
    labour_done: int
    check_needed: bool
    check_passed: bool
    # KAN-815: the check that still holds failed — the car is back in work (decision 58).
    check_failed: bool = False
    # KAN-891: «Kontrolle nicht bestanden», a fail still open (`quality_check_failed`) — a mark
    # beside the status, never an input of it.
    fail_open: bool = False


def work_out(inputs: StatusInputs, *, planned: bool) -> WorkshopStatus | None:
    """Section 3.9. A car that left is handed over. A car that never came is planned while a
    live booking plans the order (`planned`: `order_bookings.is_planned`), else not planned; a
    cancelled order whose car never came has no workshop status (KAN-950; Anto, 2026-12-25).
    From its arrival on the bookings say nothing, a walk-in included. Then the
    work: a clock or done labour is «in work», all labour of the accepted jobs done is
    «work done», checked when no position needs the check (decision 50) or the check
    that still holds passed — back «in work» when it failed (decision 58) — ready for
    pick-up once the order is ready for billing."""

    if not inputs.car_here:
        if inputs.car_left:
            return WorkshopStatus.HANDED_OVER
        if inputs.order_state is ServiceOrderState.CANCELLED:
            return None
        return WorkshopStatus.PLANNED if planned else WorkshopStatus.NOT_PLANNED
    if inputs.clock_running or inputs.check_failed:
        # A failed check that still holds sends the car back to work whatever the labour says
        # (section 3.6; e.g. its job waits for the answer to a priced rework).
        return WorkshopStatus.IN_WORK
    if inputs.labour_count and inputs.labour_done == inputs.labour_count:
        if inputs.check_needed and not inputs.check_passed:
            return WorkshopStatus.WORK_DONE
        if inputs.order_state is ServiceOrderState.READY_FOR_BILLING:
            return WorkshopStatus.READY_FOR_PICKUP
        return WorkshopStatus.CHECKED
    if inputs.labour_done:
        return WorkshopStatus.IN_WORK
    return WorkshopStatus.CAR_HERE


def stays_of(db: Session, order_id: uuid.UUID) -> list[ServiceStay]:
    """The order's stays, latest arrival last."""

    return list(
        db.scalars(
            select(ServiceStay)
            .join(ServiceOrderStay, ServiceOrderStay.stay_id == ServiceStay.id)
            .where(ServiceOrderStay.service_order_id == order_id)
            .order_by(ServiceStay.arrived_at, ServiceStay.id)
        )
    )


@dataclasses.dataclass(frozen=True)
class OrderRows:
    """What one request has read of an order's own tables (KAN-1039), handed to every rule that
    needs them instead of each asking again. Current only while nothing is added to or deleted
    from these tables after the read — a change of a row read here is seen (the rows are the
    session's own objects). Never kept beyond the request. Read by `read_rows`, as the database
    holds them."""

    # Every job, removed ones included (ADR-278 (2)), by sort index.
    every_job: list[ServiceOrderJob]
    # The order's positions, by sort index.
    positions: list[ServiceOrderPosition]
    # Every answer of the order, oldest first.
    answers: list[ServiceOrderJobAnswer]
    # Every quality check of the order, newest first.
    checks: list[ServiceOrderQualityCheck]
    # The order's stays, latest arrival last.
    stays: list[ServiceStay]

    @property
    def jobs(self) -> list[ServiceOrderJob]:
        """The live jobs (`live_job()`)."""

        return [job for job in self.every_job if job.removed_at is None]


def _as_stored(db: Session, stmt):
    # The rows as the database holds them, also those this request made or changed (a price typed
    # «100.00» reads «100.0000», as the order's read showed it before KAN-1039 kept the rows). The
    # session is flushed first, so nothing pending is overwritten.
    return list(db.scalars(stmt.execution_options(populate_existing=True)))


def jobs_of(db: Session, order: ServiceOrder) -> list[ServiceOrderJob]:
    """Every job of the order, removed ones included, by sort index (`OrderRows.every_job`)."""

    db.flush()
    return _as_stored(
        db,
        select(ServiceOrderJob)
        .where(ServiceOrderJob.service_order_id == order.id)
        .order_by(ServiceOrderJob.sort_index, ServiceOrderJob.id),
    )


def positions_of(db: Session, order: ServiceOrder) -> list[ServiceOrderPosition]:
    """The order's positions by sort index (`OrderRows.positions`)."""

    db.flush()
    return _as_stored(
        db,
        select(ServiceOrderPosition)
        .where(ServiceOrderPosition.service_order_id == order.id)
        .order_by(ServiceOrderPosition.sort_index, ServiceOrderPosition.id),
    )


def _answers(db: Session, order: ServiceOrder) -> list[ServiceOrderJobAnswer]:
    return _as_stored(
        db,
        select(ServiceOrderJobAnswer)
        .where(ServiceOrderJobAnswer.service_order_id == order.id)
        .order_by(ServiceOrderJobAnswer.recorded_at, ServiceOrderJobAnswer.id),
    )


def read_rows(
    db: Session,
    order: ServiceOrder,
    *,
    every_job: list[ServiceOrderJob] | None = None,
    positions: list[ServiceOrderPosition] | None = None,
) -> OrderRows:
    """The order's jobs, positions, answers, checks and stays, one read each, after a flush and
    as the database holds them. `every_job`, `positions`: those the caller has read already
    (`jobs_of`, `positions_of`) and that are still current — none added or deleted since."""

    db.flush()
    return OrderRows(
        every_job=every_job if every_job is not None else jobs_of(db, order),
        positions=positions if positions is not None else positions_of(db, order),
        answers=_answers(db, order),
        checks=_as_stored(
            db,
            select(ServiceOrderQualityCheck)
            .where(ServiceOrderQualityCheck.service_order_id == order.id)
            .order_by(ServiceOrderQualityCheck.checked_at.desc(), ServiceOrderQualityCheck.id.desc()),
        ),
        stays=_as_stored(
            db,
            select(ServiceStay)
            .join(ServiceOrderStay, ServiceOrderStay.stay_id == ServiceStay.id)
            .where(ServiceOrderStay.service_order_id == order.id)
            .order_by(ServiceStay.arrived_at, ServiceStay.id),
        ),
    )


def counted_labour(db: Session, order: ServiceOrder) -> list[ServiceOrderPosition]:
    """The labour that counts for «work done»: of the accepted jobs not stopped (decision
    50). A job the customer stopped («hours billed») stays accepted but its labour no longer
    counts: the work on it ended with the stop, and it is never clocked or done again
    (decision 54; Anto, 2026-11-29, KAN-870). Whether a check still holds reads the recorded
    answers, not the jobs' states (`current_check`)."""

    accepted = list(
        db.scalars(
            select(ServiceOrderJob).where(
                ServiceOrderJob.service_order_id == order.id,
                ServiceOrderJob.answer_state == JobAnswerState.ACCEPTED,
                live_job(),
            )
        )
    )
    positions = db.scalars(select(ServiceOrderPosition).where(ServiceOrderPosition.service_order_id == order.id))
    return counted_labour_of(accepted, positions)


def counted_labour_of(
    jobs: Iterable[ServiceOrderJob], positions: Iterable[ServiceOrderPosition]
) -> list[ServiceOrderPosition]:
    """`counted_labour` from the order's jobs and positions the caller has already read (the
    order's read, KAN-996): the same rule, no read of its own."""

    counted_jobs = {
        job.id for job in jobs if job.answer_state is JobAnswerState.ACCEPTED and job.stopped_at is None
    }
    return [p for p in positions if p.kind in _LABOUR and p.job_id in counted_jobs]


def labour_to_check(db: Session, order: ServiceOrder, labour: list[ServiceOrderPosition]) -> list[ServiceOrderPosition]:
    """`labour_to_check_of` for an order whose rows the caller has not read."""

    jobs = [job for job in jobs_of(db, order) if job.removed_at is None]
    return labour_to_check_of(jobs, positions_of(db, order), _answers(db, order), labour)


def labour_to_check_of(
    jobs: Iterable[ServiceOrderJob],
    positions: Iterable[ServiceOrderPosition],
    answers: Iterable[ServiceOrderJobAnswer],
    labour: list[ServiceOrderPosition],
) -> list[ServiceOrderPosition]:
    """The labour whose «Prüfung nötig» counts (section 3.6, «no position has check needed»):
    the counted labour, and labour **done** on a job that was accepted and now waits for the
    customer's answer again (ruling 30; since KAN-1005 PR-6 only in orders from before it) — work
    done that needs the check does not stop needing it because its job's amount moved. Not a declined or stopped job's, not a job never
    accepted (KAN-815 review). `jobs`, `positions`, `answers`: the order's live jobs, its
    positions and all of its answers, as the caller has read them (KAN-1039)."""

    counted = {p.id for p in labour}
    ever_accepted = {a.job_id for a in answers if a.result is AnswerResult.ACCEPTED}
    waiting_again = {
        job.id
        for job in jobs
        if job.answer_state is JobAnswerState.WAITING and job.stopped_at is None and job.removed_at is None
    } & ever_accepted
    done_waiting = [
        p
        for p in positions
        if p.kind in _LABOUR and p.job_id in waiting_again and p.state is PositionState.DONE and p.id not in counted
    ]
    return list(labour) + done_waiting


def latest_check(
    db: Session, order: ServiceOrder, *, checks: Sequence[ServiceOrderQualityCheck] | None = None
) -> ServiceOrderQualityCheck | None:
    """The order's latest quality check, whether or not it still holds. `checks`: the order's
    checks newest first when the caller has read them (`quality_checks.checks_of`, the same
    order), so the order's read asks once (KAN-996)."""

    if checks is not None:
        return checks[0] if checks else None
    return db.scalar(
        select(ServiceOrderQualityCheck)
        .where(ServiceOrderQualityCheck.service_order_id == order.id)
        .order_by(ServiceOrderQualityCheck.checked_at.desc(), ServiceOrderQualityCheck.id.desc())
        .limit(1)
    )


def fail_positions(
    db: Session, order: ServiceOrder, *, checks: Sequence[ServiceOrderQualityCheck] | None = None
) -> list[ServiceOrderPosition]:
    """`fail_positions_of` for an order whose rows the caller has not read."""

    latest = latest_check(db, order, checks=checks)
    if latest is None or latest.passed:
        return []
    return fail_positions_of(jobs_of(db, order), positions_of(db, order), [latest])


def fail_positions_of(
    every_job: Iterable[ServiceOrderJob],
    positions: Iterable[ServiceOrderPosition],
    checks: Sequence[ServiceOrderQualityCheck],
) -> list[ServiceOrderPosition]:
    """The positions that hold a failed check open (Anto, 2026-12-01, KAN-891 Q3 option A): when
    the order's latest check failed, its labour carrying «Prüfung nötig» on a job that check judged
    (`judged_job_ids`) which the customer has neither declined nor stopped — whatever the job's
    answer state otherwise (in orders from before KAN-1005 PR-6, a rework re-priced made it wait again) and whether the position is
    done or open again. Empty when no fail is open. `every_job`, `positions`, `checks`: the order's
    jobs, its positions and its checks newest first, as the caller has read them (KAN-1039).

    The fail ends only with a pass, or with the customer's no or stop on the failed work, never by
    an edit at the desk: while it is open, «Prüfung nötig» on these positions is not unticked, and
    neither they nor their job are deleted (`positions.refuse_fail_held`)."""

    latest = checks[0] if checks else None
    if latest is None or latest.passed:
        return []
    judged = {uuid.UUID(job_id) for job_id in latest.judged_job_ids}
    if not judged:
        return []
    open_jobs = {
        job.id
        for job in every_job
        if job.id in judged and job.answer_state is not JobAnswerState.DECLINED and job.stopped_at is None
    }
    return [p for p in positions if p.kind in _LABOUR and p.check_needed and p.job_id in open_jobs]


def quality_check_failed(db: Session, order: ServiceOrder) -> bool:
    """«Kontrolle nicht bestanden» (section 3.9; KAN-891): a fail still open — the latest check
    failed and a position of `fail_positions` holds it. It stays while the car is back in work and
    while it waits for the new check (Q2); it ends with a pass, or when the customer's no or stop
    on the failed work leaves nothing that needs the check (Q3) — never beside «Kontrolliert» for
    a check nobody needs."""

    return bool(fail_positions(db, order))


def current_check(
    db: Session,
    order: ServiceOrder,
    *,
    labour: list[ServiceOrderPosition],
    checks: Sequence[ServiceOrderQualityCheck] | None = None,
    answers: Iterable[ServiceOrderJobAnswer] | None = None,
) -> ServiceOrderQualityCheck | None:
    """The order's latest quality check while it still holds (KAN-815; decision 84; ADR-244).
    It no longer holds once, after it, a job was accepted (the recorded answers, never a job's
    current state: a later stop or decline does not bring the check back — unless the job is
    deleted with its answers, when nothing was done to the car), a clock started on the order
    (as the clock now reads, corrections included), or labour was done (a position opened again
    and done once more). A **failed** check also ends with a stop or a no recorded after it on a
    job it judged (`judged_job_ids`: the jobs of `labour_to_check` when the check was made) — the
    customer refused the rework — and the car waits for a new check (otherwise a declined rework
    would hold it «in work» for good). A no to any other job ends nothing. None: no check holds.
    `answers`: every answer of the order when the caller has read them (KAN-1039)."""

    latest = latest_check(db, order, checks=checks)
    if latest is None:
        return None
    after = latest.checked_at
    if any(p.done_at is not None and p.done_at > after for p in labour):
        return None
    if answers is None:
        answers_after = [
            (job_id, result)
            for job_id, result in db.execute(
                select(ServiceOrderJobAnswer.job_id, ServiceOrderJobAnswer.result).where(
                    ServiceOrderJobAnswer.service_order_id == order.id,
                    ServiceOrderJobAnswer.recorded_at > after,
                )
            ).all()
        ]
    else:
        answers_after = [(a.job_id, a.result) for a in answers if a.recorded_at > after]
    # A stop or a no ends a fail only on a job the check judged (its labour counted then): a no
    # to a recommendation, or to a job that waited for the answer again, ends nothing.
    judged = set() if latest.passed else set(latest.judged_job_ids)
    accepted_after = any(
        result is AnswerResult.ACCEPTED or str(job_id) in judged for job_id, result in answers_after
    )
    clocked_after = db.scalar(
        select(
            exists().where(
                ServiceOrderClock.service_order_id == order.id,
                ServiceOrderClock.started_at > after,
            )
        )
    )
    return None if accepted_after or clocked_after else latest


def inputs_for(db: Session, order: ServiceOrder, *, rows: OrderRows | None = None) -> StatusInputs:
    """The status' inputs. `rows`: the order's rows when the caller has read them and they are
    current (`OrderRows`); else read here. Either way the clocks are asked here: one EXISTS for a
    running clock, one for a start after the latest check."""

    if rows is None:
        rows = read_rows(db, order)
    jobs = rows.jobs
    labour = counted_labour_of(jobs, rows.positions)
    check = current_check(db, order, labour=labour, checks=rows.checks, answers=rows.answers)
    return StatusInputs(
        order_state=order.state,
        car_here=any(stay.departed_at is None for stay in rows.stays),
        car_left=bool(rows.stays) and all(stay.departed_at is not None for stay in rows.stays),
        clock_running=work_guard.clock_running_on_order(db, tenant_id=order.tenant_id, order_id=order.id),
        labour_count=len(labour),
        labour_done=sum(1 for p in labour if p.state is PositionState.DONE),
        check_needed=any(p.check_needed for p in labour_to_check_of(jobs, rows.positions, rows.answers, labour)),
        check_passed=check is not None and check.passed,
        check_failed=check is not None and not check.passed,
        fail_open=bool(fail_positions_of(rows.every_job, rows.positions, rows.checks)),
    )


@dataclasses.dataclass(frozen=True)
class Refreshed:
    """What `refresh_with` read and worked out, for the order's read at the end of the same write
    (KAN-1039): current as long as the write adds or deletes no row of `rows` after it."""

    status: WorkshopStatus | None
    inputs: StatusInputs
    rows: OrderRows
    # The live jobs with a clock entry, when the write asked it for all of them and added or
    # removed no clock entry after (KAN-1072: `record_answers`); else the read asks it.
    clocked_jobs: frozenset[uuid.UUID] | None = None


def refresh(
    db: Session, order: ServiceOrder, *, rows: OrderRows | None = None, inputs: StatusInputs | None = None
) -> WorkshopStatus | None:
    """Works the status and the mark «Kontrolle nicht bestanden» out and writes them into the
    projection. Inside the caller's transaction; flushes, does not commit. `rows`: the order's
    rows when the caller has read them and they are current (`OrderRows`); else read here,
    after the flush. `inputs` (KAN-1099): the inputs the caller worked out in this write, under
    the order's row lock, when nothing they were worked from changed since but the order's state
    — which is taken from the order here; else worked out from `rows`."""

    return refresh_with(db, order, rows=rows, inputs=inputs).status


def refresh_with(
    db: Session, order: ServiceOrder, *, rows: OrderRows | None = None, inputs: StatusInputs | None = None
) -> Refreshed:
    """`refresh`, answering the rows and the inputs it worked from as well."""

    db.flush()
    if rows is None:
        rows = read_rows(db, order)
    if inputs is None:
        inputs = inputs_for(db, order, rows=rows)
    else:
        inputs = dataclasses.replace(inputs, order_state=order.state)
    # The bookings are asked only while they decide: before the car came.
    status = work_out(inputs, planned=not rows.stays and order_bookings.is_planned(db, order.id))
    row = db.scalar(
        select(ServiceOrderWorkshopStatus).where(ServiceOrderWorkshopStatus.service_order_id == order.id)
    )
    if row is None:
        db.add(
            ServiceOrderWorkshopStatus(
                tenant_id=order.tenant_id,
                service_order_id=order.id,
                status=status,
                quality_check_failed=inputs.fail_open,
                refreshed_at=utcnow(),
            )
        )
    elif row.status is not status or row.quality_check_failed != inputs.fail_open:
        row.status, row.quality_check_failed, row.refreshed_at = status, inputs.fail_open, utcnow()
    return Refreshed(status=status, inputs=inputs, rows=rows)


def apply_bookings(db: Session, order: ServiceOrder, states: Iterable[BookingState | None]) -> bool:
    """Bookings of the order as the planner now holds them, outside a write of the order itself:
    into the projection (`order_bookings.apply`), then the status is worked out again when one
    changed and the car never came — the last live booking released makes the order «Nicht
    eingeplant» (KAN-950). A state of none, or of another order, is left alone. The caller holds
    the order's row lock and commits. Returns whether the projection changed."""

    changed = [
        order_bookings.apply(db, order, state) for state in states if state is not None and state.order_id == order.id
    ]
    if not any(changed):
        return False
    if not stays_of(db, order.id):
        refresh(db, order)
    return True
