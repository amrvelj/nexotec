"""«Änderungen durch Nexotec» (KAN-914, D-A-54; the matrix row «Changes by Nexotec»): the second list on
Erweitert › Support-Sitzungen. A read of the audit log; nobody writes here."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.config import get_settings
from app.core.list_query import GridSchemaRead, parse_list_query
from app.core.permissions import require_read
from app.core.tenancy import require_tenant_match
from app.db import get_db
from app.platform.administration.schemas.staff_change import StaffChangePage
from app.platform.administration.services import staff_change_grid, staff_changes

router = APIRouter(tags=["dealership-staff-changes"])
_settings = get_settings()


@router.get(
    "/dealerships/{dealership_id}/staff-changes/grid-schema",
    response_model=GridSchemaRead,
    description="KAN-914: the list's column registry — every field, its type, the conditions `filter` takes on "
    "it, whether it sorts, its label key and (an enum) its options.",
)
def get_staff_change_grid_schema(
    dealership_id: uuid.UUID,
    principal: Principal = Depends(require_read("staff_changes")),
):
    require_tenant_match(dealership_id, principal)
    return staff_change_grid.staff_change_grid_schema()


@router.get(
    "/dealerships/{dealership_id}/staff-changes",
    response_model=StaffChangePage,
    description=(
        "KAN-914 (D-A-54): everything Nexotec staff entered or changed in this Betrieb — when, who, in which "
        "part of the Verwaltung, what, and the reason where one was stated. Read from the audit log, newest "
        "first; the Betriebs-Admin's own Betrieb, another's is 404. Support sessions are the list beside it."
    ),
)
def list_staff_changes(
    dealership_id: uuid.UUID,
    filter: list[str] | None = Query(
        default=None,
        description="Repeatable, ANDed: `field:operator[:value]` over the fields of `…/grid-schema`; anything else is 422.",
    ),
    sort: str | None = Query(default=None, description="Any grid-schema field that sorts; `createdAt:desc` without it."),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=_settings.pagination_default_limit, ge=1, le=_settings.pagination_max_limit),
    principal: Principal = Depends(require_read("staff_changes")),
    db: Session = Depends(get_db),
):
    require_tenant_match(dealership_id, principal)
    query = parse_list_query(
        staff_change_grid.STAFF_CHANGE_COLUMNS, filters=filter, sort=sort,
        default_sort=staff_change_grid.DEFAULT_STAFF_CHANGE_SORT, limit=limit, cursor=cursor,
    )
    items, next_cursor, total, total_is_estimate = staff_changes.list_staff_changes(
        db, dealership_id=dealership_id, query=query
    )
    return StaffChangePage(items=items, next_cursor=next_cursor, total=total, total_is_estimate=total_is_estimate)
