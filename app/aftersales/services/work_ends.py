"""The planner ends a job's work when its last labour position is done (KAN-814
part 2d; decision 85; Anto's answer of 2026-11-29; ADR-243).

«Done» on the job's last open labour position means the job's work is over:
its booking running at that moment ends then, and its bookings that have not
started are released (`planning.public.end_work_of_job`, which never refuses).
An earlier position done changes nothing in the planner. The planner is
another context, so the call is never part of the «done»'s transaction (rule
12). Two steps, as the follow of a start (`work_follows`):

1. **Decide** (`decide`), inside the «done»'s own transaction: when every
   labour position of the job is now done, one `service_order_work_end` row is
   written, freezing the done time — so a retry sends the planner the same
   body under the same key.
2. **Carry out** (`carry_out`), after the «done»'s commit, each on a session of
   its own, after the phone has its answer (the route hands it to a background
   task): the planner's answer is stamped on the row in Aftersales' own
   transaction, and the order's projection takes the bookings it ended and
   released. A failure is counted on the row and logged; the «done» stands.

**Deleting the last open labour position** (KAN-876; Anto's answer A,
2026-12-01) counts as that «done»: when the desk deletes an open labour
position and the job's labour positions left are all done, `decide_on_delete`
writes the same row in the deletion's transaction and the delete route carries
it out after its answer. A job left with no labour position at all is not done:
nothing is written.

«Open again» changes nothing in the planner: a booking ended or released stays
so, and the desk plans again if the work goes on. A later «done» that is again
the job's last decides a new row.

**The daily repair** (`repair_pending`, the job `aftersales.work_ends`,
registered after `reconciliation.run_all`; ADR-047 addendum) carries out every
row still pending.
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from collections.abc import Callable, Sequence

from sqlalchemy import exists, select
from sqlalchemy.orm import Session, sessionmaker

from app.aftersales.models.order_planning import ServiceOrderWorkEnd
from app.aftersales.models.service_order import (
    PositionKind,
    PositionState,
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderPosition,
)
from app.aftersales.services import order_bookings
from app.core.base import utcnow
from app.planning.public import WorkEndOutcome, end_work_of_job

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], Session]

# A pending row the repair job retries: older than this, so it never races the request
# that decided it.
REPAIR_AFTER = dt.timedelta(minutes=5)
_ERROR_LENGTH = 200
LABOUR_KINDS = (PositionKind.LABOUR_FIXED, PositionKind.LABOUR_TIME)


def job_work_is_done(db: Session, *, job_id: uuid.UUID) -> bool:
    """Whether every labour position of the job is done (the caller has flushed the «done»)."""

    return not db.scalar(
        select(
            exists().where(
                ServiceOrderPosition.job_id == job_id,
                ServiceOrderPosition.kind.in_(LABOUR_KINDS),
                ServiceOrderPosition.state != PositionState.DONE,
            )
        )
    )


def _has_labour(db: Session, *, job_id: uuid.UUID) -> bool:
    return bool(
        db.scalar(
            select(exists().where(ServiceOrderPosition.job_id == job_id, ServiceOrderPosition.kind.in_(LABOUR_KINDS)))
        )
    )


def decide(
    db: Session,
    *,
    order: ServiceOrder,
    job: ServiceOrderJob,
    position: ServiceOrderPosition,
    done_at: dt.datetime,
    actor_id: uuid.UUID,
) -> ServiceOrderWorkEnd | None:
    """Writes the planner's end of the job's work, in the «done»'s transaction (the caller
    commits), when `position` was the job's last open labour position; else None."""

    db.flush()
    if not job_work_is_done(db, job_id=job.id):
        return None
    return _write(db, order=order, job=job, position_id=position.id, at=done_at, actor_id=actor_id)


def decide_on_delete(
    db: Session,
    *,
    order: ServiceOrder,
    job: ServiceOrderJob,
    position_id: uuid.UUID,
    at: dt.datetime,
    actor_id: uuid.UUID,
) -> ServiceOrderWorkEnd | None:
    """KAN-876 (Anto's answer A, 2026-12-01): the desk deleted an open labour position of the
    job (the caller has deleted it, in its own transaction). When labour positions are left and
    every one is done, the job's work is over as after a «done»: the same row is written, frozen
    at the deletion's time, with the deleted position's id (a plain id, as for a position opened
    again). A job left without any labour position is not «done»: nothing is written, and the
    planner stays as it is (the desk may be replacing the position)."""

    db.flush()
    if not _has_labour(db, job_id=job.id) or not job_work_is_done(db, job_id=job.id):
        return None
    return _write(db, order=order, job=job, position_id=position_id, at=at, actor_id=actor_id)


def _write(
    db: Session,
    *,
    order: ServiceOrder,
    job: ServiceOrderJob,
    position_id: uuid.UUID,
    at: dt.datetime,
    actor_id: uuid.UUID,
) -> ServiceOrderWorkEnd:
    row = ServiceOrderWorkEnd(
        tenant_id=order.tenant_id,
        service_order_id=order.id,
        job_id=job.id,
        position_id=position_id,
        done_at=at,
        done_by=actor_id,
        requested_at=utcnow(),
        attempts=0,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(row)
    db.flush()
    return row


def _stamp(session: Session, *, row_id: uuid.UUID, outcome: WorkEndOutcome | None, error: str | None) -> None:
    """Aftersales' own transaction after the planner's: the order's row, then the end's."""

    row = session.get(ServiceOrderWorkEnd, row_id)
    if row is None:
        return
    order = session.scalar(select(ServiceOrder).where(ServiceOrder.id == row.service_order_id).with_for_update())
    row = session.scalar(
        select(ServiceOrderWorkEnd)
        .where(ServiceOrderWorkEnd.id == row_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None or order is None or row.ended_at is not None:
        session.rollback()
        return
    row.attempts += 1
    if outcome is not None:
        row.ended_at = utcnow()
        row.bookings_ended = len(outcome.ended)
        row.bookings_released = len(outcome.released)
        row.last_error = None
        for record in (*outcome.ended, *outcome.released):
            state = order_bookings.state_of_record(record)
            if state is not None and state.order_id == order.id:
                order_bookings.apply(session, order, state)
    else:
        row.last_error = (error or "failed")[:_ERROR_LENGTH]
    session.commit()


def _carry_out_one(session: Session, row_id: uuid.UUID) -> bool:
    row = session.get(ServiceOrderWorkEnd, row_id)
    if row is None or row.ended_at is not None:
        session.rollback()
        return True
    tenant_id, order_id, job_id, done_at, actor_id = (
        row.tenant_id, row.service_order_id, row.job_id, row.done_at, row.done_by
    )
    session.rollback()
    outcome = end_work_of_job(
        session,
        dealership_id=tenant_id,
        actor_id=actor_id,
        reference_id=order_id,
        job_id=job_id,
        at=done_at,
        idempotency_key=f"aftersales.work_end:{row_id}",
    )
    _stamp(session, row_id=row_id, outcome=outcome, error=None)
    return True


def carry_out(session_factory: SessionFactory, row_ids: Sequence[uuid.UUID]) -> int:
    """Tells the planner each job's work is over, each on a session of its own (ADR-047).
    Never raises: a failure is counted on its row for the repair job. Returns how many the
    planner answered."""

    done = 0
    for row_id in row_ids:
        session = session_factory()
        try:
            if _carry_out_one(session, row_id):
                done += 1
        except Exception as exc:  # noqa: BLE001 — the «done» stands; the repair job retries it
            session.rollback()
            logger.warning(
                "aftersales_work_end_failed",
                extra={"workEndId": str(row_id), "error": type(exc).__name__},
            )
            try:
                _stamp(session, row_id=row_id, outcome=None, error=f"{type(exc).__name__}: {exc}")
            except Exception:  # noqa: BLE001 — counting the failure must not hide the first one
                session.rollback()
        finally:
            session.close()
    return done


def repair_pending(session_factory: SessionFactory) -> tuple[int, int]:
    """The daily repair (`aftersales.work_ends`): carries out every end still pending after
    `REPAIR_AFTER`. Returns (ended, pending before)."""

    session = session_factory()
    try:
        cutoff = utcnow() - REPAIR_AFTER
        ids = list(
            session.scalars(
                select(ServiceOrderWorkEnd.id)
                .where(ServiceOrderWorkEnd.ended_at.is_(None), ServiceOrderWorkEnd.requested_at < cutoff)
                .order_by(ServiceOrderWorkEnd.requested_at, ServiceOrderWorkEnd.id)
            )
        )
    finally:
        session.close()
    return carry_out(session_factory, ids), len(ids)


def run_daily_repair(db: Session) -> None:
    """The daily job `aftersales.work_ends` (ADR-047 addendum): each pending end on a
    session of its own, bound where the scheduler's is."""

    factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False, expire_on_commit=False)
    ended, pending = repair_pending(factory)
    log = logger.error if ended < pending else logger.info
    log(
        "aftersales.work_ends: ended=%d pending_before=%d",
        ended,
        pending,
        extra={"ended": ended, "pendingBefore": pending},
    )
