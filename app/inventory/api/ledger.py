"""Wagenbuch endpoints (WP-7 PR-6)."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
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
from app.inventory.schemas.ledger import LedgerEntryPage, LedgerEntryRead, RecordCostRequest
from app.inventory.services import ledger as ledger_service
from app.inventory.services import stock_item as stock_item_service

# KAN-198 (D-A-04): the entitlement gate runs before any role check; an
# unlicensed module is 404 for everyone (router-level, so every route).
# KAN-869: every route reads the «wagenbuch» row first — every role but the technician (decision 7).
router = APIRouter(tags=["inventory"], route_class=IdempotentRoute, dependencies=[Depends(require_entitlement(ModuleCode.SALES)), Depends(require_read("wagenbuch")), Depends(require_module_read(ReadModule.STOCK))])


# A hand-booked Wagenbuch entry (FR-I-15a, the stock page's cost dialog) is
# guarded by the matrix's "Stock acquisition, landed cost, storno" row: the
# "Wagenbuch" row is "Nobody — append-only via recordCost", i.e. no user
# edits the balance sheet and recordCost is its only way in. Who may call it
# is unchanged by KAN-376 (inventory and the manager) — Anto's ruling,
# 2026-10-24 (KAN-376).
@router.post("/inventory/stock-items/{stock_item_id}/ledger-entries", response_model=LedgerEntryRead, status_code=201)
def record_cost(
    stock_item_id: uuid.UUID,
    body: RecordCostRequest,
    principal: Principal = Depends(require_write("stock_acquisition")),
    db: Session = Depends(get_db),
):
    # KAN-926: under the car's row lock, so a cost is booked before the car is deleted (which is then
    # refused unless its dialog named the line, KAN-1727) or finds it gone, never beside it.
    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    entry = ledger_service.record_cost(
        db,
        item=item,
        category=body.category,
        amount=body.amount,
        occurred_at=body.occurred_at,
        source_ref=body.source_ref,
        actor_id=principal.user_id,
    )
    return LedgerEntryRead.model_validate(entry, from_attributes=True)


@router.get("/inventory/stock-items/{stock_item_id}/ledger-entries", response_model=LedgerEntryPage)
def list_ledger_entries(
    stock_item_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)  # 404s before listing
    entries = ledger_service.list_ledger_entries(db, tenant_id=principal.tenant_id, stock_item_id=stock_item_id)
    return LedgerEntryPage(items=[LedgerEntryRead.model_validate(e, from_attributes=True) for e in entries])
