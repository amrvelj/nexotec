"""The quality check at the desk (KAN-815, AS1-12; build slice 1, section 3.6,
D10; ruling 43, decisions 50, 58, 84; checks 32 to 34).

| What happens | When | Result | Refused when |
| --- | --- | --- | --- |
| Check, passed | A position needs the check and all work is done | Checked; kept with who, when and the remark | The checker has clocked on this order and gives no reason (ruling 43; with a reason it is a «Selbstkontrolle», ruling 227) |
| Check, not passed, with a note (required) | The same | Back in work; «Kontrolle nicht bestanden»; the people who worked on it see the note (decision 58) | The same |

A further check is refused while a pass still holds (KAN-880; Anto, 2026-12-01, option B,
`service_order_check_passed_holds`): a finding after a pass is put right by opening the position
again, after which the pass no longer holds.

Without «check needed» the car counts as checked as soon as all work is done
(decision 50, check 32) — nothing to record here; `workshop_status` works it
out. A check is its own record, `service_order_quality_check`, append-only:
every check is kept and a later pass never replaces an earlier fail (check
34). «Checked» is never stored: the workshop status reads the latest check
that still holds (`workshop_status.current_check`) and «Kontrolle nicht
bestanden» is a fail still open: the latest check failed and work it judged
still carries «Prüfung nötig» (`workshop_status.fail_positions`,
`ServiceOrder.quality_check_failed`; KAN-891).

**Who may check** is answered from the clocks, never from a role (ruling 43,
check 33): anybody with a clock entry on the order, running or stopped, checks
it only as a «Selbstkontrolle», with a reason (ruling 227, KAN-1103) — kept on
the check and named in the history; without a reason he is refused. The route
is the desk's (`service_orders`): the role aftersales and the manager.

A check is a decision on the order: it takes the order's If-Match, moves its
version and writes its history row. A fail states
`aftersales.service_order_quality_check.failed` in the same transaction,
naming everyone who clocked on the order; platform tells them, with the note
(decision 58; ADR-172 — Aftersales never calls `notify`).
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.service_clock import ServiceOrderClock
from app.aftersales.models.service_order import (
    PositionState,
    ServiceOrder,
    ServiceOrderQualityCheck,
)
from app.aftersales.services import workshop_status
from app.aftersales.services.service_order import OPEN_STATES, PRODUCER, record_order_change, refuse_frozen
from app.core.base import utcnow
from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.outbox import OutboxEvent, publish
from app.platform.public import get_active_user_acting_in

# Decision 58: a failed check — the people who worked on the order are told, with the note.
ZURICH = ZoneInfo("Europe/Zurich")
FAILED_EVENT = "aftersales.service_order_quality_check.failed"
CHECK_ENTITY_TYPE = "service_order_quality_check"


def checks_of(db: Session, order_id: uuid.UUID) -> list[ServiceOrderQualityCheck]:
    """Every check of the order, newest first (D10's list; check 34)."""

    return list(
        db.scalars(
            select(ServiceOrderQualityCheck)
            .where(ServiceOrderQualityCheck.service_order_id == order_id)
            .order_by(ServiceOrderQualityCheck.checked_at.desc(), ServiceOrderQualityCheck.id.desc())
        )
    )


def people_who_clocked(db: Session, order: ServiceOrder) -> list[uuid.UUID]:
    """Everyone with a clock entry on the order, running or stopped, first clock first."""

    rows = db.scalars(
        select(ServiceOrderClock.user_id)
        .where(ServiceOrderClock.tenant_id == order.tenant_id, ServiceOrderClock.service_order_id == order.id)
        .order_by(ServiceOrderClock.started_at, ServiceOrderClock.id)
    )
    return list(dict.fromkeys(rows))


def jobs_of_people(
    db: Session, order: ServiceOrder, *, judged: frozenset[uuid.UUID] = frozenset()
) -> dict[uuid.UUID, uuid.UUID]:
    """For each person who clocked on the order, the job his notice opens on the phone (P2,
    `/workshop/jobs/{jobId}`; KAN-814 part 4b): the job of his latest clock on a job the check
    judged (KAN-888: where the note's work is, and where P2 shows the note), else of his latest
    clock on the order. Every person of `people_who_clocked` has one."""

    latest: dict[uuid.UUID, uuid.UUID] = {}
    latest_judged: dict[uuid.UUID, uuid.UUID] = {}
    for user_id, job_id in db.execute(
        select(ServiceOrderClock.user_id, ServiceOrderClock.job_id)
        .where(ServiceOrderClock.tenant_id == order.tenant_id, ServiceOrderClock.service_order_id == order.id)
        .order_by(ServiceOrderClock.started_at, ServiceOrderClock.id)
    ):
        latest[user_id] = job_id
        if job_id in judged:
            latest_judged[user_id] = job_id
    return {**latest, **latest_judged}


def _checker_label(db: Session, *, tenant_id: uuid.UUID, user_id: uuid.UUID) -> str:
    person = get_active_user_acting_in(db, dealership_id=tenant_id, user_id=user_id)
    if person is None:
        raise ConflictError(
            "You do not work in this business, so you cannot check work here.",
            details={"reason": "service_order_checker_not_acting"},
        )
    return person.label


def _note(passed: bool, note: str | None) -> str | None:
    text = (note or "").strip() or None
    if not passed and text is None:
        raise UnprocessableEntityError(
            "Say what was not right: a failed check needs a note.",
            details={"reason": "service_order_check_note_required", "field": "note"},
        )
    return text


WORK_NOT_DONE = "service_order_check_work_not_done"
# Ruling 43 as amended by ruling 227: somebody who clocked on the order checks it only with a reason.
CHECKER_CLOCKED = "service_order_checker_clocked"
NOT_NEEDED = "service_order_check_not_needed"
# KAN-880 (Anto, 2026-12-01, option B): no further check while a pass holds.
PASSED_HOLDS = "service_order_check_passed_holds"


def _work_refusal(inputs: workshop_status.StatusInputs) -> str | None:
    """Section 3.6: a check is offered when a position needs it and all work is done — read off
    the workshop status' own inputs (`workshop_status.inputs_for`: the counted labour, the running
    clock, the check that still holds, the labour to check), so the status and the offer never
    disagree and the order's read asks nothing twice (KAN-1039)."""

    # The counted labour is all done (`workshop_status.counted_labour_of`) …
    if not inputs.labour_count or inputs.labour_done != inputs.labour_count:
        return WORK_NOT_DONE
    # «All work is done» (section 3.6): not while a clock runs on the order (a job that waits
    # for the answer again may still be worked on, check 6).
    if inputs.clock_running:
        return WORK_NOT_DONE
    # A failed check that still holds put the car back in work (section 3.6): the next check
    # waits until work was done on it again (a position opened and done once more, a clock) or
    # the customer stopped or declined a job the check judged (`judged_job_ids`;
    # `workshop_status.current_check`).
    if inputs.check_failed:
        return WORK_NOT_DONE
    # A pass that still holds is not checked again (KAN-880, Anto, option B): a finding after it is
    # put right by opening the position again — once the work is done again the pass no longer
    # holds and a new check (which can fail, with its note) is offered.
    if inputs.check_passed:
        return PASSED_HOLDS
    # No labour of `workshop_status.labour_to_check_of` needs the check.
    if not inputs.check_needed:
        return NOT_NEEDED
    return None


def refusal(
    db: Session,
    order: ServiceOrder,
    *,
    inputs: workshop_status.StatusInputs | None = None,
    rows: workshop_status.OrderRows | None = None,
) -> str | None:
    """Why D10 offers no check now, or None (the order's read; the clocked checker is
    judged by the POST, check 33). `inputs`: the workshop status' inputs when the caller has
    worked them out (`workshop_status.refresh_with`); else worked out here, from `rows` when
    the caller has read them (KAN-1039)."""

    if order.state not in OPEN_STATES:
        return "service_order_frozen"
    if inputs is None:
        if rows is None:
            rows = workshop_status.read_rows(db, order)
        labour = workshop_status.counted_labour_of(rows.jobs, rows.positions)
        if not labour or any(p.state is not PositionState.DONE for p in labour):
            # The work is not done: the clocks and the check are not asked (the order's read).
            return WORK_NOT_DONE
        inputs = workshop_status.inputs_for(db, order, rows=rows)
    return _work_refusal(inputs)


def record_check(
    db: Session,
    *,
    order: ServiceOrder,
    actor_id: uuid.UUID,
    passed: bool,
    note: str | None,
    self_check_reason: str | None = None,
) -> ServiceOrderQualityCheck:
    """D10: the check, passed or not. The caller holds the order's row (If-Match checked).
    Somebody who clocked on the order checks it only with `self_check_reason` («Selbstkontrolle»,
    ruling 227); anybody else's reason is not kept. Commits."""

    refuse_frozen(order)
    refused = _work_refusal(workshop_status.inputs_for(db, order))
    if refused == WORK_NOT_DONE:
        raise ConflictError(
            "The work on this order is not done yet, so it cannot be checked.", details={"reason": WORK_NOT_DONE}
        )
    if refused == NOT_NEEDED:
        raise ConflictError("No position of this order needs a quality check.", details={"reason": NOT_NEEDED})
    if refused == PASSED_HOLDS:
        raise ConflictError(
            "This order passed its quality check; it is checked again once work on it is done again.",
            details={"reason": PASSED_HOLDS},
        )
    people = people_who_clocked(db, order)
    self_check = actor_id in people
    reason = (self_check_reason or "").strip() or None
    if self_check and reason is None:
        # Ruling 227: the person who worked on the order checks it only with a reason.
        raise ConflictError(
            "You worked on this order: somebody else checks it, or you give a reason and it is kept as a self-check.",
            details={"reason": CHECKER_CLOCKED},
        )
    text = _note(passed, note)
    check = ServiceOrderQualityCheck(
        tenant_id=order.tenant_id,
        service_order_id=order.id,
        passed=passed,
        note=text,
        checked_by=actor_id,
        checked_by_label=_checker_label(db, tenant_id=order.tenant_id, user_id=actor_id),
        checked_at=utcnow(),
        self_check=self_check,
        # A reason given by somebody who did not clock is not kept: his check is not a self-check.
        self_check_reason=reason if self_check else None,
        judged_job_ids=sorted(
            {str(p.job_id) for p in workshop_status.labour_to_check(db, order, workshop_status.counted_labour(db, order))}
        ),
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(check)
    db.flush()
    record_order_change(
        db,
        order,
        action="service_order_quality_checked",
        actor_id=actor_id,
        after={
            "qualityCheckId": str(check.id),
            "passed": passed,
            "note": text,
            **({"selfCheck": True, "selfCheckReason": check.self_check_reason} if self_check else {}),
        },
    )
    if not passed:
        judged = frozenset(uuid.UUID(job_id) for job_id in check.judged_job_ids)
        _publish_failed(db, order=order, check=check, people=people, jobs=jobs_of_people(db, order, judged=judged))
    db.commit()
    return check


def _publish_failed(
    db: Session,
    *,
    order: ServiceOrder,
    check: ServiceOrderQualityCheck,
    people: list[uuid.UUID],
    jobs: dict[uuid.UUID, uuid.UUID],
) -> None:
    """Decision 58: a fail is a fact about the order, stated in the check's own transaction;
    platform tells each person in `people` (everyone who clocked on the order) with the
    note (`assignment.workshop_quality_check_failed`, ADR-172)."""

    publish(
        db,
        OutboxEvent(
            event_type=FAILED_EVENT,
            tenant_id=order.tenant_id,
            producer=PRODUCER,
            # The check is the entity of this fact (ADR-202: one payload shape per entity).
            aggregate_type=CHECK_ENTITY_TYPE,
            aggregate_id=check.id,
            payload={
                "serviceOrderId": str(order.id),
                "orderNumber": order.order_number,
                "qualityCheckId": str(check.id),
                "note": check.note,
                "checkedBy": str(check.checked_by),
                "checkedByLabel": check.checked_by_label,
                "checkedAt": check.checked_at.isoformat(),
                "people": [str(person) for person in people],
                # Per person, the job his notice opens on the phone (KAN-814 part 4b; a judged
                # job first, KAN-888), the screen a technician-only user can open. Every person
                # has one — both come from the order's clocks — and platform's consumer reads
                # `jobs[person]` for each of `people` (KAN-888: both sides agree, no filter).
                "jobs": {str(person): str(jobs[person]) for person in people},
            },
        ),
    )


def reader_clocked(db: Session, order: ServiceOrder, reader_id: uuid.UUID | None) -> bool:
    """Whether the reader has a clock entry on the order: his check would be a «Selbstkontrolle»
    and D10 asks him for the reason (ruling 227, KAN-1103)."""

    if reader_id is None:
        return False
    return (
        db.scalar(
            select(ServiceOrderClock.id)
            .where(
                ServiceOrderClock.tenant_id == order.tenant_id,
                ServiceOrderClock.service_order_id == order.id,
                ServiceOrderClock.user_id == reader_id,
            )
            .limit(1)
        )
        is not None
    )


@dataclass(frozen=True)
class SelfCheckOfDay:
    """One «Selbstkontrolle» as plain values (ADR-162): the order, who, when, passed or not, why."""

    quality_check_id: uuid.UUID
    service_order_id: uuid.UUID
    order_number: str
    passed: bool
    reason: str
    note: str | None
    checked_by: uuid.UUID
    checked_by_label: str
    checked_at: dt.datetime


def self_checks_of_day(db: Session, *, dealership_id: uuid.UUID, day: dt.date) -> list[SelfCheckOfDay]:
    """The self-checks of one Zurich day in the Betrieb, oldest first — what the Geschäftsführer's
    daily view («Tagesuebersicht») reads (ruling 227, KAN-1103 criterion 5). A query over the
    checks, not a fact: the check is already recorded with everything the view shows (ADR-346).
    A SELECT only."""

    start = dt.datetime.combine(day, dt.time.min, tzinfo=ZURICH)
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time.min, tzinfo=ZURICH)
    rows = db.execute(
        select(ServiceOrderQualityCheck, ServiceOrder.order_number)
        .join(ServiceOrder, ServiceOrder.id == ServiceOrderQualityCheck.service_order_id)
        .where(
            ServiceOrderQualityCheck.tenant_id == dealership_id,
            ServiceOrderQualityCheck.self_check.is_(True),
            ServiceOrderQualityCheck.checked_at >= start.astimezone(dt.UTC),
            ServiceOrderQualityCheck.checked_at < end.astimezone(dt.UTC),
        )
        .order_by(ServiceOrderQualityCheck.checked_at, ServiceOrderQualityCheck.id)
    )
    return [
        SelfCheckOfDay(
            quality_check_id=check.id,
            service_order_id=check.service_order_id,
            order_number=order_number,
            passed=check.passed,
            reason=check.self_check_reason or "",
            note=check.note,
            checked_by=check.checked_by,
            checked_by_label=check.checked_by_label,
            checked_at=check.checked_at,
        )
        for check, order_number in rows
    ]
