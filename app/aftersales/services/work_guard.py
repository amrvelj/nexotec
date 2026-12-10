"""Whether work has been clocked (KAN-810, KAN-811, KAN-814; tables 3.1 to
3.3; checks 6 to 9).

The rules of the slice that turn on a clock ask here and nowhere else: an
order on which a clock has run cannot be cancelled (decision 51: its jobs are
declined instead); a job or a position with clocked time cannot be deleted
(decision 64); a change of an accepted job while somebody is clocked on it
asks first, naming them (ruling 49, check 6); the customer's stop ends the
job's clocks and names whose they were (ruling 48, check 8); a running clock
puts the car «in work» (section 3.9).

KAN-814 gave them their bodies: each reads `service_order_clock` on the
caller's session. They read the table directly (not `clocks`, which builds
on the rules that call them). `stop_clocks_on_job` writes inside the
caller's transaction and does not commit.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.aftersales.models.service_clock import ClockStopCause, ServiceOrderClock
from app.core.base import utcnow


@dataclass(frozen=True)
class ClockedPerson:
    """A person with a clock on a job: whom the order names before a change (check 6)."""

    user_id: uuid.UUID
    label: str


def _any(db: Session, *conditions) -> bool:
    return bool(db.scalar(select(exists().where(*conditions))))


def clock_has_run_on_order(db: Session, *, tenant_id: uuid.UUID, order_id: uuid.UUID) -> bool:
    """A clock entry exists on any position of the order, running or stopped."""

    return _any(db, ServiceOrderClock.tenant_id == tenant_id, ServiceOrderClock.service_order_id == order_id)


def time_clocked_on_job(db: Session, *, tenant_id: uuid.UUID, job_id: uuid.UUID) -> bool:
    """A clock entry exists on any position of the job."""

    return _any(db, ServiceOrderClock.tenant_id == tenant_id, ServiceOrderClock.job_id == job_id)


def jobs_with_time_clocked(db: Session, *, tenant_id: uuid.UUID, job_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """Of these jobs, those with a clock entry on any position — `time_clocked_on_job` for a
    whole order in one read (KAN-996: the order's read asked it once per job)."""

    if not job_ids:
        return set()
    return set(
        db.scalars(
            select(ServiceOrderClock.job_id)
            .where(ServiceOrderClock.tenant_id == tenant_id, ServiceOrderClock.job_id.in_(list(job_ids)))
            .distinct()
        )
    )


def jobs_with_clock_running(
    db: Session, *, tenant_id: uuid.UUID, job_ids: Collection[uuid.UUID]
) -> set[uuid.UUID]:
    """Of these jobs, those on which a clock runs now — `people_clocked_on_job` asked for several
    jobs in one read (KAN-1039: «Arbeit ohne Antwort» asked it once per waiting job)."""

    if not job_ids:
        return set()
    return set(
        db.scalars(
            select(ServiceOrderClock.job_id)
            .where(
                ServiceOrderClock.tenant_id == tenant_id,
                ServiceOrderClock.job_id.in_(list(job_ids)),
                ServiceOrderClock.stopped_at.is_(None),
            )
            .distinct()
        )
    )


def time_clocked_on_position(db: Session, *, tenant_id: uuid.UUID, position_id: uuid.UUID) -> bool:
    """A clock entry exists on the position."""

    return _any(db, ServiceOrderClock.tenant_id == tenant_id, ServiceOrderClock.position_id == position_id)


def _running_on_job(db: Session, *, tenant_id: uuid.UUID, job_id: uuid.UUID, lock: bool) -> list[ServiceOrderClock]:
    stmt = (
        select(ServiceOrderClock)
        .where(
            ServiceOrderClock.tenant_id == tenant_id,
            ServiceOrderClock.job_id == job_id,
            ServiceOrderClock.stopped_at.is_(None),
        )
        .order_by(ServiceOrderClock.started_at, ServiceOrderClock.id)
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return list(db.scalars(stmt))


def _people(clocks: list[ServiceOrderClock]) -> list[ClockedPerson]:
    people: dict[uuid.UUID, ClockedPerson] = {}
    for clock in clocks:
        people.setdefault(clock.user_id, ClockedPerson(user_id=clock.user_id, label=clock.user_label))
    return list(people.values())


def people_clocked_on_job(db: Session, *, tenant_id: uuid.UUID, job_id: uuid.UUID) -> list[ClockedPerson]:
    """The people whose clock runs on a position of the job now (ruling 49, check 6)."""

    return _people(_running_on_job(db, tenant_id=tenant_id, job_id=job_id, lock=False))


def stop_clocks_on_job(
    db: Session, *, tenant_id: uuid.UUID, job_id: uuid.UUID, actor_id: uuid.UUID
) -> list[ClockedPerson]:
    """Stops every running clock on the job and answers whose it was, so they are told
    (ruling 48, check 8). The running clocks are read FOR UPDATE, so a technician's start
    that stops one at the same moment is waited for. Inside the caller's transaction;
    does not commit."""

    running = _running_on_job(db, tenant_id=tenant_id, job_id=job_id, lock=True)
    now = utcnow()
    for clock in running:
        clock.stopped_at, clock.stopped_by, clock.stop_cause = now, actor_id, ClockStopCause.JOB_STOPPED
        clock.updated_by = actor_id
    db.flush()
    return _people(running)


def positions_with_running_clock(db: Session, *, tenant_id: uuid.UUID, job_id: uuid.UUID) -> list[uuid.UUID]:
    """The job's positions a clock runs on now (KAN-895: the customer's stop is about to end
    them). A start waits for the order's row, which the caller holds, so none appears before
    `stop_clocks_on_job` ends them."""

    return sorted({clock.position_id for clock in _running_on_job(db, tenant_id=tenant_id, job_id=job_id, lock=False)})


def clock_running_on_order(db: Session, *, tenant_id: uuid.UUID, order_id: uuid.UUID) -> bool:
    """A clock runs on a position of the order now (KAN-813: «in work», section 3.9)."""

    return _any(
        db,
        ServiceOrderClock.tenant_id == tenant_id,
        ServiceOrderClock.service_order_id == order_id,
        ServiceOrderClock.stopped_at.is_(None),
    )
