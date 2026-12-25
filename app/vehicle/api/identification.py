"""Identification endpoints (C-D / KAN-42) — `/v1/vehicle-identification`.

All are reads from the caller's point of view: none creates or changes a
configuration. They are gated on **write** access to configurations anyway,
because a plate lookup and a best match are billed provider calls, and only
someone who can create a configuration from the answer has reason to make one.

A lookup always names the one identifier it resolves. The one route that lists
is the Betrieb's own plate lookups (Anto, 2026-12-24, KAN-1169), behind the
same gate: whoever may look up a plate may see the list, nobody else.
"""

import dataclasses
import datetime as dt
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.config import get_settings
from app.core.pagination import SortPageParams
from app.core.permissions import ModuleCode, require_any_entitlement, require_write
from app.core.sorting import decode_cursor_for_sort
from app.db import get_db
from app.vehicle.schemas.identification import (
    BestMatchProposalRead,
    IdentificationRead,
    PlateLookupPage,
    PlateLookupRead,
)
from app.vehicle.services import identification as identification_service
from app.vehicle.services.identification_types import NewPriceSource
from app.vehicle.services.plate_lookup_cache import NEWEST_LOOKUP_FIRST, recent_plate_lookups

settings = get_settings()

# KAN-198 (D-A-04): the entitlement gate runs before any role check; an
# unlicensed module is 404 for everyone (router-level, so every route).
router = APIRouter(tags=["configuration"], dependencies=[Depends(require_any_entitlement(ModuleCode.SALES, ModuleCode.AFTERSALES))])


@router.get("/vehicle-identification", response_model=IdentificationRead)
def identify_vehicle(
    q: str = Query(min_length=1, max_length=64),
    principal: Principal = Depends(require_write("record_configurations")),
    db: Session = Depends(get_db),
):
    result = identification_service.identify(
        db, tenant_id=principal.tenant_id, actor_id=principal.user_id, query=q
    )
    return IdentificationRead.model_validate(dataclasses.asdict(result))


@router.get("/vehicle-identification/plate-lookups", response_model=PlateLookupPage)
def list_plate_lookups(
    limit: int = Query(default=settings.pagination_default_limit, ge=1, le=settings.pagination_max_limit),
    cursor: str | None = Query(default=None),
    principal: Principal = Depends(require_write("record_configurations")),
    db: Session = Depends(get_db),
):
    """KAN-1169 — the active Betrieb's own plate lookups: one line per plate
    and car, newest first, as far back as the answers are kept (30 days).
    Never another Betrieb's, the group's others included. Looking a listed
    plate up again is answered from the kept answer."""

    params = SortPageParams(
        limit=limit, cursor=decode_cursor_for_sort(cursor, NEWEST_LOOKUP_FIRST), sort_fields=NEWEST_LOOKUP_FIRST
    )
    rows, next_cursor = recent_plate_lookups(db, tenant_id=principal.tenant_id, params=params)
    return PlateLookupPage(
        items=[PlateLookupRead.model_validate(dataclasses.asdict(row)) for row in rows], next_cursor=next_cursor
    )


@router.get("/vehicle-identification/best-match", response_model=BestMatchProposalRead)
def propose_best_match(
    type_approval_number: str = Query(alias="typeApprovalNumber", min_length=6, max_length=6),
    new_price: Decimal = Query(alias="newPrice", gt=0),
    new_price_source: NewPriceSource = Query(alias="newPriceSource"),
    model_description: str | None = Query(default=None, alias="modelDescription", max_length=160),
    first_registration_date: dt.date | None = Query(default=None, alias="firstRegistrationDate"),
    principal: Principal = Depends(require_write("record_configurations")),
    db: Session = Depends(get_db),
):
    proposal = identification_service.propose_best_match(
        db,
        tenant_id=principal.tenant_id,
        actor_id=principal.user_id,
        type_approval_number=type_approval_number,
        new_price=new_price,
        new_price_source=new_price_source,
        model_description=model_description,
        first_registration_date=first_registration_date,
    )
    return BestMatchProposalRead.model_validate(dataclasses.asdict(proposal))
