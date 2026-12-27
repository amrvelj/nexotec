"""What the list «Fahrzeuge» sorts and filters by, worked out once (KAN-1112, ADR-NEW-1112).

`vehicle_group_vehicle` holds one row per dealer group and car the group knows. Beside that fact the
row carries every value the list sorts or filters by, so a sort is one index read of the group's own
rows, whatever the register holds. This module is the one definition of each value (`list_values`),
and everything that needs one uses it:

- **the writers** (`refresh_list_rows`): whoever changes a car, its mileage or a plate of it works its
  rows out again in the same transaction (`test_vehicle_writers_refresh_the_list_rows.py`);
- **the list**, for the cars whose stored row cannot be read (`live_rows`, asked by
  `group_vehicle.known_rows`);
- **the daily fill** and **the reconciliation** (`stale_list_rows`, `differs_from_the_car`).

**How long a row holds.** A plate is current by the Swiss day, so a row can go out of date at midnight
with nobody writing anything. `refresh_due_on` is that day: the next one on which an assignment of the
car in the group's register starts or ends. From then on the list works the car out live, until the
fill has written the row again. A row nobody has worked out yet (inserted by a release that did not
know the values, or by the fill) carries `NEVER_WORKED_OUT`, a day long gone, and so is live too.

**The lock.** Two writers of one car, a mileage and a plate say, would each work the row out without
the other's change. `refresh_list_rows` therefore locks the car's `vehicle_mdm` row, then reads in a
statement of its own, which sees what the other one committed. The order is the plate's lock
(`plate.lock_plate`), the cars in id order, their plates and readings, their list rows. A session
holding a car's lock must not wait for a second session of its own thread that wants it: Postgres
cannot see that. None does: `own_session` is opened only by a session that has written nothing of
Vehicle's (`test_adr_047_no_shared_transaction.py`), and Vehicle's own end one before the next.

Known limits: the sort position of a renamed brand follows with the next fill (its filter reads the
catalogue, at once), and a list of texts sorts by the first `SORT_TEXT_LENGTH` characters of its first
value (an index entry has a size limit).
"""

import datetime as dt
import uuid
from collections.abc import Collection, Iterable
from typing import Any

from sqlalchemy import ColumnElement, Select, case, cast, func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, aliased
from sqlalchemy.sql.visitors import InternalTraversal

from app.core.text_collation import TextSortKey
from app.core.types import GUID
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.models.group_vehicle import (
    COPIED_VALUES,
    EQUIPMENT_LISTS,
    LIST_VALUES,
    SORT_TEXT_LENGTH,
    GroupVehicle,
)
from app.vehicle.models.vehicle_history import VehicleOdometerReading
from app.vehicle.models.vehicle_mdm import VehicleMdm

# The module, not its names: `plate`, `group_vehicle` and this one need each other (a plate write notes its
# car and refreshes its rows; a row carries the car's plate).
from app.vehicle.services import plate as plate_service

# Around each value of a list's search text, so «ist gleich» finds a whole value and «enthält» never one
# that runs over two. A control character nobody types; one inside a value is replaced.
VALUE_SEPARATOR = "\x1f"

_BATCH = 500

# The catalogue's names on the row. The list filters by the catalogue itself, so a rename is no fault of
# the row's writer: the next fill moves the car to its new place (Anto's rule for a renamed brand).
CATALOGUE_NAMES = ("grid_make", "grid_model", "grid_variant")


# --- the values --------------------------------------------------------------------------------------


class _OnPostgres(ColumnElement[Any]):
    """An expression of Postgres' own functions; NULL on SQLite, the fast lane, which has no equipment
    texts (never verification, ADR-011)."""

    inherit_cache = True
    _traverse_internals = [("element", InternalTraversal.dp_clauseelement)]  # noqa: RUF012 - SQLAlchemy reads it per instance

    def __init__(self, element: ColumnElement[Any]) -> None:
        self.element = element
        self.type = element.type


@compiles(_OnPostgres)
def _compile_the_expression(wrapped: _OnPostgres, compiler: Any, **kw: Any) -> str:
    return compiler.process(wrapped.element, **kw)


@compiles(_OnPostgres, "sqlite")
def _compile_no_value(_wrapped: _OnPostgres, _compiler: Any, **_kw: Any) -> str:
    return "NULL"


def list_values(vehicle: Any, group_id: Any, *, today: dt.date) -> dict[str, ColumnElement[Any]]:
    """Every value of a list row, by its column's name, as expressions over `vehicle` (`VehicleMdm` or
    an alias of it) and the dealer group's id (a column or a value), on the Swiss day `today`."""

    values: dict[str, ColumnElement[Any]] = {name: getattr(vehicle, name) for name in COPIED_VALUES}
    values["grid_make"] = _catalogue_name(
        vehicle,
        Brand.display_name,
        (ModelGroup, ModelGroup.id == ModelVariant.model_group_id),
        (Brand, Brand.id == ModelGroup.brand_id),
    )
    values["grid_model"] = _catalogue_name(
        vehicle, ModelGroup.name, (ModelGroup, ModelGroup.id == ModelVariant.model_group_id)
    )
    values["grid_variant"] = _catalogue_name(vehicle, ModelVariant.name)
    values["grid_mileage"] = _mileage(vehicle)
    values["grid_plate"] = plate_service.current_plate_of(vehicle.id, group_id=group_id, today=today)
    values["refresh_due_on"] = plate_service.next_plate_change_of(vehicle.id, group_id=group_id, today=today)
    for name in EQUIPMENT_LISTS:
        first, search = _equipment(getattr(vehicle, name))
        values[f"grid_{name}_sort"] = _OnPostgres(first)
        values[f"{name}_search"] = _OnPostgres(search)
    return values


def _catalogue_name(vehicle: Any, name: Any, *joins: tuple[Any, ColumnElement[bool]]) -> ColumnElement[Any]:
    stmt = select(name).select_from(ModelVariant)
    for target, on in joins:
        stmt = stmt.join(target, on)
    return (
        stmt.where(ModelVariant.id == vehicle.catalogue_variant_id)
        .limit(1)
        .correlate_except(ModelVariant, *(target for target, _on in joins))
        .scalar_subquery()
    )


def _mileage(vehicle: Any) -> ColumnElement[Any]:
    """`vehicle_history.current_mileage`'s rule: the latest reading by reading date, an implausible one
    included, ties by id. The car's own page still works it out on every read (FR-V-07)."""

    return (
        select(VehicleOdometerReading.value)
        .where(VehicleOdometerReading.vehicle_id == vehicle.id)
        .order_by(VehicleOdometerReading.reading_date.desc(), VehicleOdometerReading.id.desc())
        .limit(1)
        .correlate_except(VehicleOdometerReading)
        .scalar_subquery()
    )


def _equipment(column: Any) -> tuple[ColumnElement[Any], ColumnElement[Any]]:
    """(the value an equipment list sorts by, the text its filters read). A list sorts by its first value
    in the text order (ADR-190), as the contact grid's tags; the provider's texts by the first of all
    their languages, not the reader's (ADR-340, a known limit)."""

    is_object = column.key == "provider_ausstattung"
    kind, empty = ("object", func.json_build_object()) if is_object else ("array", func.json_build_array())
    # A JSON `null` or SQL NULL is no value at all.
    safe = case((func.json_typeof(column) == kind, column), else_=empty)
    if is_object:
        values = func.json_each_text(safe).table_valued("key", "value").alias("list_value")
    else:
        values = func.json_array_elements_text(safe).table_valued("value").alias("list_value")
    # The database's own collation on the way out: in a UNION both arms of a column must have one.
    first = select(func.left(func.min(TextSortKey(values.c.value)), SORT_TEXT_LENGTH).collate("default"))
    one = func.replace(func.lower(values.c.value), VALUE_SEPARATOR, " ")
    joined = func.string_agg(one, aggregate_order_by(literal(VALUE_SEPARATOR), one))
    return (
        first.select_from(values).scalar_subquery(),
        select(literal(VALUE_SEPARATOR) + joined + literal(VALUE_SEPARATOR)).select_from(values).scalar_subquery(),
    )


def _typed(values: dict[str, ColumnElement[Any]]) -> dict[str, ColumnElement[Any]]:
    """Each value in its column's own type: Postgres merges two arms of a UNION by an index only where
    the types are the same."""

    columns = GroupVehicle.__table__.c
    return {name: cast(value, columns[name].type) for name, value in values.items()}


# --- the writers -------------------------------------------------------------------------------------


def lock_cars(db: Session, vehicle_ids: Iterable[uuid.UUID]) -> None:
    """The cars' own rows, in id order, as every write that ends in a list row takes them. It leaves a
    foreign key to the car free (`FOR NO KEY UPDATE`)."""

    db.execute(
        select(VehicleMdm.id)
        .where(VehicleMdm.id.in_(set(vehicle_ids)))
        .order_by(VehicleMdm.id)
        .with_for_update(key_share=True)
    )


def refresh_list_rows(db: Session, vehicle_ids: Iterable[uuid.UUID]) -> int:
    """Works out the list rows of these cars again, for every group that knows them, and returns how many
    changed. Called after the change, in its transaction: flushes, never commits. A writer of a plate
    calls `lock_cars` before it writes the plate: a merge takes the two in that order."""

    ids = sorted(set(vehicle_ids))
    changed = 0
    for start in range(0, len(ids), _BATCH):
        batch = ids[start : start + _BATCH]
        lock_cars(db, batch)
        db.flush()
        changed += _write(db, batch)
    return changed


def _write(db: Session, vehicle_ids: Collection[uuid.UUID]) -> int:
    row = aliased(GroupVehicle)
    values = list_values(VehicleMdm, row.group_id, today=plate_service.swiss_today())
    worked_out = (
        select(row.id.label("row_id"), *(value.label(name) for name, value in _typed(values).items()))
        .join(VehicleMdm, VehicleMdm.id == row.vehicle_id)
        .where(row.vehicle_id.in_(vehicle_ids))
        .subquery("worked_out")
    )
    columns = GroupVehicle.__table__.c
    result = db.execute(
        update(GroupVehicle)
        .where(
            GroupVehicle.id == worked_out.c.row_id,
            or_(*(columns[name].is_distinct_from(worked_out.c[name]) for name in LIST_VALUES)),
        )
        .values({name: worked_out.c[name] for name in LIST_VALUES})
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount)  # type: ignore[attr-defined]


# --- the list, where a stored row cannot be read ------------------------------------------------------


def holds_on(rows: Any, today: dt.date) -> ColumnElement[bool]:
    """The row's values are the car's on this Swiss day."""

    return or_(rows.refresh_due_on.is_(None), rows.refresh_due_on > today)


def live_rows(*, group_id: uuid.UUID, of: ColumnElement[bool], today: dt.date) -> Select[Any]:
    """The group's list rows of the cars `of` picks (a condition on `VehicleMdm`), worked out now: the
    columns of `vehicle_group_vehicle`, in its order and types."""

    values: dict[str, Any] = {
        "id": VehicleMdm.id,
        "group_id": literal(group_id, GUID()),
        "vehicle_id": VehicleMdm.id,
        "known_since": VehicleMdm.created_at,
        **list_values(VehicleMdm, group_id, today=today),
    }
    typed = _typed(values)
    return select(*(typed[column.name].label(column.name) for column in GroupVehicle.__table__.c)).where(of)


# --- the daily fill and the reconciliation -----------------------------------------------------------


def stale_list_rows(db: Session) -> list[uuid.UUID]:
    """The cars with a list row that is not what `list_values` says today, over all groups: a plate that
    started or ended, a renamed brand, a row nobody has worked out, and what a writer missed."""

    today = plate_service.swiss_today()
    return list(
        db.scalars(
            select(GroupVehicle.vehicle_id)
            .join(VehicleMdm, VehicleMdm.id == GroupVehicle.vehicle_id)
            .where(or_(~holds_on(GroupVehicle, today), _differs(LIST_VALUES, today=today)))
            .distinct()
            .order_by(GroupVehicle.vehicle_id)
        )
    )


def differs_from_the_car() -> ColumnElement[bool]:
    """Rule 10's question of `vehicle_group_vehicle`, a condition on its rows: a value that ought to hold
    today is not the car's. A writer that forgot `refresh_list_rows`: the row and the change commit
    together, so there is nothing to wait for. A row that is due and a renamed brand are left out: the
    fill, which runs after the reconciliation, settles both."""

    today = plate_service.swiss_today()
    judged = tuple(name for name in LIST_VALUES if name not in CATALOGUE_NAMES)
    return holds_on(GroupVehicle, today) & (
        select(VehicleMdm.id)
        .where(VehicleMdm.id == GroupVehicle.vehicle_id, _differs(judged, today=today))
        .correlate(GroupVehicle)
        .exists()
    )


def _differs(names: Collection[str], *, today: dt.date) -> ColumnElement[bool]:
    values = _typed(list_values(VehicleMdm, GroupVehicle.group_id, today=today))
    columns = GroupVehicle.__table__.c
    return or_(*(columns[name].is_distinct_from(values[name]) for name in names))
