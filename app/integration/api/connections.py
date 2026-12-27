"""IntegrationConnection endpoints (WP-6 PR-1) — the dealer-facing and
platform-facing surface. Gated by the `integration_connections` capability
(manager-flag-only, exact mirror of `dealership_settings`) rather than any
functional AccessRole — the spec is explicit: "visible only to users with
the dealer manager flag." A platform_admin caller always passes
`require_read`/`require_write` too (that dependency's own first check),
and is the only caller who may see across tenants or create a
platform-scoped connection.
"""

import dataclasses
import datetime as dt
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import AccessRole, Principal, get_current_principal
from app.core.concurrency import check_version, require_if_match
from app.core.config import get_settings
from app.core.idempotent_route import IdempotentRoute
from app.core.impersonation import refuse_if_impersonating, refuse_under_impersonation
from app.core.pagination import SortPageParams
from app.core.permissions import require_read, require_write
from app.core.sorting import SortField, decode_cursor_for_sort, parse_sort
from app.db import get_db
from app.integration.models.connection import ConnectionScope, ConnectionStatus, IntegrationConnection
from app.integration.models.secret_ref import SecretSlot
from app.integration.schemas.connection import (
    CapabilityCheckRead,
    ConnectionCreate,
    ConnectionPage,
    ConnectionRead,
    ConnectionUpdate,
    DeleteConnectionRequest,
    DeliveryReportsRead,
    EntitlementProbeRead,
    EntitlementRead,
    SecretSlotRead,
    SecretWriteRequest,
    UsageCounterRead,
    UsageRead,
)
from app.integration.services import connection_list, delivery_reports, gateway
from app.integration.services import connections as connection_service
from app.integration.services import providers as provider_service
from app.integration.services.account_identifier import account_identifier

router = APIRouter(tags=["integrations"], route_class=IdempotentRoute)
settings = get_settings()

# KAN-1239 (U-10: every column sorts on the server): one field per column of
# the platform's connection grid. «Betrieb» sorts by the connection's copy of
# its Betrieb's legal name (rule 2, `tenant_label`; a platform-scoped row has
# none and sorts last), «Anbieter» by the provider's code (byte order, a code),
# environment and status by a rank (KAN-1243: production first; the status
# needing attention first when ascending).
CONNECTION_SORT_FIELDS: dict[str, object] = {
    "dealershipLabel": IntegrationConnection.tenant_label,
    "displayName": IntegrationConnection.display_name,
    "providerCode": IntegrationConnection.grid_provider_code,  # type: ignore[attr-defined]
    # KAN-1243: by rank, not by the stored code (see the model).
    "environment": IntegrationConnection.grid_environment_rank,  # type: ignore[attr-defined]
    "status": IntegrationConnection.grid_status_rank,  # type: ignore[attr-defined]
    "lastVerifiedAt": IntegrationConnection.last_verified_at,
    "updatedAt": IntegrationConnection.updated_at,
    "createdAt": IntegrationConnection.created_at,
}
_DEFAULT_CONNECTION_SORT = [
    SortField(api_name="updatedAt", column=IntegrationConnection.updated_at, direction="desc", nullable=False)
]


def _is_platform_admin(principal: Principal) -> bool:
    return AccessRole.PLATFORM_ADMIN in principal.roles


def _connection_read(db: Session, connection: IntegrationConnection, principal: Principal) -> ConnectionRead:
    # Not model_validate(connection) + model_copy(update={...}): providerCode
    # is a required field on ConnectionRead but has no matching attribute
    # on the ORM object, so the initial validation pass would fail before
    # ever reaching the copy. Building the full dict up front instead.
    # KAN-1637: what a provider answered (its HTTP status, its error name, our
    # technical words) is for Nexotec staff; a dealer reads `last_failure`.
    staff = _is_platform_admin(principal)
    provider = provider_service.get_provider_or_404(db, connection.provider_id)
    secret_slots = connection_service.list_secret_slots(db, connection_id=connection.id)
    entitlements = connection_service.list_entitlements(db, connection_id=connection.id)
    probes = connection_service.list_probe_outcomes(db, connection_id=connection.id)
    reports = delivery_reports.setup_for(db, connection, provider.provider_code)
    return ConnectionRead(
        id=connection.id,
        provider_id=connection.provider_id,
        provider_code=provider.provider_code,
        scope=connection.scope,
        tenant_id=connection.tenant_id,
        tenant_label=connection.tenant_label,
        display_name=connection.display_name,
        environment=connection.environment,
        config=connection.config,
        enabled=connection.enabled,
        status=connection.status,
        last_verified_at=connection.last_verified_at,
        last_error=connection.last_error if staff else None,
        last_failure=connection.last_failure,
        expires_at=connection.expires_at,
        rotated_at=connection.rotated_at,
        account_identifier=account_identifier(provider.provider_code, connection.config),
        location_id=connection.location_id,
        location_label=connection.location_label,
        location_bindable=connection_service.is_location_bindable(provider) and connection.tenant_id is not None,
        secret_slots=[SecretSlotRead.model_validate(s, from_attributes=True) for s in secret_slots],
        entitlements=[EntitlementRead.model_validate(e, from_attributes=True) for e in entitlements],
        entitlement_probes=[
            EntitlementProbeRead(
                capability_code=p.capability_code,
                outcome=p.outcome,
                http_status=p.http_status if staff else None,
                provider_error=p.provider_error if staff else None,
                probed_at=p.probed_at,
            )
            for p in probes
        ],
        delivery_reports=DeliveryReportsRead(**dataclasses.asdict(reports)) if reports is not None else None,
        version=connection.version,
        created_at=connection.created_at,
        updated_at=connection.updated_at,
    )


@router.get("/integrations/connections", response_model=ConnectionPage)
def list_connections(
    # KAN-477: camelCase, like every query parameter; the snake_case names shipped first keep
    # working (hidden from the schema), the camelCase one wins when both are sent (KAN-1239).
    tenant_id_param: uuid.UUID | None = Query(default=None, alias="tenantId"),
    provider_code_param: str | None = Query(default=None, alias="providerCode"),
    legacy_tenant_id: uuid.UUID | None = Query(default=None, alias="tenant_id", include_in_schema=False),
    legacy_provider_code: str | None = Query(default=None, alias="provider_code", include_in_schema=False),
    category: str | None = Query(default=None),
    status: ConnectionStatus | None = Query(default=None),
    q: str | None = Query(
        default=None,
        max_length=200,
        description="Contains (case-insensitive): the connection's name, its provider's code or name, its Betrieb's name.",
    ),
    sort: str | None = Query(default=None),
    limit: int = Query(default=settings.pagination_default_limit, ge=1, le=settings.pagination_max_limit),
    cursor: str | None = Query(default=None),
    principal: Principal = Depends(require_read("integration_connections")),
    db: Session = Depends(get_db),
):
    # Non-platform_admin: always own tenant, the `tenant_id` query param
    # (if any) is ignored — never let a manager widen their own read by
    # supplying someone else's tenant_id.
    tenant_id = tenant_id_param if tenant_id_param is not None else legacy_tenant_id
    provider_code = provider_code_param if provider_code_param is not None else legacy_provider_code
    effective_tenant_id = tenant_id if _is_platform_admin(principal) else principal.tenant_id
    sort_fields = parse_sort(sort, allowed=CONNECTION_SORT_FIELDS) or _DEFAULT_CONNECTION_SORT
    params = SortPageParams(
        limit=limit, cursor=decode_cursor_for_sort(cursor, sort_fields), sort_fields=sort_fields
    )
    rows, next_cursor, total, total_is_estimate = connection_list.list_connections(
        db,
        tenant_id=effective_tenant_id,
        for_dealer=not _is_platform_admin(principal),
        provider_code=provider_code,
        category=category,
        status=status,
        params=params,
        q=q,
    )
    return ConnectionPage(
        items=[_connection_read(db, r, principal) for r in rows],
        next_cursor=next_cursor,
        total=total,
        total_is_estimate=total_is_estimate,
    )


@router.get("/integrations/connections/{connection_id}", response_model=ConnectionRead)
def get_connection(
    connection_id: uuid.UUID,
    principal: Principal = Depends(require_read("integration_connections")),
    db: Session = Depends(get_db),
):
    tenant_id = None if _is_platform_admin(principal) else principal.tenant_id
    connection = connection_service.get_connection_or_404(db, tenant_id=tenant_id, connection_id=connection_id)
    return _connection_read(db, connection, principal)


@router.get("/integrations/connections/{connection_id}/usage", response_model=UsageRead)
def get_connection_usage(
    connection_id: uuid.UUID,
    period_from: dt.date | None = Query(default=None, alias="from"),
    period_to: dt.date | None = Query(default=None, alias="to"),
    principal: Principal = Depends(require_read("integration_connections")),
    db: Session = Depends(get_db),
):
    """KAN-222 (FR-A-23): «Nutzung anzeigen» — the period's requests per
    provider counter, `?from=YYYY-MM-DD&to=YYYY-MM-DD` (both inclusive, Swiss
    calendar days; the trailing 30 days by default, a year at most)."""

    tenant_id = None if _is_platform_admin(principal) else principal.tenant_id
    connection = connection_service.get_connection_or_404(db, tenant_id=tenant_id, connection_id=connection_id)
    start, end = connection_service.usage_period(period_from, period_to)
    usage = connection_service.get_usage(db, connection=connection, period_from=start, period_to=end)
    return UsageRead(
        period_from=usage.period_from,
        period_to=usage.period_to,
        total_calls=usage.total,
        counters=[UsageCounterRead(counter=c.counter, count=c.count) for c in usage.counters],
        tokens_in=usage.tokens_in,
        tokens_out=usage.tokens_out,
    )


@router.post("/integrations/connections", response_model=ConnectionRead, status_code=201)
def create_connection(
    body: ConnectionCreate,
    principal: Principal = Depends(require_write("integration_connections")),
    db: Session = Depends(get_db),
):
    # Never trust `body.scope` from a non-platform_admin caller (rule 7:
    # "never a flag someone can flip") — force it to tenant regardless of
    # what the request body says.
    data = body if _is_platform_admin(principal) else body.model_copy(update={"scope": ConnectionScope.TENANT})
    if not _is_platform_admin(principal):
        provider_service.require_provider_shown_to_dealers(db, body.provider_id)
    connection = connection_service.create_connection(
        db, tenant_id=principal.tenant_id, data=data, actor_id=principal.user_id
    )
    return _connection_read(db, connection, principal)


@router.patch("/integrations/connections/{connection_id}", response_model=ConnectionRead)
def update_connection(
    connection_id: uuid.UUID,
    body: ConnectionUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("integration_connections")),
    db: Session = Depends(get_db),
):
    # FR-A-17 (KAN-221): a connection's config says where its stored secret is
    # sent (an FTP host, an endpoint) — never changed by a support session.
    if "config" in body.model_fields_set:
        refuse_if_impersonating(principal)
    tenant_id = None if _is_platform_admin(principal) else principal.tenant_id
    connection = connection_service.get_connection_for_update_or_404(
        db, tenant_id=tenant_id, connection_id=connection_id
    )
    check_version(connection.version, if_match, entity_name="IntegrationConnection")
    connection = connection_service.update_connection(db, connection=connection, data=body, actor_id=principal.user_id)
    return _connection_read(db, connection, principal)


@router.post("/integrations/connections/{connection_id}/test", response_model=ConnectionRead)
def test_connection(
    connection_id: uuid.UUID,
    principal: Principal = Depends(require_write("integration_connections")),
    db: Session = Depends(get_db),
):
    """The dealer-facing "Test connection" action (PR-7). Updates
    status/last_verified_at/last_error/last_failure directly — a dependency being down
    degrades this one connection's own status, it never raises past this
    endpoint as a 500.
    """

    tenant_id = None if _is_platform_admin(principal) else principal.tenant_id
    connection = connection_service.get_connection_or_404(db, tenant_id=tenant_id, connection_id=connection_id)
    connection = gateway.test_connection(db, connection=connection, actor_id=principal.user_id)
    return _connection_read(db, connection, principal)


@router.post("/integrations/connections/{connection_id}/disable", response_model=ConnectionRead)
def disable_connection(
    connection_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("integration_connections")),
    db: Session = Depends(get_db),
):
    tenant_id = None if _is_platform_admin(principal) else principal.tenant_id
    connection = connection_service.get_connection_for_update_or_404(
        db, tenant_id=tenant_id, connection_id=connection_id
    )
    check_version(connection.version, if_match, entity_name="IntegrationConnection")
    connection = connection_service.disable_connection(db, connection=connection, actor_id=principal.user_id)
    return _connection_read(db, connection, principal)


@router.post("/integrations/connections/{connection_id}/enable", response_model=ConnectionRead)
def enable_connection(
    connection_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("integration_connections")),
    db: Session = Depends(get_db),
):
    tenant_id = None if _is_platform_admin(principal) else principal.tenant_id
    connection = connection_service.get_connection_for_update_or_404(
        db, tenant_id=tenant_id, connection_id=connection_id
    )
    check_version(connection.version, if_match, entity_name="IntegrationConnection")
    connection = connection_service.enable_connection(db, connection=connection, actor_id=principal.user_id)
    return _connection_read(db, connection, principal)


@router.delete("/integrations/connections/{connection_id}", dependencies=[Depends(refuse_under_impersonation)], status_code=204)
def delete_connection(
    connection_id: uuid.UUID,
    body: DeleteConnectionRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("integration_connections")),
    db: Session = Depends(get_db),
):
    tenant_id = None if _is_platform_admin(principal) else principal.tenant_id
    connection = connection_service.get_connection_for_update_or_404(
        db, tenant_id=tenant_id, connection_id=connection_id, deleting=True
    )
    # KAN-396: a stale screen never deletes a connection someone just changed.
    check_version(connection.version, if_match, entity_name="IntegrationConnection")
    connection_service.delete_connection(db, connection=connection, confirm=body.confirm, actor_id=principal.user_id)


@router.put("/integrations/connections/{connection_id}/secrets/{slot}", dependencies=[Depends(refuse_under_impersonation)], response_model=SecretSlotRead)
def set_secret(
    connection_id: uuid.UUID,
    slot: SecretSlot,
    body: SecretWriteRequest,
    principal: Principal = Depends(require_write("integration_connections")),
    db: Session = Depends(get_db),
):
    """Write-only, always — the response never carries `value`, only the
    slot's own metadata (rule 2: rotation replaces, it never reads).
    """

    tenant_id = None if _is_platform_admin(principal) else principal.tenant_id
    # KAN-429: the connection row first, as every other write to it, so
    # a secret write and a connection delete always lock in one order.
    connection = connection_service.get_connection_for_update_or_404(
        db, tenant_id=tenant_id, connection_id=connection_id
    )
    ref = connection_service.set_secret(
        db, connection=connection, slot=slot, value=body.secret_value, actor_id=principal.user_id
    )
    return SecretSlotRead.model_validate(ref, from_attributes=True)


@router.delete("/integrations/connections/{connection_id}/secrets/{slot}", dependencies=[Depends(refuse_under_impersonation)], status_code=204)
def remove_secret(
    connection_id: uuid.UUID,
    slot: SecretSlot,
    principal: Principal = Depends(require_write("integration_connections")),
    db: Session = Depends(get_db),
):
    tenant_id = None if _is_platform_admin(principal) else principal.tenant_id
    # KAN-429: the connection row first, as every other write to it, so
    # a secret write and a connection delete always lock in one order.
    connection = connection_service.get_connection_for_update_or_404(
        db, tenant_id=tenant_id, connection_id=connection_id
    )
    connection_service.remove_secret(db, connection=connection, slot=slot, actor_id=principal.user_id)


@router.get("/integrations/capabilities/{capability_code}", response_model=CapabilityCheckRead)
def check_capability(
    capability_code: str,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """WP-6 PR-5 — any authenticated user in the tenant may ask this, not
    just a dealer manager: a Sales or Valuation screen needs it to decide
    whether to show a manual-entry banner, and reveals nothing about the
    connection itself (no id, no provider, no status) — never gated by
    the `integration_connections` capability that guards the connection
    detail screen.
    """

    granted = connection_service.tenant_has_capability(
        db, tenant_id=principal.tenant_id, capability_code=capability_code
    )
    return CapabilityCheckRead(capability_code=capability_code, granted=granted)
