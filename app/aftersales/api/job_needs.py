"""What a job needs, on the workshop order (KAN-1389, AS6-01; build slice 6, section 3.1; checks 602,
603, 605; ADR-517).

Three changes of a job, each a PUT with the order's If-Match (the order is the aggregate,
ADR-224), answering the whole order: the needs the advisor sets (`…/needs`), the kind of work he
picks (`…/work-kind`, ruling 31) and the hours to plan he types (`…/hours-to-plan`, ruling 279).
The order's gates as the order's own routes: the `aftersales` module switch, the Werkstatt read
setting, the matrix row `service_orders` (aftersales writes, the manager does everything); the
tenant is the token's, another Betrieb's order or kind of work is 404. A route decides no rule.
"""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.aftersales.api.service_packages import needs_input
from app.aftersales.schemas.service_order import ServiceOrderRead
from app.aftersales.schemas.work_needs import JobHoursToPlanWrite, JobWorkKindPick, NeedsWrite
from app.aftersales.services import job_needs, order_read, positions
from app.aftersales.services import service_order as service
from app.core.auth import Principal
from app.core.concurrency import check_version, require_if_match
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import (
    ModuleCode,
    ReadModule,
    may_read,
    read_settings_of,
    require_entitlement,
    require_module_read,
    require_write,
)
from app.db import get_db

router = APIRouter(
    tags=["aftersales"],
    route_class=IdempotentRoute,
    dependencies=[Depends(require_entitlement(ModuleCode.AFTERSALES)), Depends(require_module_read(ReadModule.WORKSHOP))],
)

_JOB = "/service-orders/{order_id}/jobs/{job_id}"
_WRITE = require_write("service_orders")


def _locked(db: Session, principal: Principal, order_id: uuid.UUID, job_id: uuid.UUID, if_match: int):
    order = service.get_order_or_404(db, tenant_id=principal.tenant_id, order_id=order_id, lock=True)
    check_version(order.version, if_match, entity_name="Service order")
    return order, positions.get_job_or_404(db, order=order, job_id=job_id)


def _read(db: Session, principal: Principal, order_id: uuid.UUID) -> ServiceOrderRead:
    """The order as its own routes answer it (an article line's cost as the reader may see it)."""

    order = service.get_order_or_404(db, tenant_id=principal.tenant_id, order_id=order_id)
    sees_cost = may_read(
        "parts_purchase_prices", roles=principal.roles, is_dealer_manager=principal.is_dealer_manager,
        settings=read_settings_of(db, principal),
    )
    return order_read.order_read(
        db, order=order, group_id=principal.group_id, reader_id=principal.user_id, sees_cost=sees_cost
    )


@router.put(_JOB + "/needs", response_model=ServiceOrderRead)
def set_job_needs(
    order_id: uuid.UUID,
    job_id: uuid.UUID,
    body: NeedsWrite,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """Check 602: the advisor's needs replace the job's; the package they came from is unchanged."""

    order, job = _locked(db, principal, order_id, job_id, if_match)
    job_needs.set_needs(db, order=order, job=job, data=needs_input(body), actor_id=principal.user_id)
    return _read(db, principal, order_id)


@router.put(_JOB + "/work-kind", response_model=ServiceOrderRead)
def pick_job_work_kind(
    order_id: uuid.UUID,
    job_id: uuid.UUID,
    body: JobWorkKindPick,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """Check 603 (ruling 31): the job takes the needs of the kind of work picked, as a copy."""

    order, job = _locked(db, principal, order_id, job_id, if_match)
    job_needs.pick_work_kind(db, order=order, job=job, work_kind_id=body.work_kind_id, actor_id=principal.user_id)
    return _read(db, principal, order_id)


@router.put(_JOB + "/hours-to-plan", response_model=ServiceOrderRead)
def set_job_hours_to_plan(
    order_id: uuid.UUID,
    job_id: uuid.UUID,
    body: JobHoursToPlanWrite,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """Check 605 (ruling 279): the hours to plan typed on the job; null clears them."""

    order, job = _locked(db, principal, order_id, job_id, if_match)
    job_needs.set_hours_to_plan(db, order=order, job=job, hours=body.hours, actor_id=principal.user_id)
    return _read(db, principal, order_id)
