"""Suppliers as Parts sees them (KAN-963; slice 2, section 3.2; T14, T15).

A supplier is a business contact holding the role «supplier» (decision 113, ruling 199):
Contact owns who that is, Parts keeps what only the parts store needs. A supplier is
addressed by the **contact's id** — Parts' own row comes into being with the first save.

Every route sits behind the router-level `aftersales` gate and no other (ADR-258: suppliers
belong to every Betrieb with Aftersales, section 3.19's left column), is the Betrieb's own
(tenant match; the platform tenant 404) and depends on the matrix row `parts_articles`: the
desk, the parts store and the auditor read, the role parts and the manager write (ruling 204).
The group comes from the token (rule 7), never from the path.

The one mutation is a PATCH with If-Match — the row's version, or 0 while there is none.
"""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.concurrency import require_if_match
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import ModuleCode, require_entitlement, require_read, require_write
from app.db import get_db
from app.parts.api.master_data import guard
from app.parts.schemas.supplier import PartsSupplierList, PartsSupplierRead, PartsSupplierUpdate
from app.parts.services import suppliers

router = APIRouter(
    tags=["parts-suppliers"],
    route_class=IdempotentRoute,
    dependencies=[Depends(require_entitlement(ModuleCode.AFTERSALES))],
)

_BASE = "/dealerships/{dealership_id}/parts/suppliers"
_READ = require_read("parts_articles")
_WRITE = require_write("parts_articles")


def _read(view: suppliers.SupplierView) -> PartsSupplierRead:
    row = view.row
    return PartsSupplierRead(
        contact_id=view.contact_id,
        name=view.label,
        is_supplier=view.is_supplier,
        version=view.version,
        **{name: getattr(row, name) if row is not None else None for name in suppliers.FIELDS},
    )


@router.get(_BASE, response_model=PartsSupplierList)
def list_suppliers(dealership_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)):
    guard(db, dealership_id, principal)
    views = suppliers.list_suppliers(db, dealership_id=dealership_id, group_id=principal.group_id)
    return PartsSupplierList(items=[_read(view) for view in views])


@router.get(f"{_BASE}/{{contact_id}}", response_model=PartsSupplierRead)
def get_supplier(
    dealership_id: uuid.UUID, contact_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)
):
    guard(db, dealership_id, principal)
    return _read(
        suppliers.get_supplier(db, dealership_id=dealership_id, group_id=principal.group_id, contact_id=contact_id)
    )


@router.patch(f"{_BASE}/{{contact_id}}", response_model=PartsSupplierRead)
def save_supplier(
    dealership_id: uuid.UUID,
    contact_id: uuid.UUID,
    body: PartsSupplierUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    view = suppliers.save_supplier(
        db,
        dealership_id=dealership_id,
        group_id=principal.group_id,
        contact_id=contact_id,
        expected_version=if_match,
        actor_id=principal.user_id,
        changes={name: getattr(body, name) for name in body.model_fields_set},
    )
    db.commit()
    if view.row is not None:
        db.refresh(view.row)
    return _read(view)
