"""Overview grid endpoint (WP-8 PR-1). Read-only — nothing writes a deal
directly, ever; every mutation flows through offers.py/contracts.py and
lands here via upsert_deal_projection.
"""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.config import get_settings
from app.core.list_query import GridSchemaRead, parse_list_query
from app.core.permissions import ModuleCode, ReadModule, require_entitlement, require_module_read, require_read
from app.core.updated_since import UpdatedSince
from app.db import get_db
from app.sales.schemas.deal import DealPage, DealRead
from app.sales.services import deal as deal_service
from app.sales.services import deal_grid

# KAN-198 (D-A-04): the entitlement gate runs before any role check; an
# unlicensed module is 404 for everyone (router-level, so every route).
# KAN-869: every route reads the «sales_offers» row first — every role but the technician (decision 7).
router = APIRouter(tags=["sales"], dependencies=[Depends(require_entitlement(ModuleCode.SALES)), Depends(require_read("sales_offers")), Depends(require_module_read(ReadModule.SALES))])
settings = get_settings()

@router.get(
    "/sales/deals/grid-schema",
    response_model=GridSchemaRead,
    description=(
        "KAN-461 PR-4c: the Sales list's column registry — every field, its type, the conditions `filter` takes "
        "on it, whether it sorts, its label key, whether the grid shows it by default and (an enum) its options. "
        "The SPA derives its sortable headers, filter fields and default columns from it."
    ),
)
def get_deal_grid_schema():
    return deal_grid.deal_grid_schema()


@router.get("/sales/deals", response_model=DealPage)
def list_deals(
    q: str | None = Query(
        default=None,
        description=(
            "The deal's number, the number of the offer a contract was made from, the buyer or the car; or the whole "
            "number of a cancelled contract, which lists the offer it was made from (`cancelledContractNumber`)."
        ),
    ),
    entity_type: str | None = Query(default=None, alias="entityType"),
    owner_user_id: uuid.UUID | None = Query(default=None, alias="ownerUserId"),
    unassigned: bool = Query(default=False, description="KAN-200: deals handed to nobody when their seller left."),
    vehicle_changed: bool | None = Query(
        default=None,
        alias="vehicleChanged",
        description=(
            "KAN-553: true = deals whose stock car changed after they were priced, or was deleted in Stock "
            "(KAN-926); false = the others."
        ),
    ),
    handovers: bool = Query(
        default=False,
        description=(
            "KAN-1375 (HO-01): the view «Übergaben» — signed contracts (confirmed or invoiced); without a `sort`, "
            "by the agreed handover day and time, undated last."
        ),
    ),
    draft_by_number: bool = Query(
        default=False,
        alias="draftByNumber",
        description=(
            "KAN-1332, the global search's: also list a draft offer whose whole number is `q`. Without it, drafts "
            "never show here."
        ),
    ),
    filter: list[str] | None = Query(
        default=None,
        description=(
            "Repeatable, ANDed: `field:operator[:value]` over the fields of `GET /v1/sales/deals/grid-schema` "
            "(KAN-461 PR-4c); anything else is 422 (`details.reason`: unknown_field, operator_not_allowed, "
            "filter_malformed, invalid_filter_value, field_withheld)."
        ),
    ),
    sort: str | None = Query(default=None, description="Any grid-schema field that sorts, e.g. 'status:asc,updatedAt:desc'"),
    limit: int = Query(default=settings.pagination_default_limit, ge=1, le=settings.pagination_max_limit),
    cursor: str | None = Query(default=None),
    updated_since: UpdatedSince = None,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    query = parse_list_query(
        deal_grid.DEAL_COLUMNS, filters=filter, sort=sort,
        default_sort=deal_grid.HANDOVER_VIEW_SORT if handovers else deal_grid.DEFAULT_DEAL_SORT,
        limit=limit, cursor=cursor,
    )
    cancelled_contracts = deal_service.offers_of_a_cancelled_contract(db, tenant_id=principal.tenant_id, number=q)
    rows, next_cursor, total, total_is_estimate = deal_service.list_deals(
        db,
        tenant_id=principal.tenant_id,
        q=q,
        entity_type=entity_type,
        query=query,
        owner_user_id=owner_user_id,
        unassigned=unassigned,
        vehicle_changed=vehicle_changed,
        handovers=handovers,
        updated_since=updated_since,
        draft_by_number=draft_by_number,
        cancelled_contracts=cancelled_contracts,
    )
    return DealPage(
        items=[
            DealRead.model_validate(r, from_attributes=True).model_copy(
                update={
                    "cancelled_contract_number": deal_service.found_by_cancelled_contract(
                        r, q=q, cancelled_contracts=cancelled_contracts
                    )
                }
            )
            for r in rows
        ],
        next_cursor=next_cursor,
        total=total,
        total_is_estimate=total_is_estimate,
    )
