"""The article at a location (KAN-963; Aftersales build slice 2, sections 3.1 and 5; ADR-261
(3), ADR-267 (2) and (6)).

Three tables, each naming the Betrieb's location through Parts' **own** row for it:

- **`parts_location`** — one row per Betrieb and location (platform's `Location.id` with its
  label and stamp: the three-column pattern of rule 2, once — ADR-267 (2)). It comes into being
  the first time an article keeps a price or shelf data for the location; every other Parts
  table that names a location points at this row. One label is refreshed nightly
  (`parts.location_labels`), one reference is reconciled.
- **`parts_article_location`** — the shelf row: «per stock article and location: minimum,
  target, storage place, preferred supplier» (section 5). A row exists exactly where a stock
  article is kept, so the storage place is never missing (check 197); minimum and target are
  levels — zero or above, the target not below the minimum, none when not set («no minimum:
  no stock suggestion»). The preferred supplier is Parts' own supplier row (ADR-267 (1)).
  Nothing reads these before the shelf arrives (KAN-965).
- **`parts_article_price`** — the article's prices, **append-only** (ADR-261 (3)): a row per
  article, location, kind and `sequence`; no row ever changes and the price in force is the
  one with the highest sequence. An `amount` of none says «no such price from here on». A
  purchase price is always net; a list price and a price set by hand keep whether they were
  typed net or with VAT (`entered`; P7, ruling 189). Each row carries when and by whom —
  the name frozen as it was (section 3.1: «with date and name»).

`sequence` and not the time orders the rows: writers of one article are serialised by its row
lock, but their clocks are not one clock.
"""

import datetime as dt
import enum
import uuid
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TimestampMixin, utcnow
from app.core.enum_type import StoredEnum
from app.core.money import PriceEntry
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.parts.models.supplier import LABEL_LENGTH
from app.parts.models.tenancy import PartsTenantMixin

STORAGE_PLACE_LENGTH = 100


class PriceKind(str, enum.Enum):
    PURCHASE = "purchase"
    LIST = "list"
    MANUAL = "manual"


class PartsLocation(PrimaryKeyMixin, PartsTenantMixin, TimestampMixin, Base):
    __tablename__ = "parts_location"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_location_id_tenant_id"),
        # One row per Betrieb and location — made under the Betrieb's master-data lock.
        UniqueConstraint("tenant_id", "location_id", name="uq_parts_location_tenant_location"),
    )

    location_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True, comment="Owned by the platform context (Location.id). No DB-level FK."
    )
    # The location's name as platform had it at the stamp; refreshed nightly, never typed here.
    location_label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    location_label_refreshed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)


class ArticleLocation(PrimaryKeyMixin, PartsTenantMixin, TimestampMixin, Base):
    """Where a stock article is kept at one location. Part of the article: it changes with the
    article's version, never on its own."""

    __tablename__ = "parts_article_location"
    __table_args__ = (
        UniqueConstraint("article_id", "parts_location_id", name="uq_parts_article_location_article_location"),
        ForeignKeyConstraint(
            ["article_id", "tenant_id"],
            ["parts_article.id", "parts_article.tenant_id"],
            name="fk_parts_article_location_article",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["parts_location_id", "tenant_id"],
            ["parts_location.id", "parts_location.tenant_id"],
            name="fk_parts_article_location_location",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["preferred_supplier_id", "tenant_id"],
            ["parts_supplier.id", "parts_supplier.tenant_id"],
            name="fk_parts_article_location_preferred_supplier",
            ondelete="RESTRICT",
        ),
        CheckConstraint("storage_place <> ''", name="ck_parts_article_location_storage_place"),
        CheckConstraint("minimum IS NULL OR minimum >= 0", name="ck_parts_article_location_minimum"),
        CheckConstraint("target IS NULL OR target >= 0", name="ck_parts_article_location_target"),
        # Check 197: the target is not below the minimum.
        CheckConstraint(
            "minimum IS NULL OR target IS NULL OR target >= minimum",
            name="ck_parts_article_location_target_not_below_minimum",
        ),
    )

    article_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    parts_location_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    # A typed text (decision 93).
    storage_place: Mapped[str] = mapped_column(String(STORAGE_PLACE_LENGTH), nullable=False)
    # Levels in the stock unit, at the quantity's scale (ADR-261 (1), (4)); none: not set.
    minimum: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    target: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    preferred_supplier_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)


class ArticlePrice(PrimaryKeyMixin, PartsTenantMixin, Base):
    """One price an article had from `created_at` on. Never updated, never deleted."""

    __tablename__ = "parts_article_price"
    __table_args__ = (
        # Also the index the price in force is read by.
        UniqueConstraint(
            "article_id",
            "parts_location_id",
            "kind",
            "sequence",
            name="uq_parts_article_price_article_location_kind_sequence",
        ),
        ForeignKeyConstraint(
            ["article_id", "tenant_id"],
            ["parts_article.id", "parts_article.tenant_id"],
            name="fk_parts_article_price_article",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["parts_location_id", "tenant_id"],
            ["parts_location.id", "parts_location.tenant_id"],
            name="fk_parts_article_price_location",
            ondelete="RESTRICT",
        ),
        CheckConstraint("sequence >= 1", name="ck_parts_article_price_sequence"),
        CheckConstraint("amount IS NULL OR amount >= 0", name="ck_parts_article_price_amount"),
        # A purchase price is always net and says nothing; a list price and a price by hand
        # say how they were typed; «none from here on» has nothing to say it about.
        CheckConstraint(
            "(entered IS NULL) = (kind = 'purchase' OR amount IS NULL)", name="ck_parts_article_price_entered"
        ),
    )

    article_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    parts_location_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    kind: Mapped[PriceKind] = mapped_column(StoredEnum(PriceKind, length=16), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    # Per stock unit, as typed (ADR-261 (2)); none: no such price from here on.
    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    entered: Mapped[PriceEntry | None] = mapped_column(StoredEnum(PriceEntry, length=8), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    # Frozen as it was when the price was entered; never refreshed.
    created_by_name: Mapped[str | None] = mapped_column(String(LABEL_LENGTH), nullable=True)
