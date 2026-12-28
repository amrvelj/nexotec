"""IntegrationProvider CRUD (WP-6 PR-1) — platform-staff-maintained
catalogue, same posture as `app.vehicle.services.catalogue_admin`'s own
`Brand` CRUD (versioned, If-Match, platform_admin only at the API layer).
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.core.text_collation import TextSortKey
from app.integration.models.connection import ConnectionEnvironment, IntegrationConnection
from app.integration.models.provider import IntegrationProvider
from app.integration.schemas.provider import ProviderCreate, ProviderUpdate
from app.integration.services.demo_providers import hidden_from_dealers


def get_provider_or_404(db: Session, provider_id: uuid.UUID) -> IntegrationProvider:
    provider = db.get(IntegrationProvider, provider_id)
    if provider is None:
        raise NotFoundError(f"Integration provider {provider_id} was not found.")
    return provider


def get_provider_for_update_or_404(db: Session, provider_id: uuid.UUID) -> IntegrationProvider:
    """KAN-429: the provider PATCH loads the row locked until it commits, so
    two saves sent with the same If-Match run one after the other and the
    second is refused as stale (FOR NO KEY UPDATE: connections referencing
    the provider are not blocked)."""

    provider = db.scalar(
        select(IntegrationProvider).where(IntegrationProvider.id == provider_id).with_for_update(key_share=True)
    )
    if provider is None:
        raise NotFoundError(f"Integration provider {provider_id} was not found.")
    return provider


def list_providers(db: Session, *, for_dealer: bool) -> list[IntegrationProvider]:
    """The catalogue; `for_dealer` leaves out the demo provider where a dealer
    is never shown it (KAN-1637)."""

    rows = db.scalars(
        select(IntegrationProvider).order_by(TextSortKey(IntegrationProvider.display_name), IntegrationProvider.id)
    )
    return [row for row in rows if not (for_dealer and hidden_from_dealers(row.provider_code))]


def require_provider_shown_to_dealers(db: Session, provider_id: uuid.UUID) -> None:
    """404 for a provider a dealer is never shown, the same as for one that
    does not exist (KAN-1637)."""

    if hidden_from_dealers(get_provider_or_404(db, provider_id).provider_code):
        raise NotFoundError(f"Integration provider {provider_id} was not found.")


def create_provider(db: Session, *, data: ProviderCreate) -> IntegrationProvider:
    existing = db.scalar(select(IntegrationProvider).where(IntegrationProvider.provider_code == data.provider_code))
    if existing is not None:
        raise ConflictError(f"Provider code '{data.provider_code}' already exists.")
    provider = IntegrationProvider(**data.model_dump())
    db.add(provider)
    db.commit()
    db.refresh(provider)
    return provider


def update_provider(db: Session, *, provider: IntegrationProvider, data: ProviderUpdate) -> IntegrationProvider:
    changes = data.model_dump(exclude_unset=True)
    if changes.get("supports_sandbox") is False and provider.supports_sandbox:
        # KAN-741: the other way into a sandbox connection on a provider without
        # one. Its sandbox connections are deleted first (by the Betriebe that
        # hold them, or by platform staff), never silently left unusable.
        held = db.scalar(
            select(func.count())
            .select_from(IntegrationConnection)
            .where(
                IntegrationConnection.provider_id == provider.id,
                IntegrationConnection.environment == ConnectionEnvironment.SANDBOX,
            )
        )
        if held:
            raise ConflictError(
                f"{held} sandbox connection(s) to '{provider.provider_code}' still exist; delete them first.",
                details={"reason": "provider_sandbox_connections_exist", "count": held},
            )
    for field, value in changes.items():
        setattr(provider, field, value)
    provider.version += 1
    db.commit()
    db.refresh(provider)
    return provider
