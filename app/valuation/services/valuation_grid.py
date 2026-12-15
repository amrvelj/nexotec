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
valuation number, the VIN and the plate are identifiers and keep byte order.

The plate (Anto, 2026-12-15, KAN-461) is the valuation's own copy, as typed that day - not
Vehicle's register, so no plate rule of Vehicle's applies (ADR-085, ADR-361). It is shown by
default, and sorts and filters as the search box finds it (KAN-1111): compared without spaces,
dots, dashes or case on both sides, since a valuation stored before KAN-948 keeps its spelling.
"""

import enum
import re
from typing import Any

from sqlalchemy import ColumnElement, func, not_, or_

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
_PLATE_SEPARATORS = re.compile(r"[\s.\-]")


def _compact(column: Any) -> Any:
    return func.replace(func.replace(func.replace(func.upper(column), " ", ""), ".", ""), "-", "")


def _plate_filter(operator: str, value: Any) -> ColumnElement[bool]:
    """«ZH 348117», «zh348117» and «ZH-348.117» are one plate; «ist nicht gleich» keeps the
    valuations naming no plate (ADR-102)."""

    wanted = _PLATE_SEPARATORS.sub("", value.upper())
    compact = _compact(Valuation.vehicle_plate)
    if operator == "contains":
        return compact.contains(wanted, autoescape=True)
    same = compact == wanted
    return same if operator == "equals" else or_(Valuation.vehicle_plate.is_(None), not_(same))


VALUATION_COLUMNS: Registry = (
    ColumnSpec("valuationNumber", Valuation.valuation_number, "text", _L + "number", default_visible=True),
    ColumnSpec("vehicle", Valuation.grid_vehicle, "text", _L + "vehicle", default_visible=True),  # type: ignore[attr-defined]
    ColumnSpec(
        "vehiclePlate", Valuation.vehicle_plate, "text", _L + "plate", default_visible=True,
        sort_column=Valuation.grid_plate_sort, filter_builder=_plate_filter,  # type: ignore[attr-defined]
    ),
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
