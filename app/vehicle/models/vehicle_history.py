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

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.base import PrimaryKeyMixin, TimestampMixin, utcnow
from app.core.enum_type import StoredEnum
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.vehicle.models.vehicle_mdm import VehicleMdm


class OdometerSource(str, enum.Enum):
    SERVICE_VISIT = "service_visit"
    SALE = "sale"
    VALUATION = "valuation"
    MANUAL = "manual"
    IMPORT = "import"
    # KAN-949: the reading Stock held when it bought the car (`vin_assigned`; `purchased` when the
    # purchase was booked again after its storno, KAN-1643).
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
    never cached on VehicleMdm. The list «Fahrzeuge» alone sorts by a copy
    (GroupVehicle.grid_mileage), worked out again with every reading and
    checked nightly (KAN-1112).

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
