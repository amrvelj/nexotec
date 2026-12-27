"""Which vehicle-mdm records a dealer group knows (KAN-1339, ADR-043 as amended), and what its list
«Fahrzeuge» shows of each (KAN-1112, ADR-NEW-1112).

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

**It is the list's read model.** Beside that fact the row carries every value the
list sorts or filters by: copies of the record's own fields, and what is worked
out from the catalogue, the readings, the equipment and the group's own plate
register. Each is a copy, written with the change it follows and defined once
(`app/vehicle/services/list_values.py`); its owner is where it always was. The
plate is the one current in this row's group, never another group's (ADR-039).
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import Date, ForeignKey, Index, Integer, String, Text, UniqueConstraint, null, text, type_coerce
from sqlalchemy.orm import Mapped, mapped_column, query_expression

from app.core.base import PrimaryKeyMixin, utcnow
from app.core.enum_type import StoredEnum
from app.core.text_collation import IDENTIFIER_TEXT, is_plain_text_column, text_sort_index_key
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.vehicle.models.vehicle_mdm import CatalogueMatchStatus, VehicleIdentifierKind, VehicleMdm, VehicleStatus

# The record's own fields on the row, under the record's names: the list's cursor reads the value a row
# was ordered by from the `VehicleMdm` it loaded, by the sort column's name.
COPIED_VALUES = (
    "vin",
    "vehicle_number",
    "stammnummer",
    "type_approval_number",
    "identifier_kind",
    "catalogue_match_status",
    "vehicle_status",
    "first_registration_date",
    "catalogue_variant_id",
    "created_at",
    "updated_at",
)
# The record's JSON lists of texts: each has a value it sorts by and a text its filters read.
EQUIPMENT_LISTS = ("ausstattung_codes", "extras", "eigenschaften", "provider_ausstattung")
# How much of a list's first text it sorts by: an index entry has a size limit, a provider's text has none.
SORT_TEXT_LENGTH = 200
# `refresh_due_on` of a row nobody has worked out.
NEVER_WORKED_OUT = dt.date(1900, 1, 1)


def _copy_of(name: str) -> str:
    return f"Copy of vehicle_mdm.{name} (KAN-1112, services/list_values.py)."


class GroupVehicle(PrimaryKeyMixin, Base):
    __tablename__ = "vehicle_group_vehicle"
    __table_args__ = (
        UniqueConstraint("group_id", "vehicle_id", name="uq_vehicle_group_vehicle_group_id_vehicle_id"),
        # The merge's question: which groups know this record?
        Index("ix_vehicle_group_vehicle_vehicle_id", "vehicle_id"),
        # Every request's question: is a row of the group out of date? Nearly none is ever due.
        Index(
            "ix_vehicle_group_vehicle_refresh_due_on", "group_id", "refresh_due_on",
            postgresql_where=text("refresh_due_on IS NOT NULL"),
        ),
        # What the search text is looked for in (`search.filter_vehicles`), read without the rows.
        Index(
            "ix_vehicle_group_vehicle_search", "group_id", "vehicle_id",
            postgresql_include=["vin", "vehicle_number", "catalogue_variant_id"],
        ),
    )

    group_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (DealerGroup.id). No DB-level FK."
    )
    vehicle_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("vehicle_mdm.id"), nullable=False)
    # When Vehicle learnt it: the write, the fact's consumption or the fill.
    known_since: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)

    # --- KAN-1112: the list's values. All nullable: a row nobody has worked out yet has none, and
    # `refresh_due_on` says so.
    vin: Mapped[str | None] = mapped_column(String(17), info=IDENTIFIER_TEXT, comment=_copy_of("vin"))
    vehicle_number: Mapped[str | None] = mapped_column(
        String(16), info=IDENTIFIER_TEXT, comment=_copy_of("vehicle_number")
    )
    stammnummer: Mapped[str | None] = mapped_column(String(9), info=IDENTIFIER_TEXT, comment=_copy_of("stammnummer"))
    type_approval_number: Mapped[str | None] = mapped_column(
        String(6), info=IDENTIFIER_TEXT, comment=_copy_of("type_approval_number")
    )
    identifier_kind: Mapped[VehicleIdentifierKind | None] = mapped_column(
        StoredEnum(VehicleIdentifierKind, length=16), comment=_copy_of("identifier_kind")
    )
    catalogue_match_status: Mapped[CatalogueMatchStatus | None] = mapped_column(
        StoredEnum(CatalogueMatchStatus, length=16), comment=_copy_of("catalogue_match_status")
    )
    vehicle_status: Mapped[VehicleStatus | None] = mapped_column(
        StoredEnum(VehicleStatus, length=16), comment=_copy_of("vehicle_status")
    )
    first_registration_date: Mapped[dt.date | None] = mapped_column(Date, comment=_copy_of("first_registration_date"))
    catalogue_variant_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), comment=_copy_of("catalogue_variant_id"))
    # The car's own two instants, not this row's.
    created_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), comment=_copy_of("created_at"))
    updated_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), comment=_copy_of("updated_at"))

    grid_make: Mapped[str | None] = mapped_column(String(120))
    grid_model: Mapped[str | None] = mapped_column(String(120))
    grid_variant: Mapped[str | None] = mapped_column(String(160))
    grid_mileage: Mapped[int | None] = mapped_column(Integer)
    grid_plate: Mapped[str | None] = mapped_column(String(16), info=IDENTIFIER_TEXT)
    grid_ausstattung_codes_sort: Mapped[str | None] = mapped_column(String(SORT_TEXT_LENGTH))
    grid_extras_sort: Mapped[str | None] = mapped_column(String(SORT_TEXT_LENGTH))
    grid_eigenschaften_sort: Mapped[str | None] = mapped_column(String(SORT_TEXT_LENGTH))
    grid_provider_ausstattung_sort: Mapped[str | None] = mapped_column(String(SORT_TEXT_LENGTH))
    ausstattung_codes_search: Mapped[str | None] = mapped_column(Text)
    extras_search: Mapped[str | None] = mapped_column(Text)
    eigenschaften_search: Mapped[str | None] = mapped_column(Text)
    provider_ausstattung_search: Mapped[str | None] = mapped_column(Text)

    refresh_due_on: Mapped[dt.date | None] = mapped_column(
        Date,
        default=NEVER_WORKED_OUT,
        server_default=text(f"'{NEVER_WORKED_OUT.isoformat()}'"),
        comment="The Swiss day from which the row's values may no longer be the car's; "
        "1900-01-01: never worked out. Null: they hold until somebody writes.",
    )


# The values an index serves the list's sort by (ADR-NEW-1112): a pair each, (group, value, car) as the list
# orders them, no value last in both directions. The descending one is its own index: the ascending one read
# backwards puts no value first. On Postgres only: SQLite knows no NULLS LAST in an index.
# `scripts/measure_vehicle_list_query_performance.py` asked for each.
INDEXED_SORTS = (
    "vehicle_number",
    "vin",
    "stammnummer",
    "type_approval_number",
    "identifier_kind",
    "catalogue_match_status",
    "vehicle_status",
    "first_registration_date",
    "created_at",
    "updated_at",
    "grid_make",
    "grid_model",
    "grid_variant",
    "grid_mileage",
    "grid_plate",
    "grid_ausstattung_codes_sort",
    "grid_extras_sort",
    "grid_eigenschaften_sort",
    "grid_provider_ausstattung_sort",
)
for _name in INDEXED_SORTS:
    _attribute, _table = getattr(GroupVehicle, _name), GroupVehicle.__table__
    _column = _table.c[_name]
    _key: Any = text_sort_index_key(_column) if is_plain_text_column(_attribute) else _column
    for _direction, _ordered in (("asc", _key), ("desc", _key.desc().nulls_last())):
        Index(
            f"ix_vehicle_group_vehicle_{_name}_{_direction}", _table.c.group_id, _ordered, _table.c.vehicle_id
        ).ddl_if(dialect="postgresql")

# Every column of the row that is a value of the car: what a refresh writes and a check compares.
LIST_VALUES: tuple[str, ...] = tuple(
    column.name
    for column in GroupVehicle.__table__.columns
    if column.name not in ("id", "group_id", "vehicle_id", "known_since")
)

# The worked-out values a listed car carries, filled by the list from the row it was ordered by
# (`search.filter_vehicles`): the cells and the next page's cursor read them. Named `grid_*`, so no
# from-attributes read picks one up; None on a car loaded any other way.
_CARRIED: dict[str, Any] = {
    "grid_make": String(),
    "grid_model": String(),
    "grid_variant": String(),
    "grid_mileage": Integer(),
    # KAN-1168: which plate depends on who asks, so it could never be a fixed property of the car.
    "grid_plate": String(),
    **{f"grid_{name}_sort": String() for name in EQUIPMENT_LISTS},
}
for _name, _type in _CARRIED.items():
    setattr(VehicleMdm, _name, query_expression(type_coerce(null(), _type)))


class GroupVehicleFill(PrimaryKeyMixin, Base):
    """The first complete fill of `vehicle_group_vehicle` in this environment
    (as Stock's `inventory_sales_contract_backfill`, KAN-630). Until its one
    row exists the list also reads Vehicle's own rows of the caller's group, so
    it is never empty between a deploy and the fill."""

    __tablename__ = "vehicle_group_vehicle_fill"

    completed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    rows_added: Mapped[int] = mapped_column(Integer, nullable=False)
