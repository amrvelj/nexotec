"""The desk's view of an order's clocks and its corrections (KAN-814 part 3; D3 «Arbeit &
Zeit», D21; decision 81, checks 31 and 42). Behind the `aftersales` module switch and the
matrix row `service_orders` — the role `aftersales` and the manager; a technician-only
user is refused (check 42: he corrects only his own clock, on his phone, `workshop.py`).
No price in these responses: they are the phone's clock schemas with their corrections.
A correction takes no If-Match: a clock is its own unversioned record, serialised under
the person's lock, and each correction keeps the times it replaced
(`services/clock_corrections.py`); the order's version does not move.
"""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.aftersales.models.service_clock import ServiceOrderClock
from app.aftersales.schemas.workshop import ClockAdded, ClockCorrection, OrderClockRead
from app.aftersales.services import clock_corrections, workshop_read
from app.aftersales.services.service_order import get_order_or_404
from app.core.auth import Principal
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import (
    ModuleCode,
    ReadModule,
    require_entitlement,
    require_module_read,
    require_read,
    require_write,
)
from app.db import get_db

router = APIRouter(
    tags=["aftersales"],
    route_class=IdempotentRoute,
    dependencies=[Depends(require_entitlement(ModuleCode.AFTERSALES)), Depends(require_module_read(ReadModule.WORKSHOP))],
)

# The desk's row (D3, D21): the role `aftersales` and the manager.
_DESK = "service_orders"


def _corrected(db: Session, clock_id: uuid.UUID) -> OrderClockRead:
    clock = db.get(ServiceOrderClock, clock_id)
    assert clock is not None
    (read,) = workshop_read.order_clock_reads(db, [clock])
    return read


@router.get("/service-orders/{order_id}/clocks", response_model=list[OrderClockRead])
def list_order_clocks(
    order_id: uuid.UUID,
    principal: Principal = Depends(require_read(_DESK)),
    db: Session = Depends(get_db),
):
    """D3 «Arbeit & Zeit»: every clock of the order, oldest first, each with its corrections
    (check 31: the old value, the name and the time stay)."""

    get_order_or_404(db, tenant_id=principal.tenant_id, order_id=order_id)
    return workshop_read.order_clocks(db, tenant_id=principal.tenant_id, order_id=order_id)


@router.post(
    "/service-orders/{order_id}/clocks/{clock_id}/corrections", response_model=OrderClockRead, status_code=201
)
def correct_clock_at_desk(
    order_id: uuid.UUID,
    clock_id: uuid.UUID,
    body: ClockCorrection,
    principal: Principal = Depends(require_write(_DESK)),
    db: Session = Depends(get_db),
):
    """D21 (check 31): the desk corrects any stopped clock of the order, always with a
    `reason`. The same refusals as on the phone but «another day»."""

    clock_corrections.correct_at_desk(
        db, tenant_id=principal.tenant_id, order_id=order_id, clock_id=clock_id, actor_id=principal.user_id,
        expected_started_at=body.expected_started_at, expected_stopped_at=body.expected_stopped_at,
        started_at=body.started_at, stopped_at=body.stopped_at, reason=body.reason,
    )
    return _corrected(db, clock_id)


@router.post("/service-orders/{order_id}/clocks", response_model=OrderClockRead, status_code=201)
def add_clock_at_desk(
    order_id: uuid.UUID,
    body: ClockAdded,
    principal: Principal = Depends(require_write(_DESK)),
    db: Session = Depends(get_db),
):
    """«Zeit nachtragen» (KAN-1005; ruling 211, check 51): the desk adds worked time for a
    technician who did not clock — a stopped clock for him on a labour position of the order,
    always with a `reason`. The refusals of a correction hold (409 `service_order_clock_overlap`,
    `…_before_arrival`, the order frozen; 422 `…_in_future`, `…_end_before_start`,
    `…_reason_required`); he is told. No If-Match: like a correction, the order's version does
    not move."""

    get_order_or_404(db, tenant_id=principal.tenant_id, order_id=order_id)
    clock = clock_corrections.add_at_desk(
        db, tenant_id=principal.tenant_id, order_id=order_id, position_id=body.position_id,
        technician_id=body.user_id, actor_id=principal.user_id, started_at=body.started_at,
        stopped_at=body.stopped_at, reason=body.reason,
    )
    return _corrected(db, clock.id)
