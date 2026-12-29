"""The Betrieb's deductions in Verwaltung › Verkauf › Bewertungen (KAN-1435; FR-A-67; A-RULE-0).

The Betrieb is named in the path, as on every Verwaltung screen, because Nexotec's staff set a
customer up from their own session (D-A-52): their token's tenant is Nexotec's and holds no module.
So the `sales` gate reads the modules of the Betrieb in the path for them
(`require_administration_entitlement`, ADR-472). A valuation reads the same list by its token
(`GET /v1/valuations/deduction-presets`). One service writes for both."""

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.concurrency import require_if_match
from app.core.errors import NotFoundError
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import (
    ModuleCode,
    ReadModule,
    require_administration_entitlement,
    require_module_read,
    require_read,
    require_write,
)
from app.core.tenancy import require_tenant_match
from app.db import get_db
from app.platform.public import is_platform_dealership
from app.valuation.schemas.deduction_preset import (
    DeductionPresetCreate,
    DeductionPresetList,
    DeductionPresetRead,
    DeductionPresetUpdate,
)
from app.valuation.services import deduction_presets

router = APIRouter(
    tags=["valuation-deduction-presets"],
    route_class=IdempotentRoute,
    dependencies=[
        Depends(require_administration_entitlement(ModuleCode.SALES)),
        Depends(require_module_read(ReadModule.VALUATIONS)),
    ],
)

_BASE = "/dealerships/{dealership_id}/valuations/deduction-presets"
_READ = require_read("valuation_deduction_presets")
_WRITE = require_write("valuation_deduction_presets")


def _guard(db: Session, dealership_id: uuid.UUID, principal: Principal) -> None:
    """The Betrieb's own and a dealer Betrieb — else 404."""

    require_tenant_match(dealership_id, principal)
    if is_platform_dealership(db, dealership_id):
        raise NotFoundError("Not found.")


@router.get(_BASE, response_model=DeductionPresetList)
def list_administered_deduction_presets(
    dealership_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)
):
    _guard(db, dealership_id, principal)
    return DeductionPresetList.model_validate({"items": deduction_presets.presets_of(db, dealership_id)}, from_attributes=True)


@router.post(_BASE, response_model=DeductionPresetRead, status_code=201)
def add_administered_deduction_preset(
    dealership_id: uuid.UUID,
    body: DeductionPresetCreate,
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """409 `valuation_deduction_preset_label_taken`, `valuation_deduction_preset_limit`."""

    _guard(db, dealership_id, principal)
    return deduction_presets.add_preset(
        db, tenant_id=dealership_id, label=body.label, amount=body.amount, actor_id=principal.user_id
    )


@router.patch(_BASE + "/{preset_id}", response_model=DeductionPresetRead)
def change_administered_deduction_preset(
    dealership_id: uuid.UUID,
    preset_id: uuid.UUID,
    body: DeductionPresetUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """Name, amount, place. 409 `valuation_deduction_preset_label_taken`."""

    _guard(db, dealership_id, principal)
    return deduction_presets.change_preset(
        db,
        tenant_id=dealership_id,
        preset_id=preset_id,
        if_match=if_match,
        changes=body.model_dump(exclude_unset=True),
        actor_id=principal.user_id,
    )


@router.delete(_BASE + "/{preset_id}", status_code=204, response_class=Response)
def remove_administered_deduction_preset(
    dealership_id: uuid.UUID,
    preset_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    _guard(db, dealership_id, principal)
    deduction_presets.remove_preset(
        db, tenant_id=dealership_id, preset_id=preset_id, if_match=if_match, actor_id=principal.user_id
    )
