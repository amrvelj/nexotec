"""What each role may read — Dealer Administration, per role and module, «darf lesen» and «mit
Preisen» (KAN-872, ADR-348), the API of the screen «Leserechte».

Nested under /dealerships/{dealership_id}: tenant from the token (`require_tenant_match`,
404-not-403 on another Betrieb's path id; the platform tenant 404s). The dealer manager reads and
sets it — the matrix row «Dealership users» (manager only, platform staff pass), since what a
role may read is the administration of the Betrieb's people; every user learns his own from the
session (`readableModules`).

The write is a PUT of one cell's state: idempotent, the same state twice changes nothing, so it
needs no If-Match (there is no version to race on — the contact-group switch's reasoning). Only
the modules and roles that take a cell are valid path values: Kontakte and Fahrzeuge are always
readable, platform staff pass every gate.
"""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import AccessRole, Principal
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import ReadModule, require_read, require_write
from app.core.tenancy import require_tenant_match
from app.db import get_db
from app.platform.organisation.schemas.role_read_access import (
    ReadAccessCellRead,
    ReadAccessCellWrite,
    ReadAccessRead,
    SettableReadModule,
    SettableReadRole,
)
from app.platform.organisation.services import role_read_access as service
from app.platform.organisation.services.dealership import get_dealer_dealership_or_404

router = APIRouter(tags=["read-access"], route_class=IdempotentRoute)

_ROW = "dealership_users"


def _read(cell: service.ReadAccessCell) -> ReadAccessCellRead:
    return ReadAccessCellRead(
        role=cell.role,
        module=cell.module,
        may_read=cell.setting.may_read,
        with_prices=cell.setting.with_prices,
        is_default=cell.is_default,
        is_partial=cell.is_partial,
        always_readable=cell.always_readable,
        is_fixed=cell.is_fixed,
        without_prices_available=service.takes_without_prices(cell.role, cell.module),
    )


@router.get("/dealerships/{dealership_id}/read-access", response_model=ReadAccessRead)
def get_read_access(
    dealership_id: uuid.UUID,
    principal: Principal = Depends(require_read(_ROW)),
    db: Session = Depends(get_db),
):
    require_tenant_match(dealership_id, principal)
    get_dealer_dealership_or_404(db, dealership_id)
    return ReadAccessRead(items=[_read(cell) for cell in service.list_cells(db, dealership_id)])


@router.put("/dealerships/{dealership_id}/read-access/{role}/{module}", response_model=ReadAccessCellRead)
def set_read_access(
    dealership_id: uuid.UUID,
    role: SettableReadRole,
    module: SettableReadModule,
    body: ReadAccessCellWrite,
    principal: Principal = Depends(require_write(_ROW)),
    db: Session = Depends(get_db),
):
    require_tenant_match(dealership_id, principal)
    get_dealer_dealership_or_404(db, dealership_id)
    cell, _changed = service.set_cell(
        db,
        dealership_id=dealership_id,
        role=AccessRole(role.value),
        module=ReadModule(module.value),
        may_read=body.may_read,
        with_prices=body.with_prices,
        actor_id=principal.user_id,
    )
    return _read(cell)


@router.delete("/dealerships/{dealership_id}/read-access/{role}/{module}", response_model=ReadAccessCellRead)
def reset_read_access(
    dealership_id: uuid.UUID,
    role: SettableReadRole,
    module: SettableReadModule,
    principal: Principal = Depends(require_write(_ROW)),
    db: Session = Depends(get_db),
):
    """Back to the default: the stored cell goes and the matrix decides again (200 with the cell)."""

    require_tenant_match(dealership_id, principal)
    get_dealer_dealership_or_404(db, dealership_id)
    cell, _changed = service.reset_cell(
        db,
        dealership_id=dealership_id,
        role=AccessRole(role.value),
        module=ReadModule(module.value),
        actor_id=principal.user_id,
    )
    return _read(cell)
