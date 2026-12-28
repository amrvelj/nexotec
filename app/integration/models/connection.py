"""IntegrationConnection (WP-6 PR-1) — one configured connection to a
provider, dealer-scoped or platform-scoped. Sandbox and production are
always two separate rows, never a flag on one row (Integrations & API
Credentials v0.1, rule 7) — the `environment` column is part of the
natural key precisely so a live tenant's production connection can never
be flipped to sandbox by accident.

`tenant_id` is nullable — most connections are `scope="tenant"`
(auto-i-dat is per-dealer, ADR-013), but a handful are `scope="platform"`
(a messaging/email-relay connection Nexotec itself holds). The check
constraint below ties the two together so the column can never silently
drift out of sync with its own scope.
"""

import datetime as dt
import enum
import uuid

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    case,
    select,
    type_coerce,
)
from sqlalchemy.orm import Mapped, column_property, mapped_column
from sqlalchemy.types import TypeDecorator

from app.core.base import PrimaryKeyMixin, TimestampMixin, VersionedMixin
from app.core.enum_type import StoredEnum
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.integration.errors import ConnectionFailure
from app.integration.models.provider import IntegrationProvider


class ConnectionScope(str, enum.Enum):
    PLATFORM = "platform"
    TENANT = "tenant"


class ConnectionEnvironment(str, enum.Enum):
    SANDBOX = "sandbox"
    PRODUCTION = "production"


class ConnectionStatus(str, enum.Enum):
    CONNECTED = "connected"
    NOT_CONFIGURED = "not_configured"
    ERROR = "error"
    EXPIRED = "expired"
    DISABLED = "disabled"


class IntegrationConnection(PrimaryKeyMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "integration_connection"
    __table_args__ = (
        CheckConstraint(
            # The stored values only since KAN-175 (KAN-86 step 3); both
            # forms between step 2 and step 3 (app/core/enum_type.py).
            "(scope = 'platform' AND tenant_id IS NULL) OR (scope = 'tenant' AND tenant_id IS NOT NULL)",
            name="ck_integration_connection_scope_tenant_id",
        ),
        # NULL is not equal to NULL in a SQL unique constraint, so this
        # does not by itself prevent two platform-scoped duplicates for
        # the same (provider, environment) — that case is rare, always
        # platform_admin-authored, and checked at the service layer
        # instead (services/connections.py::create_connection). It DOES
        # fully enforce the common, dealer-authored case: one tenant can
        # never hold two connections to the same provider in the same
        # environment.
        # A unique index, as the migration created it (ae20d82b02f4): Postgres
        # reports a violation under the index name, which
        # services/connections.py maps to the 409 (KAN-170).
        Index(
            "uq_integration_connection_tenant_provider_env", "tenant_id", "provider_id", "environment", unique=True
        ),
    )

    provider_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("integration_provider.id"), nullable=False, index=True
    )
    scope: Mapped[ConnectionScope] = mapped_column(
        StoredEnum(ConnectionScope, length=16), nullable=False
    )
    # No TenantScopedMixin: that mixin forces NOT NULL, which a
    # platform-scoped connection must not have (see the check constraint).
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    # KAN-1239: rule 2's three-column pattern for the Betrieb, so the platform
    # grid's «Betrieb» column sorts on the server: the platform context's
    # dealership legal name, copied when the connection is created and
    # refreshed by the nightly `integration.dealership_labels` job (read
    # through `app.platform.public`). NULL on a platform-scoped connection,
    # and on one whose Betrieb was not found when it was copied.
    tenant_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    tenant_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    environment: Mapped[ConnectionEnvironment] = mapped_column(
        StoredEnum(ConnectionEnvironment, length=16), nullable=False
    )
    # Non-secret only — endpoint URLs, contact/branch/mandant numbers,
    # and (A-9) an optional "retentionMode" key, default "full_cache" when
    # absent, so a future reversal to lazy caching is a config value, not
    # a rebuild.
    config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[ConnectionStatus] = mapped_column(
        StoredEnum(ConnectionStatus, length=16),
        nullable=False,
        default=ConnectionStatus.NOT_CONFIGURED,
    )
    last_verified_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # The last failed «Test connection» twice (KAN-1637): in our technical
    # words, read by Nexotec staff only, and by its kind, from which the
    # dealer's screen says what failed and what to do. Both cleared by a test
    # that passes; a failure from before KAN-1637 has no kind.
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_failure: Mapped[ConnectionFailure | None] = mapped_column(
        StoredEnum(ConnectionFailure, length=32), nullable=True
    )
    # A contract/certificate expiry the dealer manager counts down against
    # (ADR-025's T-30/14/7 warnings need something to count from — no
    # table in the original 5-table model carried one). Nullable: most
    # secret slots (a plain password, an AES key) don't expire on a timer.
    expires_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    rotated_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # KAN-222 (FR-A-21): the site a connection serves — an AutoScout24 branch
    # number is per location. Rule 2's three-column pattern: the platform
    # context's location id (never a foreign key), its name as copied at
    # binding time, and when that copy was last refreshed (the nightly
    # `integration.location_labels` job). NULL = the whole Betrieb.
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the platform context (Location.id). No DB-level FK."
    )
    location_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    location_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # KAN-217 PR-8: a `meta_whatsapp` connection's webhook verify
    # token — generated by Nexotec, shown to the manager to copy into the
    # Meta app, compared on Meta's GET challenge. Not a credential: it only
    # answers that challenge (an echo), every report is checked by the App
    # Secret's signature. NULL on every other provider.
    webhook_verify_token: Mapped[str | None] = mapped_column(String(64), nullable=True)


class ProviderCodeSortKey(TypeDecorator[str]):
    """A provider code is an identifier (`auto_i_dat`), so its sort keeps byte
    order rather than the word collation (ADR-190; `is_plain_text_column` is
    False for a TypeDecorator)."""

    impl = String
    cache_ok = True


# KAN-1239: the platform grid's «Anbieter» column shows the provider's code,
# which lives on `integration_provider` (this context's own table). Worked out
# on read, never stored on the connection; deferred, so no other read loads it.
IntegrationConnection.grid_provider_code = column_property(  # type: ignore[attr-defined]
    type_coerce(
        select(IntegrationProvider.provider_code)
        .where(IntegrationProvider.id == IntegrationConnection.provider_id)
        .correlate_except(IntegrationProvider)
        .scalar_subquery(),
        ProviderCodeSortKey(),
    ).label("grid_provider_code"),
    deferred=True,
)


# KAN-1243: «Status» and «Umgebung» sort by a rank, as the other grids sort a
# status (Valuations, Sales, Users), never by the stored English code. Status:
# the connections that need attention first when ascending — failing, expired,
# not set up — then the ones switched off on purpose, the healthy ones last.
# Environment: production before sandbox (the live connection first; a label
# would order differently in each UI language). Worked out on read, deferred.
CONNECTION_STATUS_RANK: dict[ConnectionStatus, int] = {
    ConnectionStatus.ERROR: 1,
    ConnectionStatus.EXPIRED: 2,
    ConnectionStatus.NOT_CONFIGURED: 3,
    ConnectionStatus.DISABLED: 4,
    ConnectionStatus.CONNECTED: 5,
}
CONNECTION_ENVIRONMENT_RANK: dict[ConnectionEnvironment, int] = {
    ConnectionEnvironment.PRODUCTION: 1,
    ConnectionEnvironment.SANDBOX: 2,
}

IntegrationConnection.grid_status_rank = column_property(  # type: ignore[attr-defined]
    type_coerce(
        case(
            *((IntegrationConnection.status == status, rank) for status, rank in CONNECTION_STATUS_RANK.items()),
            else_=len(CONNECTION_STATUS_RANK) + 1,
        ),
        Integer(),
    ).label("grid_status_rank"),
    deferred=True,
)
IntegrationConnection.grid_environment_rank = column_property(  # type: ignore[attr-defined]
    type_coerce(
        case(
            *(
                (IntegrationConnection.environment == environment, rank)
                for environment, rank in CONNECTION_ENVIRONMENT_RANK.items()
            ),
            else_=len(CONNECTION_ENVIRONMENT_RANK) + 1,
        ),
        Integer(),
    ).label("grid_environment_rank"),
    deferred=True,
)
