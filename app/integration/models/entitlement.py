"""IntegrationEntitlement (WP-6 PR-1) — what a connection is actually
permitted to do, per capability. `source` distinguishes a value the
gateway itself observed by probing the provider (`probed`, PR-2's
`/test` action) from one a human declared in the UI ahead of a probe
(`declared`) — PR-5's degradation logic reads this table, never a
provider account's raw permission bits directly.
"""

import datetime as dt
import enum
import uuid

from sqlalchemy import Boolean, ForeignKey, Index, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TimestampMixin
from app.core.enum_type import StoredEnum
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.types import GUID, UTCDateTime
from app.db import Base


class EntitlementSource(str, enum.Enum):
    PROBED = "probed"
    DECLARED = "declared"


class IntegrationEntitlement(PrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "integration_entitlement"
    __table_args__ = (
        # A unique index, as the migration created it (ae20d82b02f4; KAN-170).
        Index("uq_integration_entitlement_connection_capability", "connection_id", "capability_code", unique=True),
    )

    connection_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("integration_connection.id"), nullable=False, index=True
    )
    capability_code: Mapped[str] = mapped_column(String(64), nullable=False)
    granted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[EntitlementSource] = mapped_column(
        StoredEnum(EntitlementSource, length=16), nullable=False
    )
    checked_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)


class ProbeOutcome(str, enum.Enum):
    """What one licence-option probe of «Test connection» came to (KAN-918).
    `declined` is the provider refusing the request (403, 400, 422): the
    identAPI documents no refusal as "not licensed", so it is "could not be
    checked", never `granted = False`."""

    GRANTED = "granted"
    DECLINED = "declined"
    FAILED = "failed"


class IntegrationEntitlementProbe(PrimaryKeyMixin, TimestampMixin, Base):
    """The last probe of one licence option on one connection (KAN-918), kept
    apart from `IntegrationEntitlement`: the entitlement is the fact the
    application acts on, this is what «Test connection» shows — a declined
    probe records its outcome here and leaves the entitlement as it was.
    `provider_error` is the provider's identifier only (json:api `title`),
    never its free text."""

    __tablename__ = "integration_entitlement_probe"
    __table_args__ = (
        Index(
            "uq_integration_entitlement_probe_connection_capability", "connection_id", "capability_code", unique=True
        ),
    )

    connection_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("integration_connection.id"), nullable=False)
    capability_code: Mapped[str] = mapped_column(String(64), nullable=False, info=IDENTIFIER_TEXT)
    outcome: Mapped[ProbeOutcome] = mapped_column(StoredEnum(ProbeOutcome, length=16), nullable=False)
    http_status: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    provider_error: Mapped[str | None] = mapped_column(String(120), nullable=True)
    probed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
