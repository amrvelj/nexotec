"""The technician's endpoints (KAN-814; P2: start, stop, done, open again).

Behind the `aftersales` module switch, router-level (a Betrieb without the
module gets 404 for everybody, check 42), and behind the matrix row
`workshop_clock`: the technician, and the manager (ruling 180). He reads and
clocks for himself — the person of a clock is always the token's user, never
a body or path parameter (rule 7's spirit). **No response carries a price**
(decision 7, check 25): every route answers `app/aftersales/schemas/workshop.py`.

A clock is its own record, so starting and stopping one takes no If-Match:
the order's version does not move (`services/clocks.py`). «Done» and «open
again» change a position and take the order's version as If-Match.

Correcting a clock (KAN-814 part 3; decision 81, check 30): the person his own
stopped clock of today. Like a start, a correction takes no If-Match: it is
serialised under the person's lock and keeps the times it replaced
(`services/clock_corrections.py`). The desk's corrections are `order_clocks.py`.
"""

import uuid
from collections.abc import Callable

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlalchemy.orm import Session

from app.aftersales.models.service_clock import ServiceOrderClock
from app.aftersales.schemas.workshop import (
    ClockCorrection,
    ClockedPersonRead,
    ClockStarted,
    ClockStopped,
    CorrectedClockRead,
    MyDayRead,
    PositionDone,
    PositionDoneRead,
    WorkshopJobCardRead,
    WorkshopJobRead,
)
from app.aftersales.services import (
    clock_corrections,
    clocks,
    technician_day,
    work_ends,
    work_follows,
    workshop_read,
)
from app.core.auth import Principal
from app.core.concurrency import check_version, require_if_match
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import ModuleCode, require_entitlement, require_read, require_write
from app.db import get_db, get_session_factory

router = APIRouter(
    tags=["aftersales"],
    route_class=IdempotentRoute,
    dependencies=[Depends(require_entitlement(ModuleCode.AFTERSALES))],
)

_ROW = "workshop_clock"


def _job(db: Session, principal: Principal, job_id: uuid.UUID) -> WorkshopJobRead:
    return workshop_read.job_read(
        db, tenant_id=principal.tenant_id, group_id=principal.group_id, job_id=job_id, user_id=principal.user_id
    )


@router.get("/technician/today", response_model=MyDayRead)
def get_my_day(principal: Principal = Depends(require_read(_ROW)), db: Session = Depends(get_db)):
    """P1 «Meine Arbeiten» (KAN-814 part 4a): his running clock and his jobs of today — planned
    for his planner person, clocked by him today, or where his clock runs — earliest planned
    first. Every card shows its car's current plate in the caller's group's register, the car in
    the house or not (ADR-361)."""

    day = technician_day.my_day(
        db, tenant_id=principal.tenant_id, group_id=principal.group_id, user_id=principal.user_id
    )
    return MyDayRead(
        running_clock=workshop_read.clock_read(db, day.running) if day.running is not None else None,
        jobs=[technician_day.card_read(card) for card in day.cards],
    )


@router.get("/technician/jobs", response_model=list[WorkshopJobCardRead])
def search_workshop_jobs(
    q: str = Query(default="", max_length=40),
    principal: Principal = Depends(require_read(_ROW)),
    db: Session = Depends(get_db),
):
    """The search (criterion 1): the jobs of the cars in the house — a running stay, an open
    order — whose order number or current plate contains `q` (spaces and case ignored; fewer
    than two letters answer nothing). Each card found carries its car's current plate (ADR-361)."""

    cards = technician_day.search_in_house(
        db, tenant_id=principal.tenant_id, group_id=principal.group_id, user_id=principal.user_id, query=q
    )
    return [technician_day.card_read(card) for card in cards]


@router.get("/technician/jobs/{job_id}", response_model=WorkshopJobRead)
def get_workshop_job(job_id: uuid.UUID, principal: Principal = Depends(require_read(_ROW)), db: Session = Depends(get_db)):
    """P2: a job of the Betrieb without prices — its positions, who works on them, his clocks;
    the car's current plate in the caller's group's register, whether the car is in the house or
    not and whatever the order's state (ADR-361)."""

    return workshop_read.job_read(
        db, tenant_id=principal.tenant_id, group_id=principal.group_id, job_id=job_id,
        user_id=principal.user_id, with_plate=True,
    )


@router.post("/technician/positions/{position_id}/clock", response_model=ClockStarted, status_code=201)
def start_clock(
    position_id: uuid.UUID,
    background: BackgroundTasks,
    principal: Principal = Depends(require_write(_ROW)),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    """Starts his clock on a labour position; his running clock elsewhere stops and is named
    (ruling 28). Refused (409) before the car is received, on a job not accepted or stopped,
    on a done position, on a frozen order (check 26); 422 on a text position. When his clock already runs on this
    position nothing is created and the answer is that clock (`stoppedClock` null) — still
    201: an idempotent route replays one status, never one set per call.

    His first clock of the job that day has the planner follow it (decision 43) after the
    answer is sent: the phone never waits on the planner (KAN-814 part 2c)."""

    outcome = clocks.start(db, tenant_id=principal.tenant_id, position_id=position_id, user_id=principal.user_id)
    answer = ClockStarted(
        job=_job(db, principal, outcome.clock.job_id),
        clock=workshop_read.clock_read(db, outcome.clock),
        stopped_clock=workshop_read.clock_read(db, outcome.stopped) if outcome.stopped is not None else None,
    )
    if outcome.follow_id is not None:
        background.add_task(work_follows.carry_out, session_factory, [outcome.follow_id])
    return answer


@router.post("/technician/clocks/{clock_id}/stop", response_model=ClockStopped)
def stop_clock(clock_id: uuid.UUID, principal: Principal = Depends(require_write(_ROW)), db: Session = Depends(get_db)):
    """Stops his own running clock. Another person's clock is 404."""

    clock = clocks.stop(db, tenant_id=principal.tenant_id, clock_id=clock_id, user_id=principal.user_id)
    return ClockStopped(job=_job(db, principal, clock.job_id), clock=workshop_read.clock_read(db, clock))


def _locked_order_of(db: Session, principal: Principal, position_id: uuid.UUID, if_match: int):
    order = clocks.order_of_position(db, tenant_id=principal.tenant_id, position_id=position_id)
    check_version(order.version, if_match, entity_name="Service order")
    return order


@router.post("/technician/positions/{position_id}/done", response_model=PositionDoneRead)
def mark_position_done(
    position_id: uuid.UUID,
    body: PositionDone,
    background: BackgroundTasks,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_ROW)),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    """«Fertig» (decision 56, check 28): every clock on the position ends; while a colleague is
    clocked on it, 409 `service_order_position_colleague_clocked` naming them until sent
    again with `confirmWhileClocked`. If-Match: the order's version.

    The job's last open labour position done ends the job's work in the planner (decision 85)
    after the answer is sent (KAN-814 part 2d)."""

    order = _locked_order_of(db, principal, position_id, if_match)
    job_id = clocks.job_of_position(db, position_id=position_id)
    outcome = clocks.mark_done(
        db, order=order, position_id=position_id, actor_id=principal.user_id, confirmed=body.confirm_while_clocked
    )
    answer = PositionDoneRead(
        job=_job(db, principal, job_id),
        colleagues_ended=[
            ClockedPersonRead(user_id=c.user_id, label=c.user_label, started_at=c.started_at) for c in outcome.colleagues
        ],
    )
    if outcome.work_end_id is not None:
        background.add_task(work_ends.carry_out, session_factory, [outcome.work_end_id])
    return answer


@router.post("/technician/positions/{position_id}/reopen", response_model=WorkshopJobRead)
def reopen_position(
    position_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_ROW)),
    db: Session = Depends(get_db),
):
    """«Wieder öffnen» (check 29): until the order is ready for billing. If-Match: the order's version."""

    order = _locked_order_of(db, principal, position_id, if_match)
    job_id = clocks.job_of_position(db, position_id=position_id)
    clocks.reopen(db, order=order, position_id=position_id, actor_id=principal.user_id)
    return _job(db, principal, job_id)


def _corrected(db: Session, clock_id: uuid.UUID) -> CorrectedClockRead:
    clock = db.get(ServiceOrderClock, clock_id)
    assert clock is not None
    (read,) = workshop_read.corrected_clock_reads(db, [clock])
    return read


@router.post("/technician/clocks/{clock_id}/corrections", response_model=CorrectedClockRead, status_code=201)
def correct_own_clock(
    clock_id: uuid.UUID,
    body: ClockCorrection,
    principal: Principal = Depends(require_write(_ROW)),
    db: Session = Depends(get_db),
):
    """«Korrigieren» on the phone (check 30): his own stopped clock of today; `reason` when the
    time gets longer. 409 `service_order_clock_another_day`, `…_overlap`, `…_running`,
    `…_before_arrival`, the frozen order; 422 `…_end_before_start`, `…_in_future`,
    `…_reason_required`, `…_unchanged`. Another person's clock is 404."""

    clock_corrections.correct_own(
        db, tenant_id=principal.tenant_id, clock_id=clock_id, user_id=principal.user_id,
        expected_started_at=body.expected_started_at, expected_stopped_at=body.expected_stopped_at,
        started_at=body.started_at, stopped_at=body.stopped_at, reason=body.reason,
    )
    return _corrected(db, clock_id)
