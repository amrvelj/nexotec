"""The Vehicles grid's column registry (KAN-461 PR-3; ADR-060, FR-UI-01, FR-V-16, U-10,
ADR-179): every persisted `vehicle_mdm` field a column, each sortable and filterable
through `app.core.list_query`, or on `VEHICLE_EXCLUDED_COLUMNS` with the reason it is not
one; beside them the worked-out columns FR-V-16 names — the catalogue match's brand, model
and variant, and the current mileage (`models/vehicle_history.py`, `grid_*`, never stored).
`tests/vehicle/test_kan461_vehicle_grid.py` holds the lists to the model: a new column fails
until someone decides.

The default-visible set is FR-V-16's — vehicle number, Kontrollschild, VIN, brand, model,
variant, first registration, mileage, status. The plate is not a field of the record but a row
of the dealer group's register (ADR-039 as amended), read only through `services/plate.py`;
since Anto's ruling of 2026-12-15 (KAN-1168: «the most searched info on all the vehicles») it is
a column like any other, sorting and filtering in SQL. Which register it reads is the caller's
group's, so its expression is bound per request: the list runs on `vehicle_columns(group_id=…)`,
never on `VEHICLE_COLUMNS` itself, whose plate entry serves the schema and the guards and refuses
to filter. Its text conditions ignore spaces, dots and dashes and the letter case («zh123456»,
«ZH 123 456» and «ZH 123456» are one plate), as the search box spells a typed plate
(`normalise_kontrollschild`). The search box still resolves an exact plate to its car (FR-V-06).

The equipment lists (ADR-062) filter as text over their values — a car matches when one of
its codes or texts does — and sort by their first value; the provider's free text holds
one text per language and is matched in any of them."""

import dataclasses
import re
import uuid
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, func, not_, or_, select

from app.core.list_query import OPERATORS_BY_TYPE, ColumnSpec, GridSchemaRead, Registry, grid_schema
from app.vehicle.models.vehicle_history import grid_json_values
from app.vehicle.models.vehicle_mdm import CatalogueMatchStatus, VehicleIdentifierKind, VehicleMdm, VehicleStatus
from app.vehicle.services import plate as plate_service

_L = "vehiclesList.columns."
_E = "vehiclesList."


def _grid(name: str) -> Any:
    """A worked-out column of `VehicleMdm` (`models/vehicle_history.py`, `grid_*`)."""

    return getattr(VehicleMdm, name)


def _json_text_filter(column: Any) -> Any:
    """Text conditions over an equipment list: a car matches when one of its values does;
    «ist nicht gleich» keeps the cars with no such value, an empty list included (ADR-102)."""

    def build(operator: str, value: Any) -> ColumnElement[bool]:
        values = grid_json_values(column)
        if operator == "contains":
            match = values.c.value.icontains(value, autoescape=True)
        else:
            match = func.lower(values.c.value) == value.lower()
        carries = exists(select(1).select_from(values).where(match))
        return not_(carries) if operator == "notEquals" else carries

    return build


_PLATE_SEPARATORS = re.compile(r"[\s.\-]")


def _plate_filter(column: Any, *, group_id: uuid.UUID) -> Any:
    """Text conditions over the current plate, compared without spaces, dots or dashes and
    without case on both sides (the register stores «ZH 123456»); «ist nicht gleich» keeps the
    cars with no current plate (ADR-102). «enthält» and «ist gleich» first narrow to the cars
    whose current plate in the group matches (`plate.current_plate_candidates`), then hold
    each to the plate the row shows - the same answer, without working out every car's plate."""

    def compact(plate: Any) -> Any:
        return func.replace(func.upper(plate), " ", "")

    def build(operator: str, value: Any) -> ColumnElement[bool]:
        wanted = _PLATE_SEPARATORS.sub("", value.upper())

        def matches(plate: Any) -> ColumnElement[bool]:
            if operator == "contains":
                return compact(plate).contains(wanted, autoescape=True)
            return compact(plate) == wanted

        if operator == "notEquals":
            return or_(column.is_(None), not_(matches(column)))
        candidates = plate_service.current_plate_candidates(group_id=group_id, matches=matches)
        return and_(VehicleMdm.id.in_(candidates), matches(column))

    return build


def _unbound_plate_filter(operator: str, value: Any) -> ColumnElement[bool]:
    raise AssertionError(
        "the plate column reads the caller's group's register: run the list on vehicle_columns(group_id=…)"
    )


def _equipment(api_name: str, attribute: str) -> ColumnSpec:
    column = VehicleMdm.__table__.c[attribute]  # type: ignore[attr-defined]
    return ColumnSpec(
        api_name, None, "text", _L + api_name,
        sort_column=_grid(f"grid_{attribute}_sort"), filter_builder=_json_text_filter(column),
    )


VEHICLE_COLUMNS: Registry = (
    # FR-V-16's default-visible cells.
    ColumnSpec("vehicleNumber", VehicleMdm.vehicle_number, "text", _L + "vehicleNumber", default_visible=True),
    # Bound to the caller's group per request (`vehicle_columns`); this entry is the schema's.
    ColumnSpec(
        "plate", None, "text", _L + "plate", default_visible=True,
        sort_column=_grid("grid_plate"), filter_builder=_unbound_plate_filter,
    ),
    ColumnSpec("vin", VehicleMdm.vin, "text", _L + "vin", default_visible=True),
    ColumnSpec("make", _grid("grid_make"), "text", _L + "make", default_visible=True),
    ColumnSpec("model", _grid("grid_model"), "text", _L + "model", default_visible=True),
    ColumnSpec("variant", _grid("grid_variant"), "text", _L + "variant", default_visible=True),
    ColumnSpec(
        "firstRegistrationDate", VehicleMdm.first_registration_date, "date", _L + "firstRegistrationDate",
        default_visible=True,
    ),
    ColumnSpec(
        "mileage", _grid("grid_mileage"), "number", _L + "mileage", default_visible=True,
        operators=OPERATORS_BY_TYPE["number"],
        operators_reason="KAN-1287: every number condition, «Nur leere» included — a car without an odometer "
        "reading has no mileage, and the expression's IS NULL finds it",
    ),
    ColumnSpec(
        "vehicleStatus", VehicleMdm.vehicle_status, "enum", _L + "status", default_visible=True,
        enum=VehicleStatus, enum_label_prefix=_E + "status",
    ),
    # Every other field, one click away.
    ColumnSpec("stammnummer", VehicleMdm.stammnummer, "text", _L + "stammnummer"),
    ColumnSpec("typeApprovalNumber", VehicleMdm.type_approval_number, "text", _L + "typeApprovalNumber"),
    ColumnSpec(
        "catalogueMatchStatus", VehicleMdm.catalogue_match_status, "enum", _L + "matchStatus",
        enum=CatalogueMatchStatus, enum_label_prefix=_E + "matchStatus",
    ),
    ColumnSpec(
        "identifierKind", VehicleMdm.identifier_kind, "enum", _L + "identifierKind",
        enum=VehicleIdentifierKind, enum_label_prefix=_E + "identifierKind",
    ),
    _equipment("ausstattungCodes", "ausstattung_codes"),
    _equipment("extras", "extras"),
    _equipment("eigenschaften", "eigenschaften"),
    _equipment("providerAusstattung", "provider_ausstattung"),
    ColumnSpec("createdAt", VehicleMdm.created_at, "datetime", _L + "createdAt"),
    ColumnSpec("updatedAt", VehicleMdm.updated_at, "datetime", _L + "updatedAt"),
)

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


def vehicle_columns(*, group_id: uuid.UUID) -> Registry:
    """The registry a list request runs on: `VEHICLE_COLUMNS` with the plate bound to the
    caller's group's register (KAN-1168). The plate's expression is the registry's
    `plate_column(…)`, which the list also loads into each row (`search.filter_vehicles`)."""

    plate = plate_service.current_plate_column(group_id=group_id)
    return tuple(
        dataclasses.replace(spec, sort_column=plate, filter_builder=_plate_filter(plate, group_id=group_id))
        if spec.api_name == "plate"
        else spec
        for spec in VEHICLE_COLUMNS
    )


def plate_column(registry: Registry) -> Any:
    """The plate expression a `vehicle_columns` registry is bound to."""

    (spec,) = (spec for spec in registry if spec.api_name == "plate")
    if spec.filter_builder is _unbound_plate_filter:
        raise AssertionError("an unbound registry: run the list on vehicle_columns(group_id=…)")
    return spec.sort_column


def vehicle_grid_schema() -> GridSchemaRead:
    """The served schema of the Vehicles grid, as `vehicle.public` hands it to the type
    generator (scripts/generate_openapi_schema.py)."""

    return grid_schema(VEHICLE_COLUMNS)
