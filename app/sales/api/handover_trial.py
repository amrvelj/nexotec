"""The trial route of KAN-1777 (HO-14; ADR-408 (f)): takes the sample handover of the page
`/handover-trial` and keeps a count and a hash. No feature: 404 in production, and removed with the
page once the trial's result is written."""

import uuid

from fastapi import APIRouter, Body, Depends
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.deployment_environment import DeploymentEnvironment, current_deployment_environment
from app.core.errors import NotFoundError
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import ModuleCode, ReadModule, require_entitlement, require_module_read, require_read
from app.db import get_db
from app.sales.schemas.handover_trial import HandoverTrialPart, HandoverTrialReceipt, HandoverTrialSampleWrite
from app.sales.services import handover_trial


def _not_in_production() -> None:
    if current_deployment_environment() is DeploymentEnvironment.PRODUCTION:
        raise NotFoundError("Not found.")


# Whoever reads contracts may try it, a manager included: the rows are the caller's own samples,
# no contract is touched.
router = APIRouter(
    prefix="/sales/handover-trial/samples",
    tags=["sales"],
    route_class=IdempotentRoute,
    dependencies=[
        Depends(_not_in_production),
        Depends(require_entitlement(ModuleCode.SALES)),
        Depends(require_read("sales_contracts")),
        Depends(require_module_read(ReadModule.SALES)),
    ],
)


@router.post("", response_model=HandoverTrialReceipt)
def save_handover_trial_sample(
    body: HandoverTrialSampleWrite,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """Opens the caller's sample under the phone's id, or replaces its report. 409 past the
    number of samples a user may keep."""

    return handover_trial.save_report(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        sample_id=body.id,
        report=body.report.model_dump(mode="json", by_alias=True),
    )


@router.post("/{sample_id}/parts/{part}", response_model=HandoverTrialReceipt)
def save_handover_trial_part(
    sample_id: uuid.UUID,
    part: HandoverTrialPart,
    data: bytes = Body(media_type="application/octet-stream", description="The part itself, at most 10 MB."),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """Takes one part and keeps its SHA-256 only."""

    return handover_trial.save_part(
        db, tenant_id=principal.tenant_id, user_id=principal.user_id, sample_id=sample_id, part=part, data=data
    )
