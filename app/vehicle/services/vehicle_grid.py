"""The Vehicles grid's column registry (KAN-461 PR-3; ADR-060, FR-UI-01, FR-V-16, U-10,
ADR-179): every persisted `vehicle_mdm` field a column, each sortable and filterable
through `app.core.list_query`, or on `VEHICLE_EXCLUDED_COLUMNS` with the reason it is not
one; beside them the worked-out columns FR-V-16 names — the catalogue match's brand, model
and variant, the current mileage and the Kontrollschild. `tests/vehicle/test_kan461_vehicle_grid.py`
holds the lists to the model: a new column fails until someone decides.

**Every column sorts and filters on the list's own row** (KAN-1112, ADR-NEW-1112):
`vehicle_group_vehicle`, one per dealer group and car, carries each value
(`services/list_values.py`), so an index on (group, value, car) can serve a sort. Which rows a
request reads is `group_vehicle.known_rows`' answer: the list runs on `vehicle_columns(rows)`, never
on `VEHICLE_COLUMNS`, which serves the schema and the guards. The conditions a column offers are
those of the record's own column, whose copy it reads.

The default-visible set is FR-V-16's — vehicle number, Kontrollschild, VIN, brand, model,
variant, first registration, mileage, status. The plate is not a field of the record but a row
of the dealer group's register (ADR-039 as amended), read only through `services/plate.py`;
since Anto's ruling of 2026-12-15 (KAN-1168: «the most searched info on all the vehicles») it is
a column like any other. The row carries the one current in its own group, and one that changed at
midnight is worked out live, so the registry of the schema refuses to filter on it. Its text
conditions ignore spaces, dots and dashes and the letter case («zh123456», «ZH 123 456» and
«ZH 123456» are one plate), as the search box spells a typed plate (`normalise_kontrollschild`).
The search box still resolves an exact plate to its car (FR-V-06).

Brand, model and variant filter by the catalogue itself, read once per request, so a renamed brand
is found by its new name at once; its place in the order follows with the daily fill.

The equipment lists (ADR-062) filter as text over their values — a car matches when one of
its codes or texts does — and sort by their first value; the provider's free text holds
one text per language and is matched in any of them."""

import dataclasses
import re
from typing import Any

from sqlalchemy import ColumnElement, false, func, literal, not_, or_, select, true

from app.core.list_query import OPERATORS_BY_TYPE, ColumnSpec, GridSchemaRead, Registry, grid_schema
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.models.group_vehicle import GroupVehicle
from app.vehicle.models.vehicle_mdm import CatalogueMatchStatus, VehicleIdentifierKind, VehicleMdm, VehicleStatus
from app.vehicle.services.list_values import VALUE_SEPARATOR

_L = "vehiclesList.columns."
_E = "vehiclesList."


def _like(needle: str) -> str:
    return "%" + needle.replace("/", "//").replace("%", "/%").replace("_", "/_") + "%"


def _equipment_filter(search: Any) -> Any:
    """Text conditions over an equipment list's search text (`list_values.VALUE_SEPARATOR` around each
    value, in lower case): a car matches when one of its values does; «ist nicht gleich» keeps the cars
    with no such value, an empty list included (ADR-102)."""

    def build(operator: str, value: Any) -> ColumnElement[bool]:
        if VALUE_SEPARATOR in value:  # no value holds one
            return true() if operator == "notEquals" else false()
        if operator == "contains":
            return search.like(func.lower(literal(_like(value))), escape="/")
        carries = search.like(_like(f"{VALUE_SEPARATOR}{value.lower()}{VALUE_SEPARATOR}"), escape="/")
        return or_(search.is_(None), not_(carries)) if operator == "notEquals" else carries

    return build


def _catalogue_name_filter(variant_id: Any, name: Any) -> Any:
    """Text conditions over a name of the catalogue match: the variants it names, read once per request,
    then the cars matched to one of them. «ist nicht gleich» keeps the cars without a match (ADR-102)."""

    def build(operator: str, value: Any) -> ColumnElement[bool]:
        match = name.icontains(value, autoescape=True) if operator == "contains" else func.lower(name) == value.lower()
        named = variant_id.in_(
            select(ModelVariant.id)
            .join(ModelGroup, ModelGroup.id == ModelVariant.model_group_id)
            .join(Brand, Brand.id == ModelGroup.brand_id)
            .where(match)
        )
        # A bare IN becomes a join, which looks each car's variant up in turn when many are expected to
        # match; inside a function it stays one read of the catalogue, asked as a set (KAN-1112).
        named = func.coalesce(named, false())
        return not_(named) if operator == "notEquals" else named

    return build


_PLATE_SEPARATORS = re.compile(r"[\s.\-]")


def _plate_filter(plate: Any) -> Any:
    """Text conditions over the current plate, compared without spaces, dots or dashes and
    without case on both sides (the register stores «ZH 123456»); «ist nicht gleich» keeps the
    cars with no current plate (ADR-102)."""

    compact = func.replace(func.upper(plate), " ", "")

    def build(operator: str, value: Any) -> ColumnElement[bool]:
        wanted = _PLATE_SEPARATORS.sub("", value.upper())
        if operator == "contains":
            return compact.contains(wanted, autoescape=True)
        same = compact == wanted
        return or_(plate.is_(None), not_(same)) if operator == "notEquals" else same

    return build


def _unbound_plate_filter(operator: str, value: Any) -> ColumnElement[bool]:
    raise AssertionError(
        "a stored plate may be yesterday's: run the list on vehicle_columns(known_rows(…).rows)"
    )


def _field(rows: Any, api_name: str, attribute: str, value_type: Any, label: str = "", **kw: Any) -> ColumnSpec:
    """A field of the record, read from its copy on the list's row. The copy is nullable whatever the
    record's column is (a row nobody has worked out holds none), so the conditions are the record's."""

    of_the_record = ColumnSpec(api_name, getattr(VehicleMdm, attribute), value_type, _L + (label or api_name), **kw)
    return dataclasses.replace(
        of_the_record,
        column=getattr(rows, attribute),
        operators=of_the_record.allowed_operators,
        operators_reason="KAN-1112: the conditions of the record's own column, which this one is a copy of",
    )


def _catalogue_name(rows: Any, api_name: str, name: Any) -> ColumnSpec:
    return ColumnSpec(
        api_name, None, "text", _L + api_name, default_visible=True,
        sort_column=getattr(rows, f"grid_{api_name}"),
        filter_builder=_catalogue_name_filter(rows.catalogue_variant_id, name),
    )


def _equipment(rows: Any, api_name: str, attribute: str) -> ColumnSpec:
    return ColumnSpec(
        api_name, None, "text", _L + api_name,
        sort_column=getattr(rows, f"grid_{attribute}_sort"),
        filter_builder=_equipment_filter(getattr(rows, f"{attribute}_search")),
    )


def _registry(rows: Any, *, plate_filter: Any) -> Registry:
    return (
        # FR-V-16's default-visible cells.
        _field(rows, "vehicleNumber", "vehicle_number", "text", default_visible=True),
        ColumnSpec(
            "plate", None, "text", _L + "plate", default_visible=True,
            sort_column=rows.grid_plate, filter_builder=plate_filter,
        ),
        _field(rows, "vin", "vin", "text", default_visible=True),
        _catalogue_name(rows, "make", Brand.display_name),
        _catalogue_name(rows, "model", ModelGroup.name),
        _catalogue_name(rows, "variant", ModelVariant.name),
        _field(rows, "firstRegistrationDate", "first_registration_date", "date", default_visible=True),
        ColumnSpec(
            "mileage", rows.grid_mileage, "number", _L + "mileage", default_visible=True,
            operators=OPERATORS_BY_TYPE["number"],
            operators_reason="KAN-1287: every number condition, «Nur leere» included — a car without an odometer "
            "reading has no mileage",
        ),
        _field(
            rows, "vehicleStatus", "vehicle_status", "enum", "status", default_visible=True,
            enum=VehicleStatus, enum_label_prefix=_E + "status",
        ),
        # Every other field, one click away.
        _field(rows, "stammnummer", "stammnummer", "text"),
        _field(rows, "typeApprovalNumber", "type_approval_number", "text"),
        _field(
            rows, "catalogueMatchStatus", "catalogue_match_status", "enum", "matchStatus",
            enum=CatalogueMatchStatus, enum_label_prefix=_E + "matchStatus",
        ),
        _field(
            rows, "identifierKind", "identifier_kind", "enum",
            enum=VehicleIdentifierKind, enum_label_prefix=_E + "identifierKind",
        ),
        _equipment(rows, "ausstattungCodes", "ausstattung_codes"),
        _equipment(rows, "extras", "extras"),
        _equipment(rows, "eigenschaften", "eigenschaften"),
        _equipment(rows, "providerAusstattung", "provider_ausstattung"),
        _field(rows, "createdAt", "created_at", "datetime"),
        _field(rows, "updatedAt", "updated_at", "datetime"),
    )


VEHICLE_COLUMNS: Registry = _registry(GroupVehicle, plate_filter=_unbound_plate_filter)

# Each persisted `vehicle_mdm` column that is not a grid column, and why (ADR-060: ids,
# bookkeeping, a comparison key or a pointer — no business fact of their own on a grid).
VEHICLE_EXCLUDED_COLUMNS: dict[str, str] = {
    "id": "the row's identity; the grid opens the car by it",
    "version": "If-Match bookkeeping, no business fact",
    "created_by": "a user id with no label column; the History tab names it",
    "updated_by": "a user id with no label column; the History tab names it",
    "catalogue_variant_id": "the catalogue match's id; shown by `make`, `model` and `variant`",
    "chassis_make_key": (
        "a pre-1981 record's make as a comparison key (case, spaces and accents removed, KAN-535), "
        "not the make's spelling; the make is shown by `make` once the car is matched"
    ),
    "migrated_from_legacy_vehicle_id": "PR-7 provenance only — an id of a table that no longer exists",
    "merged_into_vehicle_id": (
        "the list shows live records only; a merged record is reached through its survivor (FR-V-12)"
    ),
}

# Vehicle numbers are allocated in creation order: the list's order before the registry, on an index.
DEFAULT_VEHICLE_SORT: tuple[tuple[str, str], ...] = (("vehicleNumber", "asc"),)


def vehicle_columns(rows: Any) -> Registry:
    """The registry a list request runs on: `VEHICLE_COLUMNS` over the rows the caller's group may read
    and that hold today (`group_vehicle.known_rows`)."""

    return _registry(rows, plate_filter=_plate_filter(rows.grid_plate))


def vehicle_grid_schema() -> GridSchemaRead:
    """The served schema of the Vehicles grid, as `vehicle.public` hands it to the type
    generator (scripts/generate_openapi_schema.py)."""

    return grid_schema(VEHICLE_COLUMNS)
