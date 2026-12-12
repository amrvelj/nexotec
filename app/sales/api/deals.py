"""Overview grid endpoint (WP-8 PR-1). Read-only — nothing writes a deal
directly, ever; every mutation flows through offers.py/contracts.py and
lands here via upsert_deal_projection.
"""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.config import get_settings
from app.core.pagination import SortPageParams
from app.core.permissions import ModuleCode, ReadModule, require_entitlement, require_module_read, require_read
from app.core.sorting import SortField, decode_cursor_for_sort, parse_sort
from app.core.updated_since import UpdatedSince
from app.db import get_db
from app.sales.models.deal import SalesDeal
from app.sales.schemas.deal import DealPage, DealRead
from app.sales.services import deal as deal_service

# KAN-198 (D-A-04): the entitlement gate runs before any role check; an
# unlicensed module is 404 for everyone (router-level, so every route).
# KAN-869: every route reads the «sales_offers» row first — every role but the technician (decision 7).
router = APIRouter(tags=["sales"], dependencies=[Depends(require_entitlement(ModuleCode.SALES)), Depends(require_read("sales_offers")), Depends(require_module_read(ReadModule.SALES))])
settings = get_settings()

# U-03: only indexed columns are sortable — see the sales_offer_contract_deal
# migration for number/contact_label/vehicle_label/gross_price/updated_at.
DEAL_SORT_FIELDS: dict[str, object] = {
    "number": SalesDeal.number,
    "contactLabel": SalesDeal.contact_label,
    "vehicleLabel": SalesDeal.vehicle_label,
    "stockItemLabel": SalesDeal.stock_item_label,  # KAN-570; ix_sales_deal_stock_item_label
    "ownerLabel": SalesDeal.owner_label,  # KAN-200; ix_sales_deal_owner_label
    "grossPrice": SalesDeal.gross_price,
    "updatedAt": SalesDeal.updated_at,
    "createdAt": SalesDeal.created_at,
}
_DEFAULT_DEAL_SORT = [SortField(api_name="updatedAt", column=SalesDeal.updated_at, direction="desc", nullable=False)]


@router.get("/sales/deals", response_model=DealPage)
def list_deals(
    q: str | None = None,
    entity_type: str | None = Query(default=None, alias="entityType"),
    owner_user_id: uuid.UUID | None = Query(default=None, alias="ownerUserId"),
    unassigned: bool = Query(default=False, description="KAN-200: deals handed to nobody when their seller left."),
    vehicle_changed: bool | None = Query(
        default=None,
        alias="vehicleChanged",
        description="KAN-553: true = deals whose stock car changed after they were priced; false = the others.",
    ),
    sort: str | None = Query(default=None, description="e.g. 'updatedAt:desc'"),
    limit: int = Query(default=settings.pagination_default_limit, ge=1, le=settings.pagination_max_limit),
    cursor: str | None = Query(default=None),
    updated_since: UpdatedSince = None,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    sort_fields = parse_sort(sort, allowed=DEAL_SORT_FIELDS) or _DEFAULT_DEAL_SORT
    params = SortPageParams(
        limit=limit, cursor=decode_cursor_for_sort(cursor, sort_fields), sort_fields=sort_fields
    )
    rows, next_cursor, total, total_is_estimate = deal_service.list_deals(
        db,
        tenant_id=principal.tenant_id,
        q=q,
        entity_type=entity_type,
        params=params,
        owner_user_id=owner_user_id,
        unassigned=unassigned,
        vehicle_changed=vehicle_changed,
        updated_since=updated_since,
    )
    return DealPage(
        items=[DealRead.model_validate(r, from_attributes=True) for r in rows],
        next_cursor=next_cursor,
        total=total,
        total_is_estimate=total_is_estimate,
    )
