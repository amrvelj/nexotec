"""The due date and its kinds (KAN-1529, AS11-01; build slice 11, sections 3.1 and 3.13; ADR-516).

Every route sits behind the `aftersales` module switch, router-level (404 for everybody without
it, D-A-04), and the Betrieb's read setting for Werkstatt (ADR-348). The Betrieb is the token's
(rule 7): another Betrieb's due date or kind — a sister's too — is «not found» (check 1224).

Rights until AS11-05 cuts the slice's own rows (3.13): a due date is read and worked under
`service_orders` (the desk: the role aftersales writes, the manager everything), the garage's kinds
under `service_packages` (the desk reads, the manager writes) — the rows of the workshop's work and
of its Verwaltung lists.

A due date and a kind carry a `version`: a change is a PATCH with If-Match, an old version 409
(check 1242). Every POST honours an Idempotency-Key (the route class). «Now» is read here, at the
edge, and handed to the rules as a value. A route decides no rule: it calls the services.
"""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.aftersales.models.due_date import FIXED_KINDS, ServiceDueDate, ServiceDueKind
from app.aftersales.schemas.due_date import (
    DueDateCreate,
    DueDateKindRead,
    DueDateList,
    DueDateRead,
    DueDateUpdate,
    DueKindCreate,
    DueKindList,
    DueKindRead,
    DueKindUpdate,
)
from app.aftersales.services import due_dates, due_kinds
from app.core.auth import Principal
from app.core.concurrency import require_if_match
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import (
    ModuleCode,
    ReadModule,
    require_entitlement,
    require_module_read,
    require_read,
    require_write,
)
from app.core.relative_dates import today_in_session_zone
from app.db import get_db

router = APIRouter(
    tags=["aftersales-due-dates"],
    route_class=IdempotentRoute,
    dependencies=[Depends(require_entitlement(ModuleCode.AFTERSALES)), Depends(require_module_read(ReadModule.WORKSHOP))],
)

_DUE_DATES = "service_orders"
_KINDS = "service_packages"


def _kind_read(kind: ServiceDueKind) -> DueKindRead:
    return DueKindRead(
        id=kind.id,
        name=kind.name,
        name_translations=dict(kind.name_translations or {}),
        months=kind.months,
        kilometres=kind.kilometres,
        is_active=kind.is_active,
        version=kind.version,
        updated_at=kind.updated_at,
    )


def _due_read(due: ServiceDueDate, kinds: dict[uuid.UUID, ServiceDueKind]) -> DueDateRead:
    kind = kinds.get(due.own_kind_id) if due.own_kind_id is not None else None
    return DueDateRead(
        id=due.id,
        vehicle_id=due.vehicle_id,
        vehicle_label=due.vehicle_label,
        kind=due.kind,
        own_kind=(
            DueDateKindRead(
                id=kind.id, name=kind.name, name_translations=dict(kind.name_translations or {}),
                is_active=kind.is_active,
            )
            if kind is not None
            else None
        ),
        declined_job_id=due.declined_job_id,
        due_on=due.due_on,
        due_mileage=due.due_mileage,
        note=due.note,
        state=due.state,
        dismissal_reason=due.dismissal_reason,
        closed_at=due.closed_at,
        version=due.version,
        created_at=due.created_at,
        updated_at=due.updated_at,
    )


def _one(db: Session, due: ServiceDueDate) -> DueDateRead:
    return _due_read(due, due_dates.own_kinds_of(db, [due]))


# --- the kinds --------------------------------------------------------------------------------


@router.get("/due-date-kinds", response_model=DueKindList)
def list_due_date_kinds(
    active: bool = Query(default=False, description="Only the kinds offered for a new due date."),
    principal: Principal = Depends(require_read(_KINDS)),
    db: Session = Depends(get_db),
):
    kinds = due_kinds.list_kinds(db, dealership_id=principal.tenant_id, active_only=active)
    return DueKindList(fixed_kinds=list(FIXED_KINDS), items=[_kind_read(kind) for kind in kinds])


@router.post("/due-date-kinds", response_model=DueKindRead, status_code=201)
def create_due_date_kind(
    body: DueKindCreate,
    principal: Principal = Depends(require_write(_KINDS)),
    db: Session = Depends(get_db),
):
    kind = due_kinds.create_kind(
        db,
        dealership_id=principal.tenant_id,
        actor_id=principal.user_id,
        data=due_kinds.KindInput(
            name=body.name, name_translations=body.name_translations, months=body.months,
            kilometres=body.kilometres, is_active=body.is_active,
        ),
    )
    return _kind_read(kind)


@router.get("/due-date-kinds/{kind_id}", response_model=DueKindRead)
def get_due_date_kind(
    kind_id: uuid.UUID,
    principal: Principal = Depends(require_read(_KINDS)),
    db: Session = Depends(get_db),
):
    return _kind_read(due_kinds.get_kind_or_404(db, dealership_id=principal.tenant_id, kind_id=kind_id))


@router.patch("/due-date-kinds/{kind_id}", response_model=DueKindRead)
def change_due_date_kind(
    kind_id: uuid.UUID,
    body: DueKindUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_KINDS)),
    db: Session = Depends(get_db),
):
    sent = body.model_fields_set
    kind = due_kinds.change_kind(
        db,
        dealership_id=principal.tenant_id,
        kind_id=kind_id,
        expected_version=if_match,
        actor_id=principal.user_id,
        data=due_kinds.KindInput(
            **{name: getattr(body, name) for name in ("name", "name_translations", "months", "kilometres", "is_active")
               if name in sent}
        ),
    )
    return _kind_read(kind)


# --- the due dates ----------------------------------------------------------------------------


@router.get("/due-dates", response_model=DueDateList)
def list_due_dates_of_car(
    vehicle_id: uuid.UUID = Query(alias="vehicleId", description="The car whose due dates at this business are read."),
    principal: Principal = Depends(require_read(_DUE_DATES)),
    db: Session = Depends(get_db),
):
    """The car's due dates at the token's Betrieb — open, proposed and closed. A sister Betrieb's
    are not among them (check 1224)."""

    rows = due_dates.due_dates_of_car(db, dealership_id=principal.tenant_id, vehicle_id=vehicle_id)
    kinds = due_dates.own_kinds_of(db, rows)
    return DueDateList(items=[_due_read(row, kinds) for row in rows])


@router.post("/due-dates", response_model=DueDateRead, status_code=201)
def create_due_date(
    body: DueDateCreate,
    principal: Principal = Depends(require_write(_DUE_DATES)),
    db: Session = Depends(get_db),
):
    due = due_dates.create_due_date(
        db,
        dealership_id=principal.tenant_id,
        actor_id=principal.user_id,
        data=due_dates.DueDateInput(
            vehicle_id=body.vehicle_id, kind=body.kind, own_kind_id=body.own_kind_id, due_on=body.due_on,
            due_mileage=body.due_mileage, note=body.note,
        ),
        today=today_in_session_zone()[0],
    )
    return _one(db, due)


@router.get("/due-dates/{due_date_id}", response_model=DueDateRead)
def get_due_date(
    due_date_id: uuid.UUID,
    principal: Principal = Depends(require_read(_DUE_DATES)),
    db: Session = Depends(get_db),
):
    return _one(db, due_dates.get_due_date_or_404(db, dealership_id=principal.tenant_id, due_date_id=due_date_id))


@router.patch("/due-dates/{due_date_id}", response_model=DueDateRead)
def change_due_date(
    due_date_id: uuid.UUID,
    body: DueDateUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_DUE_DATES)),
    db: Session = Depends(get_db),
):
    sent = body.model_fields_set
    due = due_dates.change_due_date(
        db,
        dealership_id=principal.tenant_id,
        due_date_id=due_date_id,
        expected_version=if_match,
        actor_id=principal.user_id,
        change=due_dates.DueDateChange(
            **{name: getattr(body, name) for name in ("due_on", "due_mileage", "note") if name in sent}
        ),
    )
    return _one(db, due)
