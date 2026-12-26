"""Which vehicle-mdm records a dealer group knows (KAN-1339, ADR-043 as amended).

Vehicle identity is global (ADR-043): any dealer may look a car up by its full
VIN or Stammnummer. The list «Fahrzeuge» is not a lookup: it shows only the
cars the caller's group has dealt with (Anto, 2026-12-15 and 2026-12-22), and
a vehicle number finds only those (KAN-1672). `vehicle_group_vehicle` says
which those are: one row per dealer group and record, written by Vehicle
alone, from the facts the other contexts publish, in the transaction of
Vehicle's own writes, and by the daily fill
(`app/vehicle/services/group_vehicle.py`).

Rows are only ever added: a car sold, or an offer declined, stays a car the
group has dealt with. One writer moves them: a vehicle merge (FR-V-12), onto
the survivor. The row says that the group knows the car and since when, never
why nor which Betrieb: the reason stays in its owner's table.
"""

import datetime as dt
import uuid

from sqlalchemy import ForeignKey, Index, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, utcnow
from app.core.types import GUID, UTCDateTime
from app.db import Base


class GroupVehicle(PrimaryKeyMixin, Base):
    __tablename__ = "vehicle_group_vehicle"
    __table_args__ = (
        UniqueConstraint("group_id", "vehicle_id", name="uq_vehicle_group_vehicle_group_id_vehicle_id"),
        # The merge's question: which groups know this record?
        Index("ix_vehicle_group_vehicle_vehicle_id", "vehicle_id"),
    )

    group_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (DealerGroup.id). No DB-level FK."
    )
    vehicle_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("vehicle_mdm.id"), nullable=False)
    # When Vehicle learnt it: the write, the fact's consumption or the fill.
    known_since: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class GroupVehicleFill(PrimaryKeyMixin, Base):
    """The first complete fill of `vehicle_group_vehicle` in this environment
    (as Stock's `inventory_sales_contract_backfill`, KAN-630). Until its one
    row exists the list also reads Vehicle's own rows of the caller's group, so
    it is never empty between a deploy and the fill."""

    __tablename__ = "vehicle_group_vehicle_fill"

    completed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    rows_added: Mapped[int] = mapped_column(Integer, nullable=False)
