"""IntegrationProvider endpoints (WP-6 PR-1) — the catalogue every
connection points at. Read: any authenticated user (a dealer manager
needs to see what's available to connect to). Write: platform_admin only,
same gate as app.vehicle.api.catalogue_admin's own Brand CRUD.
"""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import AccessRole, Principal, get_current_principal, require_access_role
from app.core.concurrency import check_version, require_if_match
from app.core.idempotent_route import IdempotentRoute
from app.db import get_db
from app.integration.models.provider import IntegrationProvider
from app.integration.schemas.provider import ProviderCreate, ProviderPage, ProviderRead, ProviderUpdate
from app.integration.services import providers as provider_service
from app.integration.services.connections import is_platform_only

router = APIRouter(tags=["integrations"], route_class=IdempotentRoute)


def _read(provider: IntegrationProvider) -> ProviderRead:
    fields = {name: getattr(provider, name) for name in ProviderRead.model_fields if name != "platform_only"}
    return ProviderRead(**fields, platform_only=is_platform_only(provider))


@router.get("/integrations/providers", response_model=ProviderPage)
def list_providers(
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    rows = provider_service.list_providers(db, for_dealer=AccessRole.PLATFORM_ADMIN not in principal.roles)
    return ProviderPage(items=[_read(p) for p in rows])


@router.post("/integrations/providers", response_model=ProviderRead, status_code=201)
def create_provider(
    body: ProviderCreate,
    principal: Principal = Depends(require_access_role()),  # platform_admin only
    db: Session = Depends(get_db),
):
    provider = provider_service.create_provider(db, data=body)
    return _read(provider)


@router.patch("/integrations/providers/{provider_id}", response_model=ProviderRead)
def update_provider(
    provider_id: uuid.UUID,
    body: ProviderUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_access_role()),  # platform_admin only
    db: Session = Depends(get_db),
):
    provider = provider_service.get_provider_for_update_or_404(db, provider_id)
    check_version(provider.version, if_match, entity_name="IntegrationProvider")
    provider = provider_service.update_provider(db, provider=provider, data=body)
    return _read(provider)
