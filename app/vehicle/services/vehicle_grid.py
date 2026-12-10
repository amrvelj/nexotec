"""The Vehicles grid's column registry (KAN-461 PR-3; ADR-060, FR-UI-01, FR-V-16, U-10,
ADR-179): every persisted `vehicle_mdm` field a column, each sortable and filterable
through `app.core.list_query`, or on `VEHICLE_EXCLUDED_COLUMNS` with the reason it is not
one; beside them the worked-out columns FR-V-16 names — the catalogue match's brand, model
and variant, and the current mileage (`models/vehicle_history.py`, `grid_*`, never stored).
`tests/vehicle/test_kan461_vehicle_grid.py` holds the lists to the model: a new column fails
until someone decides.

The default-visible set is FR-V-16's — vehicle number, VIN, brand, model, variant, first
registration, mileage, status — without the Kontrollschild: a plate is not a field of the
record but a row of the dealer group's register (ADR-039 as amended), never listed
(non-enumerable) and read only through the audited, limited guard (ADR-085). It is found
by exact match in the search box (FR-V-06, `services/search.py`), and is never a column
that sorts or a filter over the list.

The equipment lists (ADR-062) filter as text over their values — a car matches when one of
its codes or texts does — and sort by their first value; the provider's free text holds
one text per language and is matched in any of them."""

from typing import Any

from sqlalchemy import ColumnElement, exists, func, not_, select

from app.core.list_query import ColumnSpec, GridSchemaRead, Registry, grid_schema
from app.vehicle.models.vehicle_history import grid_json_values
from app.vehicle.models.vehicle_mdm import CatalogueMatchStatus, VehicleIdentifierKind, VehicleMdm, VehicleStatus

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


def _equipment(api_name: str, attribute: str) -> ColumnSpec:
    column = VehicleMdm.__table__.c[attribute]  # type: ignore[attr-defined]
    return ColumnSpec(
        api_name, None, "text", _L + api_name,
        sort_column=_grid(f"grid_{attribute}_sort"), filter_builder=_json_text_filter(column),
    )


VEHICLE_COLUMNS: Registry = (
    # FR-V-16's default-visible cells (the plate aside: the module docstring).
    ColumnSpec("vehicleNumber", VehicleMdm.vehicle_number, "text", _L + "vehicleNumber", default_visible=True),
    ColumnSpec("vin", VehicleMdm.vin, "text", _L + "vin", default_visible=True),
    ColumnSpec("make", _grid("grid_make"), "text", _L + "make", default_visible=True),
    ColumnSpec("model", _grid("grid_model"), "text", _L + "model", default_visible=True),
    ColumnSpec("variant", _grid("grid_variant"), "text", _L + "variant", default_visible=True),
    ColumnSpec(
        "firstRegistrationDate", VehicleMdm.first_registration_date, "date", _L + "firstRegistrationDate",
        default_visible=True,
    ),
    ColumnSpec("mileage", _grid("grid_mileage"), "number", _L + "mileage", default_visible=True),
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


def vehicle_grid_schema() -> GridSchemaRead:
    """The served schema of the Vehicles grid, as `vehicle.public` hands it to the type
    generator (scripts/generate_openapi_schema.py)."""

    return grid_schema(VEHICLE_COLUMNS)
