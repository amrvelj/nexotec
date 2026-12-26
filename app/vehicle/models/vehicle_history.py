"""Odometer, accessories, custody (WP-5 PR-5) — the three append-only logs
that make up a vehicle's history against VehicleMdm (PR-3). All three are
global reads, tenant-attributed writes — a mileage reading or an accessory
fitting is a fact about the car, but who recorded it is a fact about the
dealer.

VehicleCustodyEvent here is the table pointed at vehicle_mdm.id; the legacy
table's custody log it superseded was retired with that table (KAN-79).
"""

import datetime as dt
import enum
import uuid
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    case,
    func,
    select,
    text,
    type_coerce,
)
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship

from app.core.base import PrimaryKeyMixin, TimestampMixin, utcnow
from app.core.enum_type import StoredEnum
from app.core.text_collation import TextSortKey
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.models.vehicle_mdm import VehicleMdm


class OdometerSource(str, enum.Enum):
    SERVICE_VISIT = "service_visit"
    SALE = "sale"
    VALUATION = "valuation"
    MANUAL = "manual"
    IMPORT = "import"
    # KAN-949: the reading Stock held when it bought the car (`vin_assigned`).
    STOCK_PURCHASE = "stock_purchase"


class ServiceStayMoment(str, enum.Enum):
    """Which of a workshop stay's two mileages a reading is (KAN-935)."""

    ARRIVAL = "arrival"
    DEPARTURE = "departure"


class VehicleOdometerReading(PrimaryKeyMixin, TimestampMixin, Base):
    """Append-only: a value is never changed or removed. Two things move a row to
    another car's record: a merge, and «VIN korrigieren» on the workshop order
    (KAN-935) — the reading was of the car in the house, recorded on the wrong one.

    Current mileage is the most recent row BY reading_date,
    computed at read time (app.vehicle.services.odometer.current_mileage) —
    never cached on VehicleMdm, so there is nowhere for it to go stale.

    A reading lower than an earlier one is accepted and flagged
    implausible, never rejected — the amended FR-V-07 rule: only a human
    can tell which of the two readings is wrong, and hiding either one
    destroys the evidence at exactly the moment (a rolled-back odometer)
    the stakes are highest. implausible is computed once, at insert time,
    against whatever was current then, and stored — not recomputed on
    every read, so it doesn't silently change if a later reading arrives.
    «VIN korrigieren» alone judges again, audited: the reading it moves, against
    the corrected car; and one flagged on the car it left, which loses the flag
    when only the moved reading was above it.

    `service_stay_id` and `service_stay_moment` (KAN-935) name the workshop stay a
    «service visit» reading comes from, at most one row per stay and moment;
    `service_stay_stated_at` is when the newest fact that placed it occurred, so an
    older fact delivered late never moves it back. Null on every other reading and
    on the ones recorded before KAN-935.
    """

    __tablename__ = "vehicle_odometer_reading"
    __table_args__ = (
        CheckConstraint(
            "(service_stay_id IS NULL) = (service_stay_moment IS NULL)"
            " AND (service_stay_id IS NULL) = (service_stay_stated_at IS NULL)",
            name="ck_vehicle_odometer_reading_service_stay",
        ),
        Index(
            "uq_vehicle_odometer_reading_service_stay",
            "service_stay_id",
            "service_stay_moment",
            unique=True,
            postgresql_where=text("service_stay_id IS NOT NULL"),
            sqlite_where=text("service_stay_id IS NOT NULL"),
        ),
    )

    vehicle_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("vehicle_mdm.id"), nullable=False, index=True)
    value: Mapped[int] = mapped_column(Integer, nullable=False)
    reading_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    source: Mapped[OdometerSource] = mapped_column(StoredEnum(OdometerSource, length=16), nullable=False)
    implausible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    recording_tenant_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (Dealership). No DB-level FK — reconciled nightly."
    )
    service_stay_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        nullable=True,
        comment="Owned by the aftersales context (ServiceStay.id). No DB-level FK; the stay may have ended in another.",
    )
    service_stay_moment: Mapped[ServiceStayMoment | None] = mapped_column(
        StoredEnum(ServiceStayMoment, length=16), nullable=True
    )
    service_stay_stated_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    vehicle: Mapped[VehicleMdm] = relationship()


class VehicleAccessory(PrimaryKeyMixin, TimestampMixin, Base):
    """Retrofitted, not a factory option (app.vehicle.models.catalogue.
    VariantOption) — a towbar fitted in 2024 and removed in 2026 produces a
    history, not a false standing claim. Append-only: removing one sets
    valid_to, the row is never deleted. accessory_type is a
    reference_value.value_code (PR-1's accessory_type list); description
    is free text alongside it, same shape as the PRD's own FR-V-13.
    """

    __tablename__ = "vehicle_accessory"

    vehicle_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("vehicle_mdm.id"), nullable=False, index=True)
    accessory_type: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    valid_from: Mapped[dt.date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    recording_tenant_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (Dealership). No DB-level FK — reconciled nightly."
    )

    vehicle: Mapped[VehicleMdm] = relationship()


class CustodyEventType(str, enum.Enum):
    ACQUIRED = "acquired"
    TRANSFERRED = "transferred"
    SOLD = "sold"
    REPOSSESSED = "repossessed"


class VehicleCustodyEvent(PrimaryKeyMixin, Base):
    """Append-only custody chain against VehicleMdm — rows are never
    updated or deleted after insert, same convention as AuditEvent and as
    the legacy table's custody log it superseded (retired with the legacy
    `vehicle` table, KAN-79).
    """

    __tablename__ = "vehicle_mdm_custody_event"
    # One composite index, as the migration created it (903b69527f0b).
    __table_args__ = (Index("ix_vehicle_mdm_custody_event_vehicle_id_partner_id", "vehicle_id", "partner_id"),)

    vehicle_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("vehicle_mdm.id"), nullable=False)
    partner_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False,
        comment="Owned by the platform context (Dealership). No DB-level FK — reconciled nightly.",
    )
    event_type: Mapped[CustodyEventType] = mapped_column(StoredEnum(CustodyEventType, length=16), nullable=False)
    event_date: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)


# --- KAN-461 PR-3: the Vehicles grid's worked-out columns ---------------------------------------
#
# The catalogue match's brand, model line and variant, the current mileage and the four equipment
# lists, as read-only SQL expressions on `VehicleMdm`, so the grid (services/vehicle_grid.py) sorts
# and filters them in SQL and its keyset cursor reads the value a row was ordered by. Never stored
# (the mileage is computed at read time, FR-V-07: «nowhere for it to go stale»), deferred (no
# other read pays for them), and named `grid_*` so no from-attributes read picks one up. Here, not
# in vehicle_mdm.py, because they read this module's readings and the catalogue's tables, which
# import `VehicleMdm` themselves.


def _catalogue_value(value_column: Any, *joins: Any) -> Any:
    stmt = select(value_column).select_from(ModelVariant)
    for target, on in joins:
        stmt = stmt.join(target, on)
    return (
        stmt.where(ModelVariant.id == VehicleMdm.catalogue_variant_id)
        .limit(1)
        .correlate_except(ModelVariant, *(target for target, _ in joins))
        .scalar_subquery()
    )


_MAKE = _catalogue_value(
    Brand.display_name,
    (ModelGroup, ModelGroup.id == ModelVariant.model_group_id),
    (Brand, Brand.id == ModelGroup.brand_id),
)
_MODEL = _catalogue_value(ModelGroup.name, (ModelGroup, ModelGroup.id == ModelVariant.model_group_id))
_VARIANT = _catalogue_value(ModelVariant.name)
# `services/vehicle_history.py::current_mileage`'s rule: the latest reading by reading date, an
# implausible one included, ties by id.
_MILEAGE = (
    select(VehicleOdometerReading.value)
    .where(VehicleOdometerReading.vehicle_id == VehicleMdm.id)
    .order_by(VehicleOdometerReading.reading_date.desc(), VehicleOdometerReading.id.desc())
    .limit(1)
    .correlate_except(VehicleOdometerReading)
    .scalar_subquery()
)

_GRID_TEXT_COLUMNS: dict[str, Any] = {
    "grid_make": _MAKE,
    "grid_model": _MODEL,
    "grid_variant": _VARIANT,
}
for _name, _expression in _GRID_TEXT_COLUMNS.items():
    # Word columns to the sort (`app.core.text_collation`): ordered under the collation.
    setattr(VehicleMdm, _name, column_property(type_coerce(_expression, String()).label(_name), deferred=True))
VehicleMdm.grid_mileage = column_property(type_coerce(_MILEAGE, Integer()).label("grid_mileage"), deferred=True)  # type: ignore[attr-defined]


def grid_json_values(column: Any) -> Any:
    """The text values of one equipment field, as a table of one column `value`: an array's
    elements, an object's values (`provider_ausstattung`, one text per language). A JSON `null`
    or SQL NULL is no value at all. Postgres only (`json_typeof`, the set-returning functions);
    the fast SQLite lane skips the equipment columns."""

    is_object = column is VehicleMdm.__table__.c.provider_ausstattung  # type: ignore[attr-defined]
    kind, empty = ("object", func.json_build_object()) if is_object else ("array", func.json_build_array())
    safe = case((func.json_typeof(column) == kind, column), else_=empty)
    if is_object:
        return func.json_each_text(safe).table_valued("key", "value").alias("grid_json_value")
    return func.json_array_elements_text(safe).table_valued("value").alias("grid_json_value")


def _first_json_value(column: Any) -> Any:
    # A list sorts by its first value in the text order (ADR-190), as the contact grid's tags.
    # The provider's texts sort by the first of all their languages, not the reader's (ADR-340,
    # a known limit).
    values = grid_json_values(column)
    return select(func.min(TextSortKey(values.c.value))).select_from(values).scalar_subquery()


for _name, _column in {
    "grid_ausstattung_codes_sort": VehicleMdm.__table__.c.ausstattung_codes,  # type: ignore[attr-defined]
    "grid_extras_sort": VehicleMdm.__table__.c.extras,  # type: ignore[attr-defined]
    "grid_eigenschaften_sort": VehicleMdm.__table__.c.eigenschaften,  # type: ignore[attr-defined]
    "grid_provider_ausstattung_sort": VehicleMdm.__table__.c.provider_ausstattung,  # type: ignore[attr-defined]
}.items():
    setattr(VehicleMdm, _name, column_property(type_coerce(_first_json_value(_column), String()).label(_name), deferred=True))
