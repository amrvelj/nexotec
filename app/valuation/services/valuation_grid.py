"""The valuation list's column registry (KAN-461 PR-4a; ADR-179, FR-UI-01, ADR-060:
every column sortable and filterable server-side). Each field the list shows sorts and
filters through `app.core.list_query`; the grid reads which ones sort, its filter fields
and its default columns from `GET /v1/valuations/grid-schema`.

Every persisted column of `Valuation` is a registry column or on
`VALUATION_EXCLUDED_COLUMNS` with the reason it is not one;
`tests/valuation/test_kan461_valuation_grid.py` holds the two lists to the model, so a new
column fails until someone decides.

Two columns are worked out, never stored (deferred expressions on `Valuation`): «Fahrzeug»
(make, model and trim, else the VIN - the list's cell) and the status (ADR-066: derived on
read; it sorts in the order a valuation passes it, draft → valid → expired → used). The list's
chips («Gültig», «Läuft ab», «Abgelaufen», «Ohne Kunde», «Meine») and the search box stay as
they were; a filter is ANDed with them.

Word columns sort under `nexotec_text_sort` (ADR-190, applied by `SortField`); the
valuation number and the VIN are identifiers and keep byte order.
"""

import enum

from app.core.list_query import ColumnSpec, GridSchemaRead, Registry, grid_schema
from app.core.permissions import VALUATION_FIGURE
from app.valuation.models.valuation import Valuation, ValuationSource


class ValuationStatus(str, enum.Enum):
    """The derived status (`services/valuation.py::derive_status`), as the list filters it."""

    DRAFT = "draft"
    VALID = "valid"
    EXPIRED = "expired"
    USED = "used"


_L = "valuationsList.columns."

VALUATION_COLUMNS: Registry = (
    ColumnSpec("valuationNumber", Valuation.valuation_number, "text", _L + "number", default_visible=True),
    ColumnSpec("vehicle", Valuation.grid_vehicle, "text", _L + "vehicle", default_visible=True),  # type: ignore[attr-defined]
    ColumnSpec("contactLabel", Valuation.contact_label, "text", _L + "contact", default_visible=True),
    ColumnSpec("mileage", Valuation.mileage, "number", _L + "mileage", default_visible=True),
    ColumnSpec(
        "finalOffer", Valuation.final_offer, "money", _L + "finalOffer", default_visible=True, figure=VALUATION_FIGURE
    ),
    ColumnSpec(
        "source", Valuation.source, "enum", _L + "source", default_visible=True,
        enum=ValuationSource, enum_label_prefix="valuationSource",
    ),
    ColumnSpec(
        "status", Valuation.grid_status, "enum", _L + "status", default_visible=True,  # type: ignore[attr-defined]
        enum=ValuationStatus, enum_label_prefix="valuationEnums.status",
        sort_column=Valuation.grid_status_rank,  # type: ignore[attr-defined]
    ),
    ColumnSpec("validUntil", Valuation.valid_until, "datetime", _L + "validUntil", default_visible=True),
    # ADR-060: every other fact of the valuation, one click away.
    ColumnSpec("configurationLabel", Valuation.configuration_label, "text", _L + "configuration"),
    ColumnSpec("vehicleMake", Valuation.vehicle_make, "text", _L + "make"),
    ColumnSpec("vehicleModel", Valuation.vehicle_model, "text", _L + "model"),
    ColumnSpec("vehicleTrim", Valuation.vehicle_trim, "text", _L + "trim"),
    ColumnSpec("vehicleVin", Valuation.vehicle_vin, "text", _L + "vin"),
    ColumnSpec("vehicleFirstRegistration", Valuation.vehicle_first_registration, "date", _L + "firstRegistration"),
    ColumnSpec("providerValue", Valuation.provider_value, "money", _L + "providerValue", figure=VALUATION_FIGURE),
    ColumnSpec("note", Valuation.note, "text", _L + "note"),
    ColumnSpec("validFrom", Valuation.valid_from, "date", _L + "validFrom"),
    ColumnSpec("usedAt", Valuation.used_at, "datetime", _L + "usedAt"),
    ColumnSpec("createdAt", Valuation.created_at, "datetime", _L + "createdAt"),
    ColumnSpec("updatedAt", Valuation.updated_at, "datetime", _L + "updatedAt"),
)

# ADR-060: each persisted column that is no grid column, with why. A new column of `Valuation`
# fails the registry test until it is a column or listed here.
VALUATION_EXCLUDED_COLUMNS: dict[str, str] = {
    "id": "the row's identity; the list opens the valuation by it",
    "tenant_id": "the list's scope (rule 7; tenant-private, ADR-029), the same for every row",
    "version": "If-Match bookkeeping, no business fact",
    "vehicle_id": "the vehicle record's id; the car is shown by `vehicle` and its own columns",
    "configuration_id": "the configuration's id; shown by `configurationLabel`",
    "configuration_label_refreshed_at": "label-refresh bookkeeping (the three-column pattern)",
    "contact_id": "the contact's id; shown by `contactLabel` (none: «Ohne Kunde», the chip)",
    "contact_label_refreshed_at": "label-refresh bookkeeping (the three-column pattern)",
    "vehicle_plate": (
        "held back for Anto's decision on KAN-461 (2026-12-12): the plate typed on the valuation is its own "
        "tenant-private copy, not vehicle's register (ADR-039 governs that one), and the list's rows "
        "already carry it and the search box matches it (KAN-1111). The list had no plate column before; whether "
        "it gets one is a question of what a user sees (ADR-060), so it stays as it was until he rules"
    ),
    "is_draft": "shown by `status` (draft), which it derives with `valid_until` and `used_at` (ADR-066)",
    "supersedes_valuation_id": "the earlier valuation's id; the detail links it («Neu bewerten», ADR-066)",
    "provider_quote_id": "the auto-i-dat quote's id; the figure is `providerValue`, the quote is on the detail",
    "created_by": "a user id with no label column; the «Meine» chip filters by it",
    "updated_by": "a user id with no label column; the valuation's history names who changed it",
}

DEFAULT_VALUATION_SORT = (("createdAt", "desc"),)


def valuation_grid_schema() -> GridSchemaRead:
    """The served schema of the valuation list, as `valuation.public` hands it to the type
    generator (scripts/generate_openapi_schema.py; ADR-047)."""

    return grid_schema(VALUATION_COLUMNS)
