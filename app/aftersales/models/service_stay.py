"""The stay of the car (KAN-813, AS1-10; ADR-213, Decision C; build slice 1,
section 3.4).

A stay is one presence of a car at a Betrieb: the arrival («Fahrzeug ist
da»), and the departure (KAN-817: the handover, «Fahrzeug geht: festhalten»). Presence is a Betrieb's fact, so it is
Aftersales' own — never a field of the shared vehicle record, never a field
of an order: two orders for one car share one stay (decision 61, check 23).

- `service_stay` — the car and the location (each the three-column pattern,
  rule 2), the parking place and key tag, the arrival (who, when, how, the
  mileage, a remark) and the departure (KAN-817): when, who recorded it, how
  (a handover, or «Fahrzeug geht: festhalten» on a cancelled order), who took
  the car, the key, the mileage, the payment tick, and the record as it was
  shown. Written by `services/departure.py::_depart` alone
  (`tests/architecture/test_one_departure_writer.py`).
  **One running stay per car and Betrieb** is the partial unique index
  `uq_service_stay_running_vehicle` — enforced by the database, not only by
  the code.
- `service_order_stay` — which orders a stay holds: an order can have
  several stays (the car leaves and comes back), a stay several orders.
- `service_order_workshop_status` — the projection of the workshop status
  the order list reads (section 3.9). It is worked out by
  `services/workshop_status.py`, its one writer; no endpoint sets it.
"""

import datetime as dt
import enum
import uuid

from sqlalchemy import JSON, Boolean, CheckConstraint, ForeignKey, Index, Integer, String, UniqueConstraint, false, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin
from app.core.enum_type import StoredEnum
from app.core.types import GUID, UTCDateTime
from app.db import Base

LABEL_LENGTH = 200


class ArrivalChannel(str, enum.Enum):
    """How the car was received. «At the car on the phone» comes with the slice
    «offer and answer» (section 2)."""

    DESK = "desk"


class DepartureKind(str, enum.Enum):
    """How the car left (KAN-817, table 3.4): the handover of an order ready for billing,
    or «Fahrzeug geht: festhalten» for a cancelled order whose car was still here."""

    HANDOVER = "handover"
    CANCELLED_ORDER = "cancelled_order"


class TakerKind(str, enum.Enum):
    """Who took the car (KAN-817, criterion 3): the order's contact («Auftraggeber»), the
    driver, or another person by name — never a company."""

    CONTACT = "contact"
    DRIVER = "driver"
    OTHER = "other"


class WorkshopStatus(str, enum.Enum):
    """Criterion 5, section 3.9: worked out, never set."""

    # KAN-950: nothing plans the order yet (neither its drop-off nor work is booked).
    NOT_PLANNED = "not_planned"
    PLANNED = "planned"
    CAR_HERE = "car_here"
    IN_WORK = "in_work"
    WORK_DONE = "work_done"
    CHECKED = "checked"
    READY_FOR_PICKUP = "ready_for_pickup"
    HANDED_OVER = "handed_over"


class ServiceStay(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "service_stay"
    __table_args__ = (
        # ADR-213: one running stay per car and Betrieb, in the database (check 23).
        Index(
            "uq_service_stay_running_vehicle",
            "tenant_id",
            "vehicle_id",
            unique=True,
            postgresql_where=text("departed_at IS NULL"),
            sqlite_where=text("departed_at IS NULL"),
        ),
        # KAN-862 (ADR-242 (2)): a car before its VIN has one running stay per Betrieb too, keyed on
        # the configuration that names it until the VIN arrives.
        Index(
            "uq_service_stay_running_configuration",
            "tenant_id",
            "vehicle_configuration_id",
            unique=True,
            postgresql_where=text("departed_at IS NULL"),
            sqlite_where=text("departed_at IS NULL"),
        ),
        CheckConstraint(
            "vehicle_id IS NOT NULL OR vehicle_configuration_id IS NOT NULL", name="ck_service_stay_names_a_car"
        ),
        # KAN-817: a departure is always recorded with how the car left.
        CheckConstraint(
            "(departed_at IS NULL) = (departure_kind IS NULL)", name="ck_service_stay_departure_kind"
        ),
    )

    # The car's record; empty while the car has no VIN (KAN-862, ADR-242): then the configuration names it.
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the vehicle context (VehicleMdm.id). No DB-level FK."
    )
    vehicle_configuration_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True,
        comment="Owned by the vehicle context (VehicleConfiguration.id, mode record). No DB-level FK.",
    )
    vehicle_label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    vehicle_label_refreshed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    location_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (Location.id). No DB-level FK."
    )
    location_label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    location_label_refreshed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)

    parking_place: Mapped[str | None] = mapped_column(String(100), nullable=True)
    key_tag: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # The arrival (criterion 6: who, when, how).
    arrived_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    arrived_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    arrival_channel: Mapped[ArrivalChannel] = mapped_column(StoredEnum(ArrivalChannel, length=16), nullable=False)
    arrival_mileage: Mapped[int] = mapped_column(Integer, nullable=False)
    # The car's last reading at the arrival (vehicle's), so the reception shows «lower than
    # the last» as it was then (check 22); vehicle flags its own reading.
    previous_mileage: Mapped[int | None] = mapped_column(Integer, nullable=True)
    arrival_remark: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    # The departure: KAN-817's one gate writes it (`services/departure.py::_depart`).
    departed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    departed_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    departure_kind: Mapped[DepartureKind | None] = mapped_column(StoredEnum(DepartureKind, length=24), nullable=True)
    taken_by_kind: Mapped[TakerKind | None] = mapped_column(StoredEnum(TakerKind, length=16), nullable=True)
    taken_by_contact_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the contact context (group-scoped). No DB-level FK."
    )
    # The name as it was shown (criterion 7): frozen, never refreshed.
    taken_by_name: Mapped[str | None] = mapped_column(String(LABEL_LENGTH), nullable=True)
    key_handed_over: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    departure_mileage: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The car's last reading at the departure (vehicle's): a lower mileage is kept with its flag.
    departure_previous_mileage: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payment_received: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # The handover record as the dialog showed it (criterion 7): the orders, their totals and terms.
    departure_record: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class ServiceOrderStay(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """An order held by a stay (decision 61): created at the arrival for every open order of
    the car, or when a new order is opened for a car that is here."""

    __tablename__ = "service_order_stay"
    __table_args__ = (UniqueConstraint("service_order_id", "stay_id", name="uq_service_order_stay_order_stay"),)

    service_order_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order.id"), nullable=False, index=True
    )
    stay_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_stay.id"), nullable=False, index=True)
    joined_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)


class ServiceOrderWorkshopStatus(PrimaryKeyMixin, TenantScopedMixin, Base):
    """The workshop status of an order as the list reads it (criterion 5), and its mark
    «Kontrolle nicht bestanden» (KAN-891). One row per order; written only by
    `workshop_status.refresh`."""

    __tablename__ = "service_order_workshop_status"
    __table_args__ = (UniqueConstraint("service_order_id", name="uq_service_order_workshop_status_order"),)

    service_order_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_order.id"), nullable=False)
    # Empty: a cancelled order whose car never came has no workshop status (KAN-950).
    status: Mapped[WorkshopStatus | None] = mapped_column(StoredEnum(WorkshopStatus, length=24), nullable=True)
    # KAN-891: «Kontrolle nicht bestanden» — a fail still open (`workshop_status.fail_positions`;
    # Anto, 2026-12-01, Q3 option A). A mark beside the status.
    quality_check_failed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    refreshed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
