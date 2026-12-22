"""The catalogue tree cache (KAN-892; ADR-112 and ADR-023 as amended
2026-12-01): auto-i-dat's structured, brand-level catalogue data, stored once
for every Betrieb — global like the variant master data (ADR-075), no
`tenant_id`.

- `CatalogueTreeSnapshot` — one per (provider, vehicle type, brand): when the
  tree was last fetched and when a fetch was last tried, with how it failed.
- `CatalogueTreeVersion` — one row per version of a snapshot, the provider's
  raw codes and figures as `identapi_parse.parse_catalogue_tree` read them. A
  re-fetch replaces a snapshot's rows in one transaction, so a reader never
  sees half a tree.
- `CatalogueBrandList` — one per (provider, vehicle type): the brand list,
  cached the same way (Anto, 2026-12-01).

Fetched only because a user opened a browse or identified a car (KAN-1289), never by a job, refreshed when
older than 30 days (`services/catalogue_tree.py`). What they hold is provider
data: it never leaves the application except through the browse it serves.
"""

import datetime as dt
import uuid

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, Integer, SmallInteger, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TimestampMixin
from app.core.text_collation import IDENTIFIER_TEXT, text_sort_index_key
from app.core.types import GUID, UTCDateTime
from app.db import Base


class _FetchState:
    """When the cached data was last fetched (`fetched_at`, NULL = never), when
    a fetch was last claimed (`last_attempt_at`: a claim younger than the lease
    means another request is fetching), and how the last failed attempt ended
    (`last_failed_at`, `last_failure` — an exception's class name or
    `empty_tree`, never a provider message)."""

    fetched_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_attempt_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_failed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_failure: Mapped[str | None] = mapped_column(String(64), nullable=True)


class CatalogueTreeSnapshot(_FetchState, PrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "vehicle_catalogue_tree_snapshot"
    __table_args__ = (
        UniqueConstraint(
            "provider_code", "vehicle_kind_code", "brand_key", name="uq_vehicle_catalogue_tree_snapshot_scope"
        ),
    )

    provider_code: Mapped[str] = mapped_column(String(64), nullable=False, info=IDENTIFIER_TEXT)
    # The provider's raw vehicle-type code (`01`), as the code map keys it.
    vehicle_kind_code: Mapped[str] = mapped_column(String(8), nullable=False, info=IDENTIFIER_TEXT)
    # The brand as asked, spacing collapsed and case-folded: the key a browse finds it by.
    brand_key: Mapped[str] = mapped_column(String(120), nullable=False, info=IDENTIFIER_TEXT)
    # The brand as the provider spelt it in the last tree stored (the asked spelling until then).
    brand: Mapped[str] = mapped_column(String(120), nullable=False)
    version_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # How long the last stored fetch took, provider request and parse (ms) — the
    # figure ADR-112's amendment records for a big brand on staging.
    fetch_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # KAN-917: the request shape the stored tree answers (`catalogue_tree.TREE_SHAPE`).
    # A tree of an older shape is stale whatever its age — asked again on the
    # next open, still served while that fetch fails. 1 = brand, type and
    # language; 2 = with the provider's model generations.
    tree_shape: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("1"),
        comment="the request shape the stored tree answers (KAN-917); an older shape is stale",
    )


class CatalogueTreeVersion(PrimaryKeyMixin, Base):
    __tablename__ = "vehicle_catalogue_tree_version"
    __table_args__ = (
        Index("ix_vehicle_catalogue_tree_version_model_group", "snapshot_id", "model_group_key"),
        Index("ix_vehicle_catalogue_tree_version_fuel", "snapshot_id", "fuel_code"),
        Index("ix_vehicle_catalogue_tree_version_kw", "snapshot_id", "kw"),
        Index("ix_vehicle_catalogue_tree_version_fz_key", "snapshot_id", "fz_key"),
    )

    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("vehicle_catalogue_tree_snapshot.id", ondelete="CASCADE"), nullable=False
    )
    fz_key: Mapped[str] = mapped_column(String(32), nullable=False, info=IDENTIFIER_TEXT)
    vehicle_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Raw codes are as wide as the code map's `provider_code` (32): a wider
    # value is refused by the store, which ends the claim as a failed attempt.
    vehicle_type_nr: Mapped[str | None] = mapped_column(String(32), nullable=True, info=IDENTIFIER_TEXT)
    brand_nr: Mapped[str | None] = mapped_column(String(32), nullable=True, info=IDENTIFIER_TEXT)
    model_search: Mapped[str | None] = mapped_column(String(120), nullable=True)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    model_fr: Mapped[str | None] = mapped_column(String(200), nullable=True)
    model_group_key: Mapped[str | None] = mapped_column(String(32), nullable=True, info=IDENTIFIER_TEXT)
    model_production_year_from: Mapped[int | None] = mapped_column(Integer, nullable=True)
    model_production_year_to: Mapped[int | None] = mapped_column(Integer, nullable=True)
    version: Mapped[str] = mapped_column(Text, nullable=False)
    version_fr: Mapped[str | None] = mapped_column(Text, nullable=True)
    production_from: Mapped[int | None] = mapped_column(Integer, nullable=True)  # YYYYMM
    production_to: Mapped[int | None] = mapped_column(Integer, nullable=True)  # YYYYMM; NULL = in production
    body_code: Mapped[str | None] = mapped_column(String(32), nullable=True, info=IDENTIFIER_TEXT)
    gearbox_code: Mapped[str | None] = mapped_column(String(32), nullable=True, info=IDENTIFIER_TEXT)
    drive_code: Mapped[str | None] = mapped_column(String(32), nullable=True, info=IDENTIFIER_TEXT)
    fuel_code: Mapped[str | None] = mapped_column(String(32), nullable=True, info=IDENTIFIER_TEXT)
    gears: Mapped[int | None] = mapped_column(Integer, nullable=True)
    displacement_ccm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cylinders: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kw: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_kw: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_ps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    doors: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seats: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weight_empty_kg: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weight_total_kg: Mapped[int | None] = mapped_column(Integer, nullable=True)
    type_approval_numbers: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # `[{"year": 2024, "price": 58900}, …]` — the list price per model year.
    catalogue_prices: Mapped[list[dict[str, int]]] = mapped_column(JSON, nullable=False, default=list)
    # KAN-461 PR-4d: the latest model year's price of the history above (`latest_price`'s rules),
    # kept when the tree is stored so the catalogue grid sorts and filters by it.
    latest_list_price: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


# KAN-892 PR-3: the default order of every browse page — model, then version
# under the text sort collation (ADR-190), FzKey last — needs an index in that
# collation; one in the default collation serves no collated ORDER BY.
Index(
    "ix_vehicle_catalogue_tree_version_order",
    CatalogueTreeVersion.__table__.c.snapshot_id,
    text_sort_index_key(CatalogueTreeVersion.__table__.c.model),
    text_sort_index_key(CatalogueTreeVersion.__table__.c.version),
    CatalogueTreeVersion.__table__.c.fz_key,
)


class CatalogueBrandList(_FetchState, PrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "vehicle_catalogue_brand_list"
    __table_args__ = (
        UniqueConstraint("provider_code", "vehicle_kind_code", name="uq_vehicle_catalogue_brand_list_scope"),
    )

    provider_code: Mapped[str] = mapped_column(String(64), nullable=False, info=IDENTIFIER_TEXT)
    vehicle_kind_code: Mapped[str] = mapped_column(String(8), nullable=False, info=IDENTIFIER_TEXT)
    # `[{"name": …, "brandNr": …, "models": [...]}, …]` as the provider listed them.
    items: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False, default=list)
