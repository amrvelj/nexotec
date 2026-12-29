"""What Vehicle remembers of the plate a contract gave its car (KAN-1379, FR-S-16).

Sales types the plate at «Einlösung» and states it as `sales.contract.plate_recorded`: the state the
contract gives the car, numbered (`revision`), again with every correction. The register
(`vehicle_plate`) stays the one place that says which plate is current (ADR-039); this row only lets
the consumer (`services/sale_plate.py`) tell three things the register cannot:

- `revision`, the last statement applied: delivery is unordered, and an older one that arrives late
  would put the wrong plate back;
- `plate_id`, the assignment that statement recorded, so a correction takes back exactly that one and
  never an assignment somebody entered in Vehicles. Null: the contract gives the car no plate now, or
  the car carried it already;
- that a contract was seen at all: 0 is the plate of an `invoice_requested` published before KAN-1379.

One row per contract, written by Vehicle's consumers alone; no plate value and no person in it.
"""

import datetime as dt
import uuid

from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, utcnow
from app.core.types import GUID, UTCDateTime
from app.db import Base


class VehicleSalePlate(PrimaryKeyMixin, TenantScopedMixin, Base):
    __tablename__ = "vehicle_sale_plate"
    __table_args__ = (UniqueConstraint("tenant_id", "contract_id", name="uq_vehicle_sale_plate_tenant_id_contract_id"),)

    contract_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the sales context (SalesContract.id). No DB-level FK."
    )
    # Rule 2's display label (never re-allocated) and when it was read; null when the fact carried none.
    contract_number: Mapped[str | None] = mapped_column(String(16), nullable=True)
    contract_number_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    revision: Mapped[int] = mapped_column(Integer(), nullable=False, default=0)
    plate_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("vehicle_plate.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
