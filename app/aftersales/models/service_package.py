"""The service catalogue (KAN-818, AS1-15; build slice 1, section 3.10;
rulings 174, 176, 182, 183; checks 44, 45, 46).

Two tables, both Aftersales' own (the screen is in Dealer Administration,
A-RULE-0; the data is Aftersales', `aftersales.md`):

- `service_package` — a named piece of work: a name typed once with an
  optional translation per language (ruling 176), active or inactive, and a
  `version` — the package is the aggregate, its positions are unversioned
  child rows written with it.
- `service_package_position` — what a package holds: **labour** with a
  fixed time and a labour category, and «check needed»; **text**; or — slice 2,
  section 3.10 (KAN-964 PR-6) — an **article** and its quantity, naming Parts'
  article by rule 2's three-column pattern (number and name beside it).

**Time** (ruling 183): typed in the Betrieb's unit — hours, or work units
with the work units per hour in force — and kept with that unit and that
number, as a workshop position keeps them (check 48): a later change of
the setting changes no package.

**A package is copied onto a job, never linked** (section 10; check 45):
no workshop position names the package it came from. A package is never
deleted — it is set inactive, and an inactive package is not offered.
It holds no price of its own: its labour is priced at the rate that applies
on the order, and its article at the price of that day (slice 2, 3.10; check 151).

Nexotec ships no package (ruling 174): a package carries times, and Nexotec
ships no figure.
"""

import datetime as dt
import enum
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Boolean, CheckConstraint, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.aftersales.models.service_order import TIME_TYPE, WORK_UNITS_PER_HOUR_TYPE, LabourTimeUnit
from app.aftersales.models.work_needs import NeedsMixin, needs_checks
from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, VersionedMixin
from app.core.enum_type import StoredEnum
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.types import GUID, UTCDateTime
from app.db import Base

PACKAGE_NAME_LENGTH = 200
POSITION_TEXT_LENGTH = 1000
CATEGORY_LABEL_LENGTH = 200
# KAN-964 PR-6: as the order's article line keeps them (`service_order_position`).
ARTICLE_NUMBER_LENGTH = 60
ARTICLE_LABEL_LENGTH = 200
# A quantity in the article's unit, three decimals at most (section 3.1; ADR-261 (1)).
QUANTITY_TYPE = Numeric(12, 3)


class PackagePositionKind(str, enum.Enum):
    """Section 3.10: labour positions with a fixed time, text positions and —
    slice 2 (KAN-964 PR-6) — article positions with a quantity."""

    LABOUR = "labour"
    TEXT = "text"
    ARTICLE = "article"


# The shape of a position per kind (ADR-133: the migration repeats it as a literal).
POSITION_SHAPE = (
    "(kind = 'labour' AND labour_category_id IS NOT NULL AND time_quantity IS NOT NULL "
    "AND time_quantity > 0 AND time_unit IS NOT NULL AND article_id IS NULL AND quantity IS NULL) "
    "OR (kind = 'text' AND labour_category_id IS NULL AND time_quantity IS NULL AND NOT check_needed "
    "AND article_id IS NULL AND quantity IS NULL) "
    "OR (kind = 'article' AND labour_category_id IS NULL AND time_quantity IS NULL AND NOT check_needed "
    "AND article_id IS NOT NULL AND article_number IS NOT NULL AND article_label IS NOT NULL "
    "AND article_label_refreshed_at IS NOT NULL AND quantity IS NOT NULL AND quantity > 0)"
)


class ServicePackage(NeedsMixin, PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    """KAN-1389 (slice 6, 3.1; ADR-517): the package also carries what its work needs — a
    technician type, qualifications (`ServicePackageQualification`), a workplace type or «kein
    Arbeitsplatz nötig» — copied onto a job with its positions, never linked."""

    __tablename__ = "service_package"
    __table_args__ = needs_checks("service_package")

    name: Mapped[str] = mapped_column(String(PACKAGE_NAME_LENGTH), nullable=False)
    # Ruling 176: {language: name} for the languages given; none means «as typed».
    name_translations: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ServicePackagePosition(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "service_package_position"
    __table_args__ = (
        CheckConstraint(POSITION_SHAPE, name="ck_service_package_position_shape"),
    )

    package_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_package.id"), nullable=False, index=True)
    sort_index: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[PackagePositionKind] = mapped_column(StoredEnum(PackagePositionKind, length=16), nullable=False)
    text: Mapped[str] = mapped_column(String(POSITION_TEXT_LENGTH), nullable=False)

    # Labour only: the category it is priced in (platform's master data, D-A-19) — rule 2's
    # three-column pattern; the label is refreshed nightly (`aftersales.package_labels`).
    labour_category_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (LabourRateCategory.id). No DB-level FK."
    )
    labour_category_label: Mapped[str | None] = mapped_column(String(CATEGORY_LABEL_LENGTH), nullable=True)
    labour_category_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    # The fixed time as typed, with the unit and the work units per hour it was typed with (ruling 183).
    time_quantity: Mapped[Decimal | None] = mapped_column(TIME_TYPE, nullable=True)
    time_unit: Mapped[LabourTimeUnit | None] = mapped_column(StoredEnum(LabourTimeUnit, length=16), nullable=True)
    work_units_per_hour: Mapped[Decimal | None] = mapped_column(WORK_UNITS_PER_HOUR_TYPE, nullable=True)

    # «Prüfung nötig» (section 3.6): a labour position whose work gets a second look.
    check_needed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Article only (KAN-964 PR-6; slice 2, section 3.10): Parts' article by rule 2's three-column
    # pattern — its name is the label, its number beside it; refreshed nightly
    # (`aftersales.package_labels`) — and the quantity in the article's unit.
    article_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the parts context (Article.id). No DB-level FK."
    )
    article_number: Mapped[str | None] = mapped_column(
        String(ARTICLE_NUMBER_LENGTH), nullable=True, info=IDENTIFIER_TEXT
    )
    article_label: Mapped[str | None] = mapped_column(String(ARTICLE_LABEL_LENGTH), nullable=True)
    article_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(QUANTITY_TYPE, nullable=True)
