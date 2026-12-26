"""The registration («Einlösung») of a sold car (KAN-1378, HO-04; ADR-408 (1)): the list beside a
signed contract. Whoever may write contracts keeps it; the contract's version never moves."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.concurrency import require_if_match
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
from app.sales.models.contract import SalesContract
from app.sales.models.contract_registration import RegistrationPointCode
from app.sales.schemas.contract_registration import (
    ContractRegistrationPointUpdate,
    ContractRegistrationRead,
    ContractRegistrationUpdate,
)
from app.sales.services import contract as contract_service
from app.sales.services import contract_registration_edit
from app.sales.services.contact_attach_lock import lock_contact_for_attach
from app.sales.services.contract_registration_view import registration_view

# The gates of the contract's own router (`contracts.py`): entitlement, then the role's row, then the module.
router = APIRouter(
    tags=["sales"],
    route_class=IdempotentRoute,
    dependencies=[
        Depends(require_entitlement(ModuleCode.SALES)),
        Depends(require_read("sales_contracts")),
        Depends(require_module_read(ReadModule.SALES)),
    ],
)


def _read(db: Session, contract: SalesContract) -> ContractRegistrationRead:
    return ContractRegistrationRead.model_validate(registration_view(db, contract), from_attributes=True)


@router.get("/sales/contracts/{contract_id}/registration", response_model=ContractRegistrationRead)
def get_contract_registration(
    contract_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """The list as it stands: «Garage löst ein» with every point open while nothing was saved."""

    return _read(db, contract_service.get_contract_or_404(db, principal.tenant_id, contract_id))


@router.patch("/sales/contracts/{contract_id}/registration", response_model=ContractRegistrationRead)
def update_contract_registration(
    contract_id: uuid.UUID,
    body: ContractRegistrationUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
):
    """Who registers, «Halter, falls abweichend» and the remark. `If-Match` is the registration's
    own version (0 for the first). 409 `contract_not_signed`, `registration_keeper_merged`; 422
    `registration_keeper_is_buyer`."""

    # KAN-657: the new keeper's attach lock comes before the contract's row lock.
    lock_contact_for_attach(db, body.keeper_contact_id)
    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    contract_registration_edit.edit_registration(
        db,
        contract=contract,
        group_id=principal.group_id,
        if_match=if_match,
        changes={field: getattr(body, field) for field in body.model_fields_set},
        actor_id=principal.user_id,
    )
    return _read(db, contract)


@router.put("/sales/contracts/{contract_id}/registration/points/{code}", response_model=ContractRegistrationRead)
def save_contract_registration_point(
    contract_id: uuid.UUID,
    code: RegistrationPointCode,
    body: ContractRegistrationPointUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("sales_contracts")),
    db: Session = Depends(get_db),
):
    """One point, whole, under its own `If-Match` (0 for the first), so two people ticking two
    points never collide. «MFK» is added to the garage's list by saving it open. 409
    `contract_not_signed`, `registration_point_not_listed`, `registration_vehicle_unknown`; 422
    `registration_field_not_of_point`, `registration_day_missing`, `registration_day_future`."""

    contract = contract_service.get_contract_or_404(db, principal.tenant_id, contract_id, for_update=True)
    contract_registration_edit.save_point(
        db,
        contract=contract,
        code=code,
        if_match=if_match,
        point=contract_registration_edit.PointInput(
            state=body.state,
            date=body.date,
            insurer=body.insurer,
            plate_kind=body.plate_kind,
            previous_document_received=body.previous_document_received,
        ),
        actor_id=principal.user_id,
    )
    return _read(db, contract)
