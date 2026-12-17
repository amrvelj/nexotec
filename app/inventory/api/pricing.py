"""Factory options + valuation reader endpoints (WP-7 PR-9)."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.concurrency import check_version, require_if_match
from app.core.permissions import (
    ModuleCode,
    ReadModule,
    require_entitlement,
    require_module_read,
    require_read,
    require_write,
)
from app.db import get_db
from app.inventory.api.stock_item_read import stock_item_read
from app.inventory.schemas.pricing import OptionRead, SetOptionsRequest
from app.inventory.schemas.stock_item import StockItemRead
from app.inventory.schemas.valuation import StockItemValuationList, ValuationRefRead
from app.inventory.services import pricing as pricing_service
from app.inventory.services import stock_item as stock_item_service
from app.inventory.services import valuation as valuation_service

# KAN-198 (D-A-04): the entitlement gate runs before any role check; an
# unlicensed module is 404 for everyone (router-level, so every route).
# KAN-869: every route reads the «stock_items» row first — every role but the technician (decision 7).
router = APIRouter(
    tags=["inventory"],
    dependencies=[Depends(require_entitlement(ModuleCode.SALES)), Depends(require_read("stock_items")), Depends(require_module_read(ReadModule.STOCK))],
)


@router.get("/inventory/stock-items/{stock_item_id}/options", response_model=list[OptionRead])
def list_options(
    stock_item_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    options = pricing_service.list_options(db, tenant_id=principal.tenant_id, stock_item_id=stock_item_id)
    return [OptionRead.model_validate(o, from_attributes=True) for o in options]


@router.put("/inventory/stock-items/{stock_item_id}/options", response_model=StockItemRead)
def set_options(
    stock_item_id: uuid.UUID,
    body: SetOptionsRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("stock_items")),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    # KAN-396: the PUT replaces the options and bumps the stock item's
    # version, so a save built on a stale read is a 409, never a lost update.
    check_version(item.version, if_match, entity_name="StockItem")
    item = pricing_service.set_options(
        db, item=item, base_price=body.base_price, options=body.options, actor_id=principal.user_id
    )
    return stock_item_read(db, item, group_id=principal.group_id)


@router.get("/inventory/stock-items/{stock_item_id}/valuation", response_model=ValuationRefRead)
def get_valuation(
    stock_item_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    return valuation_service.get_valuation_ref(db, tenant_id=principal.tenant_id, stock_item_id=stock_item_id)


@router.get(
    "/inventory/stock-items/{stock_item_id}/valuations",
    response_model=StockItemValuationList,
    # KAN-927 PR-2: the list shows valuations, so it reads the «valuations»
    # row as the valuation module's own screens do (KAN-869: not the technician).
    dependencies=[Depends(require_read("valuations"))],
)
def list_valuations(
    stock_item_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """FR-I-16: every valuation of the car, newest first, the current one
    with its delta against the previous. Read through `valuation.public`."""

    return valuation_service.list_stock_item_valuations(
        db, tenant_id=principal.tenant_id, group_id=principal.group_id, stock_item_id=stock_item_id
    )
