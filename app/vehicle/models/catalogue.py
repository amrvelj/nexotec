"""The catalogue layer (WP-5 PR-1): what a model variant *is*, independent of
any physical car and independent of any provider.

The single idea this file rests on: auto-i-dat's FzKey identifies a model
variant such as "Alfa Romeo Giulietta 1.4 TB Progression", not a car.
Thousands of physical vehicles (app.vehicle.models.vehicle_mdm.VehicleMdm,
PR-3) share one ModelVariant row. None of these tables reference a
physical vehicle at all — that link runs the other way, from
VehicleMdm.catalogue_variant_id here.

All tables here are global (no tenant_id) — a model variant is not owned by
a dealer, same reasoning as the shipped Vehicle table's own "a VIN is
decoded manufacturer data" note. No provider code appears in any column
here: PR-2's provider tables (`app/vehicle/models/provider.py` — the
entity refs, the code map, and since KAN-83 each variant's recorded raw
codes) are the only place a raw provider code is allowed to exist, and
application code reads through them, never around them.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import DECIMAL, Boolean, Date, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, VersionedMixin
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.types import GUID
from app.db import Base
from app.vehicle.models.spec_block import VehicleSpecBlock


class Brand(PrimaryKeyMixin, VersionedMixin, TimestampMixin, Base):
    """Our own brand list, our own spelling and grouping — too
    high-cardinality to fit the reference_list/reference_value shape
    (PRD §Provider abstraction: brand's example row is `alfa-romeo`,
    display "Alfa Romeo"), and unlike reference values a brand has no
    per-language label — a brand name is a proper noun, not translated.
    Versioned like ReferenceValue (PR-8's admin screen edits both) —
    If-Match on every mutation of a versioned entity, per house convention.
    """

    __tablename__ = "vehicle_brand"
    # The migrated shape (74b6c2794698): a unique constraint under Postgres's
    # default name plus a plain index (KAN-170).
    __table_args__ = (UniqueConstraint("code", name="vehicle_brand_code_key"),)

    code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)

    model_groups: Mapped[list["ModelGroup"]] = relationship(back_populates="brand")


class ModelGroup(PrimaryKeyMixin, TimestampMixin, Base):
    """One model line within a brand — e.g. "Giulietta". Groups the
    variants a contact would recognise as "the same car" across trim
    levels and model years.
    """

    __tablename__ = "vehicle_model_group"
    __table_args__ = (UniqueConstraint("brand_id", "name", name="uq_vehicle_model_group_brand_id_name"),)

    brand_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("vehicle_brand.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)

    brand: Mapped[Brand] = relationship(back_populates="model_groups")
    variants: Mapped[list["ModelVariant"]] = relationship(back_populates="model_group")


class ModelVariant(VehicleSpecBlock, PrimaryKeyMixin, VersionedMixin, TimestampMixin, Base):
    """What auto-i-dat's FzKey identifies — e.g. "Giulietta 1.4 TB
    Progression". Descriptive fields here are canonical-taxonomy value_codes
    (reference_value.value_code strings — the same shape the shipped Vehicle
    model uses for its own reference fields), never a raw provider code.

    **The full specification block (ADR-071) is mixed in from
    `VehicleSpecBlock`** — the same ~40-field description carried by the
    configuration (C-C) and the host snapshot (C-F). The five coded fields
    below (`vehicle_kind` … `transmission`) predate that block and stay
    declared here: they are already wired through `resolve_provider_code`
    in `catalogue_sync` and moving them would churn a working path for no
    gain. The drift test treats them as part of this carrier's spec surface
    regardless.

    Provider-mirrored, tenant-scoped content (option list, images, colours)
    lives in `catalogue_mirror.py`; the per-model-year price history lives
    in `VariantPrice` below.
    """

    __tablename__ = "vehicle_model_variant"
    # The catalogue-browse sort keys (d7b3e1c94a02, KAN-161 / U-03).
    __table_args__ = (
        Index("ix_vehicle_model_variant_name", "name"),
        Index("ix_vehicle_model_variant_ps", "ps"),
        Index("ix_vehicle_model_variant_kw", "kw"),
        Index("ix_vehicle_model_variant_displacement_ccm", "displacement_ccm"),
        Index("ix_vehicle_model_variant_base_price", "base_price"),
        Index("ix_vehicle_model_variant_model_year_from", "model_year_from"),
        Index("ix_vehicle_model_variant_updated_at", "updated_at"),
    )

    model_group_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("vehicle_model_group.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    # KAN-931: NULL is an unknown start year (the provider's 0 / missing date), never 0.
    model_year_from: Mapped[int | None] = mapped_column(Integer, nullable=True)
    model_year_to: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Reference-data value_codes — nullable because a freshly-seeded variant
    # (or one entered by hand, FR-V-03) may not have every attribute yet.
    vehicle_kind: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fuel_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    body_style: Mapped[str | None] = mapped_column(String(64), nullable=True)
    drivetrain: Mapped[str | None] = mapped_column(String(64), nullable=True)
    transmission: Mapped[str | None] = mapped_column(String(64), nullable=True)

    model_group: Mapped[ModelGroup] = relationship(back_populates="variants")
    options: Mapped[list["VariantOption"]] = relationship(back_populates="model_variant")
    prices: Mapped[list["VariantPrice"]] = relationship(
        back_populates="model_variant", cascade="all, delete-orphan"
    )
    type_approval_links: Mapped[list["VariantTypeApproval"]] = relationship(
        back_populates="model_variant", cascade="all, delete-orphan"
    )

    # ADR-071 identity tier — the labelling fields every spec-block carrier
    # must produce. On this (type) carrier they are read-only views over the
    # `model_group → brand` structure; on the configuration / snapshot they
    # are denormalised columns/keys captured at capture time. Callers that
    # read these in bulk should eager-load the `model_group → brand` chain
    # (as `app.vehicle.public.get_vehicle_summaries` does).
    @property
    def variant_name(self) -> str:
        return self.name

    @property
    def model_group_name(self) -> str | None:
        return self.model_group.name if self.model_group is not None else None

    @property
    def brand_display_name(self) -> str | None:
        group = self.model_group
        if group is None or group.brand is None:
            return None
        return group.brand.display_name


class VariantOption(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """A factory option offered on a variant. `description` is stored
    exactly as delivered by the provider; since KAN-595 so are the four
    language texts the identAPI sends beside it (`description_de/fr/it/en`).
    Translating provider option strings ourselves stays out of scope (PRD
    §Language and translations): these are the provider's own texts, and the
    option is still not a reference_value.

    **Tenant-partitioned (WP-6 PR-4, retrofitted)**: ADR-013 — licensed
    provider data is tenant-partitioned, never global, and this table
    holds text delivered under one dealer's own auto-i-dat contract. The
    same variant is cached once per dealer who holds it — deliberate
    duplication, the only licence-safe arrangement (there is no shared
    mirror). The table was empty in every environment before this
    retrofit, so no backfill was needed — just this column and its
    composite unique constraint. `Brand`/`ModelGroup`/`ModelVariant`/
    `TypeApproval` stay global: canonical classification and Swiss
    regulatory fact, never licensed text.
    """

    __tablename__ = "vehicle_variant_option"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "model_variant_id", "option_code", name="uq_vehicle_variant_option_tenant_variant_code"
        ),
    )

    model_variant_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("vehicle_model_variant.id"), nullable=False, index=True
    )
    option_code: Mapped[str] = mapped_column(String(64), nullable=False)
    # KAN-211 — the manufacturer's own code (the identAPI's `optionCode`),
    # beside auto-i's key in `option_code`: what the advisor reads off a
    # price list and searches by (Anto, 2026-11-08). NULL where the
    # provider sends none.
    manufacturer_code: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        comment="KAN-211: the manufacturer's option code (identAPI optionCode); option_code is the provider's key.",
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    # KAN-595 — the identAPI delivers the option's name in four languages
    # (`descriptionDe/Fr/It/En`); `description` stays the text in the language
    # asked for, the default every reader falls back to. Provider text as
    # delivered, never translated by us (ADR-044) and never a locale key.
    description_de: Mapped[str | None] = mapped_column(Text, nullable=True)
    description_fr: Mapped[str | None] = mapped_column(Text, nullable=True)
    description_it: Mapped[str | None] = mapped_column(Text, nullable=True)
    description_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    # `Gruppe` (CodeGrpNr 046) — a canonical `option_group` value_code
    # string resolved through `provider_code_map`, not a raw provider code
    # and not a FK (reference data is platform-owned). Drives the
    # option-section grouping (FR-C-06). Was a free string before C-A.
    option_group: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # KAN-211 — the provider's raw group code (the identAPI's `group`), kept
    # so a resolved mapping gap fills `option_group` on every row it left
    # NULL at once (KAN-75's pattern; `apply_resolved_code_to_option_groups`).
    option_group_code: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        comment="KAN-211: the provider's raw option group code; option_group is what it resolves to.",
    )
    price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    # C-A — what C-E (KAN-43) needs. All nullable/defaulted so the existing
    # `catalogue_sync` option upsert keeps working unchanged; C-E teaches
    # that upsert (and the adapter DTO) to populate them.
    is_included: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    """`Inklusiv` — an included option has no price line."""
    is_package: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    """`PackCode` — this option *is* a package; its contents come from
    `OptionenPack` (C-E, via `catalogue_option_relation`)."""
    model_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """Option availability and relations are scoped **per variant per model
    year** by the provider — the same option pair may be compatible in 2024
    and not in 2025. Nullable until C-0 populates it."""

    model_variant: Mapped[ModelVariant] = relationship(back_populates="options")
    equipment_feature_links: Mapped[list["VariantOptionEquipmentFeature"]] = relationship(
        back_populates="variant_option", cascade="all, delete-orphan"
    )


class VariantOptionEquipmentFeature(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """`SuchCode` (CodeGrpNr 045) — the **70 curated equipment features**
    (Navigation, Klima, Leder, Anhängerkupplung, CarPlay …). Comma-separated
    at the provider, so one option carries several — modelled as child rows
    rather than an array column so the set stays queryable (this is the list
    marketplace publishing reads, ADR-062) and portable across the SQLite
    fast lane. `feature_value_code` is a canonical `equipment_feature`
    value_code resolved through `provider_code_map`, never a raw code.

    Tenant-partitioned like its parent `VariantOption` — it is derived from
    the same licensed provider payload (ADR-013).
    """

    __tablename__ = "vehicle_variant_option_equipment_feature"
    __table_args__ = (
        UniqueConstraint(
            "variant_option_id",
            "feature_value_code",
            name="uq_vehicle_variant_option_equipment_feature_option_feature",
        ),
    )

    variant_option_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("vehicle_variant_option.id"), nullable=False, index=True
    )
    feature_value_code: Mapped[str] = mapped_column(String(64), nullable=False)

    variant_option: Mapped[VariantOption] = relationship(back_populates="equipment_feature_links")


class VariantOptionRelation(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """`OptionenAusschluss` (excludes) / `OptionenPack` (contains) / `Aktion`
    (CodeGrpNr 047 — the remaining `option_relation_type` values, e.g.
    `price_in_combination_with`, `becomes_standard_with`) — a directed
    relation between two options on the same variant and model year.

    **ADR-072: stored and shown, never enforced.** FR-C-06's own example —
    "contained in Pack Family · excludes Sportsitze · CHF 400 in
    combination with Klimaautomat · becomes standard with …" — is exactly
    what this table renders; a conflicting selection warns the advisor, it
    never blocks the selection.

    `model_variant_id`/`model_year` are carried here too, not just derived
    by joining through `from_option`/`to_option`: the configurator's own
    read pattern is "every relation for the variant+year I'm showing", and
    `VariantOption` itself documents that availability and relations are
    scoped per (variant, model year) — this table's own primary query
    never needs a two-hop join to answer it.

    Tenant-partitioned like `VariantOption`/`VariantOptionEquipmentFeature`
    (ADR-013): both ends are this dealer's own synced options, licensed
    provider content exactly like the options they relate.
    """

    __tablename__ = "vehicle_variant_option_relation"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "from_option_id", "to_option_id", "relation_type",
            name="uq_vehicle_variant_option_relation_natural_key",
        ),
    )

    model_variant_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("vehicle_model_variant.id"), nullable=False, index=True
    )
    model_year: Mapped[int] = mapped_column(Integer, nullable=False)
    from_option_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("vehicle_variant_option.id"), nullable=False, index=True
    )
    to_option_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("vehicle_variant_option.id"), nullable=False, index=True
    )
    # A canonical `option_relation_type` value_code (platform reference
    # data, a3d9c1e58f27), resolved through `provider_code_map` like every
    # other coded field — never a raw provider code.
    relation_type: Mapped[str] = mapped_column(String(64), nullable=False)
    # Only populated for `relation_type == "price_in_combination_with"`
    # (FR-C-06's "CHF 400 in combination with Klimaautomat") — null for
    # every other relation_type.
    price_in_combination: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)


class VariantPrice(PrimaryKeyMixin, TimestampMixin, Base):
    """The new-car list price of a variant **per model year** — `FahrzeugePreise`.

    `Fahrzeuge` returns only `LetzterNP` (the last new price); `FahrzeugeMatch`
    (C-D) will not run without a Neupreis and it must be the price **for that
    car's model year** — a match against the wrong year's price returns a
    plausible wrong car rather than an error.

    **Global**, matching `ModelVariant`: a manufacturer list price per model
    year is factual catalogue data, not the licensed option text that makes
    `VariantOption` tenant-partitioned.

    Whether every year of every variant is seeded up front or filled lazily
    on first identification (PRD Q-C-1) is a C-0 / C-D decision — this shape
    supports both.
    """

    __tablename__ = "vehicle_variant_price"
    __table_args__ = (
        UniqueConstraint("model_variant_id", "model_year", name="uq_vehicle_variant_price_variant_year"),
    )

    model_variant_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("vehicle_model_variant.id"), nullable=False, index=True
    )
    model_year: Mapped[int] = mapped_column(Integer, nullable=False)
    new_price: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    price_is_net: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    """`NettoPreis` — stored as delivered (Q-C-6), converted only for display."""
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="provider")
    """`provider` (`FahrzeugePreise`) · `document` (Fahrzeugausweis / importer
    doc the advisor typed) · `manual`. `FahrzeugeMatch` shows which source a
    typed Neupreis came from (FR-C-02 step 5)."""

    model_variant: Mapped[ModelVariant] = relationship(back_populates="prices")


class TypeApproval(PrimaryKeyMixin, TimestampMixin, Base):
    """A Swiss type-approval (Typenschein) number.

    **A Typenschein is not an identifier.** It is the number an importer
    uses to homologate similar or identical vehicles, so one Typenschein
    normally covers several model variants — and auto-i-dat's catalogue row
    carries a *list* of them for one FzKey, so one variant also
    carries several Typenscheine. The link to `ModelVariant` is therefore
    many-to-many, through `VariantTypeApproval`. PRD-Vehicles' identifier
    table has always said "Not unique — many cars share one"; the original
    `unique=True` here contradicted it and made FR-C-02's Typenschein
    lookup (1..n → picker) impossible.

    `type_approval_number` is indexed but **not unique**: a lookup by
    Typenschein must always be prepared for 1..n rows. The catalogue-sync
    upsert should reuse an existing row for a known number; the database
    does not enforce it, which also keeps that upsert free of a
    unique-constraint race.

    The same string on the physical `VehicleMdm` record is a separate,
    already-non-unique column copied there purely as a matching key
    (matching waterfall rung 4).
    """

    __tablename__ = "vehicle_type_approval"

    # A code (KAN-918 sorts by it): byte order, not the word collation (ADR-190).
    type_approval_number: Mapped[str] = mapped_column(String(6), nullable=False, index=True, info=IDENTIFIER_TEXT)

    variant_links: Mapped[list["VariantTypeApproval"]] = relationship(
        back_populates="type_approval", cascade="all, delete-orphan"
    )


class VariantTypeApproval(TimestampMixin, Base):
    """The many-to-many link between a `ModelVariant` and a `TypeApproval`.

    `first_registration_from` lives **here, on the link**, not on
    `TypeApproval`. The date qualifies "this variant is homologated under
    this Typenschein from this first-registration date" — auto-i-dat
    delivers it per (FzKey, Typenschein) pair, and it is exactly what
    disambiguates one Typenschein across the several variants that share
    it. On `TypeApproval` it would force every variant sharing a Typenschein
    to one date — the information loss this m2m change exists to remove
    (same principle as ADR-064).

    Composite PK `(model_variant_id, type_approval_id)`: a variant links to
    a given Typenschein at most once, and the leading column serves the
    forward lookup; the explicit index on `type_approval_id` serves the
    reverse one (FR-C-02 step 4).
    """

    __tablename__ = "vehicle_model_variant_type_approval"

    model_variant_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("vehicle_model_variant.id"), primary_key=True
    )
    type_approval_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("vehicle_type_approval.id"), primary_key=True, index=True
    )
    first_registration_from: Mapped[dt.date | None] = mapped_column(Date, nullable=True)

    model_variant: Mapped[ModelVariant] = relationship(back_populates="type_approval_links")
    type_approval: Mapped[TypeApproval] = relationship(back_populates="variant_links")
