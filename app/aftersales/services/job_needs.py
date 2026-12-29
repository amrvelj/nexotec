"""What a job needs and its hours to plan (KAN-1389, AS6-01; build slice 6, section 3.1; checks
601 to 605; rulings 31, 279, 401; ADR-517).

| What happens | The job's needs |
| --- | --- |
| A package is put onto the job (or onto the order as a job of its own) | A copy of the package's, `needs_source` «package» — the job's own merged with them when it had some (`work_needs.merged`). A later change of the package changes no job (check 601) |
| The advisor changes them on the job | As sent, «typed»; the package is unchanged (check 602) |
| The advisor picks a kind of work (ruling 31) | A copy of the kind's, «work_kind», and the kind's name (check 603) |
| Nothing of these | None: «Anforderungen unbekannt» (`JobNeedsState.UNKNOWN`) |

A package without needs gives the job known needs, none of them: «keine besonderen Anforderungen»
(ruling 401). **The hours to plan** (`hours_to_plan`): the hours the advisor typed, else the job's
labour time as sold, else one step of the planner's grid (O6 at the order's location), said so
(check 605).

Every change is a change of the order (ADR-224): its If-Match, its version, one history row
`service_order_job_changed` with the job's needs before and after. A frozen order and a stopped job
refuse, as a rename does. The needs travel to the planner with a booking (P-1, AS6-04); this
ticket keeps them on the job. The caller (the API) checks role, Betrieb and module; writes commit.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from decimal import Decimal
from fractions import Fraction
from typing import Any

from sqlalchemy.orm import Session

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderJob, ServiceOrderPosition
from app.aftersales.models.service_package import ServicePackage
from app.aftersales.models.work_needs import (
    JobNeedsSource,
    ServiceOrderJobQualification,
    ServicePackageQualification,
)
from app.aftersales.services import answers, order_money, work_kinds, work_needs
from app.aftersales.services.service_order import record_order_change, refuse_frozen
from app.aftersales.services.work_needs import NeedSet, NeedsInput
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.planning.public import grid_minutes_or_none

ORDER_ENTITY_TYPE = "service_order"
_HOURS = Decimal("0.0001")


def needs_of_jobs(db: Session, jobs: list[ServiceOrderJob]) -> dict[uuid.UUID, NeedSet]:
    """Each job's needs, one read for all; none for a job nobody gave needs (it holds no row)."""

    given = [job.id for job in jobs if job.needs_source is not None]
    rows = work_needs.qualification_rows(
        db, ServiceOrderJobQualification, ServiceOrderJobQualification.job_id, given
    )
    return {job.id: work_needs.stored(job, rows.get(job.id, [])) for job in jobs}


def package_needs(db: Session, package: ServicePackage) -> NeedSet:
    rows = work_needs.qualification_rows(
        db, ServicePackageQualification, ServicePackageQualification.package_id, [package.id]
    )
    return work_needs.stored(package, rows[package.id])


def _snapshot(job: ServiceOrderJob, needs: NeedSet) -> dict[str, Any]:
    return {
        "jobId": str(job.id),
        "name": job.name,
        **work_needs.snapshot(needs),
        "needsSource": job.needs_source.value if job.needs_source else None,
        "workKindId": str(job.work_kind_id) if job.work_kind_id else None,
        "workKind": job.work_kind_label,
        "hoursToPlan": str(job.hours_to_plan) if job.hours_to_plan is not None else None,
    }


def _write(db: Session, job: ServiceOrderJob, needs: NeedSet, actor_id: uuid.UUID | None) -> None:
    work_needs.write(
        db, owner=job, tenant_id=job.tenant_id, needs=needs, model=ServiceOrderJobQualification,
        owner_column=ServiceOrderJobQualification.job_id, actor_id=actor_id, now=utcnow(),
    )


def take_package_needs(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, package: ServicePackage, actor_id: uuid.UUID
) -> None:
    """Check 601: the job takes the package's needs as a copy — merged with its own when it had
    some — in the caller's transaction. It moves no version: the package's copy that brought them
    is the order's one change; the history gets its own row when what the job needs changed."""

    before_needs = needs_of_jobs(db, [job])[job.id]
    before = _snapshot(job, before_needs)
    incoming = package_needs(db, package)
    needs = work_needs.merged(before_needs, incoming) if job.needs_source is not None else incoming
    _write(db, job, needs, actor_id)
    job.needs_source = job.needs_source or JobNeedsSource.PACKAGE
    job.updated_by = actor_id
    after = _snapshot(job, needs)
    # A history row when what the job needs changed; the package's lines name the package anyway.
    if work_needs.snapshot(needs) != work_needs.snapshot(before_needs):
        record_audit_event(
            db, entity_type=ORDER_ENTITY_TYPE, entity_id=order.id, tenant_id=order.tenant_id,
            action="service_order_job_changed", actor_id=actor_id, before=before,
            after={**after, "servicePackageName": package.name},
        )


def _change(db: Session, *, order: ServiceOrder, job: ServiceOrderJob, actor_id: uuid.UUID, apply) -> None:
    refuse_frozen(order)
    answers.refuse_stopped(job)
    current = needs_of_jobs(db, [job])[job.id]
    before = _snapshot(job, current)
    needs = apply(current)
    _write(db, job, needs, actor_id)
    job.updated_by = actor_id
    after = _snapshot(job, needs)
    if after != before:
        record_order_change(
            db, order, action="service_order_job_changed", actor_id=actor_id, before=before, after=after
        )
    db.commit()


def set_needs(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, data: NeedsInput, actor_id: uuid.UUID
) -> None:
    """Check 602: the advisor's needs replace the job's; the package they came from is unchanged."""

    needs = work_needs.resolve(db, dealership_id=order.tenant_id, data=data)

    def apply(_current: NeedSet) -> NeedSet:
        job.needs_source = JobNeedsSource.TYPED
        return needs

    _change(db, order=order, job=job, actor_id=actor_id, apply=apply)


def pick_work_kind(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, work_kind_id: uuid.UUID, actor_id: uuid.UUID
) -> None:
    """Check 603 (ruling 31): the kind of work picked; the job takes its needs as a copy."""

    kind = work_kinds.get_work_kind_or_404(db, dealership_id=order.tenant_id, work_kind_id=work_kind_id)
    needs = work_kinds.needs_of(db, kind)

    def apply(_current: NeedSet) -> NeedSet:
        job.needs_source = JobNeedsSource.WORK_KIND
        job.work_kind_id, job.work_kind_label = kind.id, kind.name
        return needs

    _change(db, order=order, job=job, actor_id=actor_id, apply=apply)


def set_hours_to_plan(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, hours: Decimal | None, actor_id: uuid.UUID
) -> None:
    """Check 605: the hours to plan typed on the job (ruling 279), or cleared."""

    def apply(current: NeedSet) -> NeedSet:
        job.hours_to_plan = hours
        return current

    _change(db, order=order, job=job, actor_id=actor_id, apply=apply)


# --- the reads ----------------------------------------------------------------------------------


def hours_to_plan(
    job: ServiceOrderJob, positions: list[ServiceOrderPosition], *, grid_minutes: Callable[[], int | None]
) -> tuple[Decimal | None, str | None]:
    """Section 3.1, check 605: (hours, source) — typed, else sold, else one step of the grid.
    `grid_minutes` is asked only for a job with neither (O6 is read once per order, if at all)."""

    if job.hours_to_plan is not None:
        return job.hours_to_plan.quantize(_HOURS), "typed"
    sold = [h for p in positions if p.job_id == job.id for h in [order_money.position_hours(p)] if h is not None]
    total = sum(sold, Fraction(0))
    if total > 0:
        shown = order_money.shown_hours(total)
        assert shown is not None
        return shown, "sold"
    step = grid_minutes()
    if step is None:
        return None, None
    return (Decimal(step) / Decimal(60)).quantize(_HOURS), "grid_step"


def order_grid_minutes(db: Session, order: ServiceOrder) -> Callable[[], int | None]:
    """O6 at the order's location (the grid a booking of its work would be on), read when first asked."""

    read: list[int | None] = []

    def minutes() -> int | None:
        if not read:
            read.append(grid_minutes_or_none(db, dealership_id=order.tenant_id, location_id=order.location_id))
        return read[0]

    return minutes


def needs_state(job: ServiceOrderJob, needs: NeedSet) -> str:
    if job.needs_source is None:
        return "unknown"
    return "none" if needs.is_empty else "named"
