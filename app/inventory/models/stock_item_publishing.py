"""Marketplace publishing (WP-7 PR-8, ADR-062). Three channels — never
more, never generic: AutoScout24 (AS24i v34.0, a file/FTP interface with
full-delivery semantics — an object no longer transmitted is DELETED at
the marketplace, statistics and URL included), Carmarket, Autolina.
"""

import datetime as dt
import enum
import uuid

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy import false as sa_false
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, VersionedMixin, utcnow
from app.core.enum_type import StoredEnum
from app.core.types import GUID, UTCDateTime
from app.db import Base


class MarketplaceChannel(str, enum.Enum):
    AUTOSCOUT24 = "autoscout24"
    CARMARKET = "carmarket"
    AUTOLINA = "autolina"


class PublishingState(str, enum.Enum):
    NOT_PUBLISHED = "not_published"
    PUBLISHED = "published"


class TransmissionStatus(str, enum.Enum):
    """Independent of `state` (ADR-054's own orthogonal-axes pattern):
    `state` is the dealer's INTENT ("I want this published"); this is
    whether the last attempt to tell the marketplace actually succeeded.
    Conflating the two is exactly how the pre-KAN-27 code showed
    "published" the instant a DB flag flipped, with nothing having left
    the building. `TRANSMITTED` means the feed file was successfully
    delivered — AS24i confirms import success only by a later, async
    emailed report (Schnittstellenbeschrieb v34 §3.4) that this codebase
    does not ingest, so `TRANSMITTED` is honestly "we delivered a
    complete, valid file," never "the marketplace confirmed it live."
    """

    PENDING = "pending"
    TRANSMITTED = "transmitted"
    FAILED = "failed"


# Per-channel title display limits — the field itself stores up to 500
# characters (zusatztitel), but only this many show on the channel's own
# results list. Not enforced as a DB constraint: it's a live counter the
# UI shows, never a hard validation rule.
TITLE_DISPLAY_LIMITS: dict[MarketplaceChannel, int] = {
    MarketplaceChannel.AUTOSCOUT24: 125,
    MarketplaceChannel.CARMARKET: 80,
    MarketplaceChannel.AUTOLINA: 100,
}

MAX_ADDITIONAL_MEDIA = 15  # + 1 main = 16 total


class StockItemMedia(PrimaryKeyMixin, TenantScopedMixin, Base):
    """Position 1 IS the main image — deliberately no separate `is_main`
    flag (it would drift out of sync with position on reorder)."""

    __tablename__ = "stock_item_media"
    __table_args__ = (
        UniqueConstraint("stock_item_id", "position", name="uq_stock_item_media_stock_item_id_position"),
        # The 1..16 range is enforced in services/publishing.py, not a DB
        # CHECK constraint — reorder_media's own two-phase renumbering
        # (escaping the unique constraint via a temporary out-of-range
        # value) needs positions to be able to pass through values outside
        # 1..16 transiently, which a CHECK constraint (always immediate,
        # never deferrable, on either Postgres or SQLite) would forbid.
    )

    # Overrides TenantScopedMixin's bare column with the owner comment rule 2
    # asks for, as the migration that created the table wrote it (KAN-170).
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True, comment="Owned by the platform context (Dealership.id). No DB-level FK."
    )
    stock_item_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("stock_item.id"), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    # No upload/hosting mechanism built here (same posture as
    # Dealership.logo_url) — an external reference only.
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)


class StockItemPublishing(PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "stock_item_publishing"
    __table_args__ = (
        UniqueConstraint("stock_item_id", "channel", name="uq_stock_item_publishing_stock_item_id_channel"),
    )

    # Overrides TenantScopedMixin's bare column with the owner comment rule 2
    # asks for, as the migration that created the table wrote it (KAN-170).
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True, comment="Owned by the platform context (Dealership.id). No DB-level FK."
    )
    stock_item_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("stock_item.id"), nullable=False, index=True)
    channel: Mapped[MarketplaceChannel] = mapped_column(StoredEnum(MarketplaceChannel, length=16), nullable=False)
    state: Mapped[PublishingState] = mapped_column(
        StoredEnum(PublishingState, length=16), nullable=False, default=PublishingState.NOT_PUBLISHED
    )
    zusatztitel: Mapped[str | None] = mapped_column(String(500), nullable=True)
    bemerkungen: Mapped[str | None] = mapped_column(Text, nullable=True)
    zustandsbeschreibung: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Internal only: the dealer's own note, visible to the Betrieb and never
    # sent in the listing.
    haendlerbemerkungen: Mapped[str | None] = mapped_column(Text, nullable=True)
    youtube_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    pdf_document_ref: Mapped[str | None] = mapped_column(String(500), nullable=True)
    last_published_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # KAN-27 — set only by services/marketplace_transmission.py, never by
    # publish()/unpublish() themselves (those only ever change `state`,
    # the dealer's intent). PENDING until the first transmission attempt.
    transmission_status: Mapped[TransmissionStatus] = mapped_column(
        StoredEnum(TransmissionStatus, length=16), nullable=False, default=TransmissionStatus.PENDING
    )
    last_transmission_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_attempted_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # KAN-718: the last feed the channel's marketplace accepted holds this
    # listing — under full delivery it is live there, whatever `state` says,
    # until a later delivered feed omits it. Set only by
    # services/marketplace_transmission.py: true for every listing of a
    # delivered feed, false for every other row of that Betrieb and channel
    # (an empty feed included). `transmission_status` is the last attempt's
    # outcome; this is what the marketplace holds.
    at_marketplace: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_false()
    )
