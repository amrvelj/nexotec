"""Reference-data endpoints (issue #3): admin-managed business taxonomy.

GET is open to any authenticated principal — sales/inventory need these
lists to populate dropdowns when creating Vehicle/Contact records, and the
data itself isn't tenant-scoped or sensitive.

POST/PATCH are platform_admin-only, not dealer_admin — overriding the spec
text's "dealer_admin/platform_admin manageable" (CTO ruling, 2026-08-06).
This table has no tenant partition at all: a dealer_admin renaming,
deactivating, or reordering a shared value would have blast radius across
every other tenant's dropdowns, with nothing to contain it (unlike Vehicle,
which at least has per-tenant custody events).
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal, require_access_role
from app.core.concurrency import check_version, require_if_match
from app.core.errors import UnprocessableEntityError
from app.core.idempotent_route import IdempotentRoute
from app.core.pagination import PageParams, page_params
from app.db import get_db
from app.platform.reference.schemas.reference_data import (
    ReferenceValueBatch,
    ReferenceValueCreate,
    ReferenceValueList,
    ReferenceValuePage,
    ReferenceValueRead,
    ReferenceValueUpdate,
)
from app.platform.reference.services import reference_data as reference_data_service

router = APIRouter(tags=["reference-data"], route_class=IdempotentRoute)

# KAN-940 — how many lists one batched read may name. A screen labels at most
# a dozen lists; the cap bounds the answer (every value of each list, unpaged)
# whoever asks. The SPA splits a larger batch into requests of this size.
MAX_BATCH_LISTS = 25


@router.get("/reference-data", response_model=ReferenceValueBatch)
def list_reference_values_batch(
    list_codes: str = Query(alias="listCodes", description="Comma-separated list codes, at most 25."),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """KAN-940 — the values of several lists in one request: every value,
    retired included, so a stored code still finds its label (a picker keeps
    the active ones). A code no list carries is named in `unknownListCodes`
    rather than failing the read, so one missing list leaves the others'
    labels intact. Not paged: reference lists are curated taxonomies, and the
    number of lists is capped."""

    codes = list(dict.fromkeys(code.strip() for code in list_codes.split(",") if code.strip()))
    if not codes:
        raise UnprocessableEntityError("Name at least one reference list in listCodes.")
    if len(codes) > MAX_BATCH_LISTS:
        raise UnprocessableEntityError(
            f"At most {MAX_BATCH_LISTS} reference lists per request.",
            details={"max": MAX_BATCH_LISTS, "given": len(codes)},
        )
    found, unknown = reference_data_service.list_reference_values_by_list(db, codes)
    return ReferenceValueBatch(
        lists=[
            ReferenceValueList(
                list_code=code,
                items=[ReferenceValueRead.model_validate(v, from_attributes=True) for v in values],
            )
            for code, values in found
        ],
        unknown_list_codes=unknown,
    )


@router.get("/reference-data/{list_code}", response_model=ReferenceValuePage)
def list_reference_values(
    list_code: str,
    active: bool | None = None,
    params: PageParams = Depends(page_params),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    ref_list = reference_data_service.get_reference_list_or_404(db, list_code)
    rows, next_cursor = reference_data_service.list_reference_values(
        db, list_id=ref_list.id, active=active, params=params
    )
    return ReferenceValuePage(
        items=[ReferenceValueRead.model_validate(v, from_attributes=True) for v in rows], next_cursor=next_cursor
    )


@router.post("/reference-data/{list_code}", response_model=ReferenceValueRead, status_code=201)
def create_reference_value(
    list_code: str,
    body: ReferenceValueCreate,
    principal: Principal = Depends(require_access_role()),  # platform_admin only
    db: Session = Depends(get_db),
):
    ref_list = reference_data_service.get_reference_list_or_404(db, list_code)
    value = reference_data_service.create_reference_value(
        db, ref_list=ref_list, data=body, actor_id=principal.user_id
    )
    return ReferenceValueRead.model_validate(value, from_attributes=True)


@router.patch("/reference-data/{list_code}/{value_code}", response_model=ReferenceValueRead)
def update_reference_value(
    list_code: str,
    value_code: str,
    body: ReferenceValueUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_access_role()),  # platform_admin only
    db: Session = Depends(get_db),
):
    ref_list = reference_data_service.get_reference_list_or_404(db, list_code)
    value = reference_data_service.get_reference_value_or_404(db, list_id=ref_list.id, value_code=value_code)
    check_version(value.version, if_match, entity_name="ReferenceValue")
    value = reference_data_service.update_reference_value(db, value=value, data=body, actor_id=principal.user_id)
    return ReferenceValueRead.model_validate(value, from_attributes=True)
