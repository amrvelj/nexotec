"""The catalogue grid's column registry (KAN-461 PR-4d; ADR-179, FR-UI-01, ADR-060: every column
sortable and filterable server-side). The catalogue's variants page is a page of the brand's
stored tree (`catalogue_tree`, KAN-892), so the registry is over `CatalogueTreeVersion`: each
column the grid shows sorts and filters by what the tree holds for it, through
`app.core.list_query` (`sort`, `filter=field:op[:value]`), and the grid reads which ones sort,
its filter fields and its default columns from `GET /v1/catalogue/variants/grid-schema`.

**The cell shows the stored variant, the sort reads the tree.** A row on screen is the master
variant `store_seen_variants` keeps for the tree row (fill-NULL, ADR-075): the same delivered
values for the same FzKey, so cell and sort agree — except where the car was identified or
opened earlier and the stored value was filled from that answer. The list price is the one case
that differs on purpose: the cell shows a stored price (with its net/gross flag) once the car
has been opened, the tree's latest list price before; the column sorts and filters by the tree's
(Anto, 2026-12-01: the tree's price is shown, never stored as the variant's), which the tree row
keeps beside its price history (`latest_list_price`) — read out of the JSON for every row, it
was 0.5-2.4 s at ten times a large brand.

**The coded columns** (fuel, body, drive, gearbox) hold the provider's raw codes in the tree.
A filter names a canonical value code and keeps a row holding any raw code the provider's code
map maps to it (unmapped: the user's 422, as before); the column sorts by the canonical code the
map gives the raw one, as every coded column on the layer sorts by its stored code. Both need
the Betrieb's provider and the asked vehicle kind, so the registry is bound per request
(`catalogue_variant_columns(binding)`); the served schema is the same for every binding.

Three columns the grid shows hold nothing the tree carries: the brand is the drill-down's scope
(one brand per page, so sorting or filtering by it changes nothing — it is offered all the
same, its condition asked of the stored trees once), and the trim and CO₂ are not in the tree at all (KAN-892,
KAN-917): they show «—» until a car is opened, so they neither sort nor filter, each with its
reason (FR-UI-01).

Every persisted column of `CatalogueTreeVersion` is read by a registry column
(`CATALOGUE_TREE_COLUMNS_READ`) or on `CATALOGUE_TREE_EXCLUDED_COLUMNS` with the reason it is not
one; `tests/vehicle/test_kan461_catalogue_grid.py` holds the lists to the model.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, Integer, Text, and_, case, cast, func, null, or_, select

from app.core.list_query import IS_EMPTY, OPERATORS_BY_TYPE, ColumnSpec, GridSchemaRead, Registry, grid_schema
from app.core.relative_dates import today_in_session_zone
from app.vehicle.models.catalogue_tree import CatalogueTreeSnapshot, CatalogueTreeVersion

_L = "catalogueBrowse.columns."
T = CatalogueTreeVersion

# The coded columns: API field → (canonical reference list, tree column).
CODED_COLUMNS: dict[str, tuple[str, Any]] = {
    "fuelType": ("fuel_type", T.fuel_code),
    "bodyStyle": ("body_style", T.body_code),
    "drivetrain": ("drivetrain", T.drive_code),
    "transmission": ("transmission", T.gearbox_code),
}


@dataclass(frozen=True)
class CodeBinding:
    """What a coded column needs of the request: the raw codes a canonical value maps from
    (refusing a value the map lacks with the user's 422), and the canonical code of each raw
    code the provider's map knows for a field."""

    raw_codes_for: Callable[[str, str], list[str]]  # (api field, canonical code) -> raw codes
    canonical_by_raw: Callable[[str], dict[str, str]]  # api field -> {raw code: canonical code}


def _year(value: Any) -> ColumnElement[int]:
    return func.nullif(value, 0, type_=Integer)


# The years the cell shows: the start as `catalogue_tree.to_master` stores it — the version's own
# (YYYYMM), else its model's first year; the end as `catalogue_tree.end_year` gives it, which
# `to_master` stores (KAN-1283).
PRODUCTION_FROM = func.coalesce(_year(T.production_from) // 100, _year(T.model_production_year_from), type_=Integer)
# KAN-1257 (Anto, 2026-12-21): a version with no end of its own ends with its generation (KAN-989),
# here as in the stored variant (`catalogue_tree.end_year`, KAN-1283), «Nur aktuelle Modelle» and the year filter.
PRODUCTION_TO = func.coalesce(_year(T.production_to) // 100, _year(T.model_production_year_to), type_=Integer)
# «Laufend»: no end of its own nor its generation's — still produced. It counts as reaching any
# year: it ends in every year from this year on, and it sorts as the latest end of all (last
# ascending, first descending; KAN-1257, Anto 2026-12-21, option 1).
_STILL_PRODUCED = PRODUCTION_TO.is_(None)
_STILL_PRODUCED_SORTS_AS = 999_999


def _reaches(operator: str, value: Any, this_year: int) -> bool:
    """Whether some whole year from `this_year` on meets the condition — whether a still-produced
    version is kept. A year is whole: «gleich 2026.5» meets none."""

    if operator == "between":
        low, high = value
        return math.ceil(max(low, this_year)) <= high
    return {
        "equals": lambda: value == int(value) and value >= this_year,
        "greaterThan": lambda: True,
        "lessThan": lambda: value > this_year,
        "atLeast": lambda: True,
        "atMost": lambda: value >= this_year,
    }[operator]()


def _production_to_filter(operator: str, value: Any) -> ColumnElement[bool]:
    """A condition on «Baujahr bis» keeps a version whose end matches it, and a still-produced one
    whenever a year from this year on meets the condition (KAN-1257): «mindestens» and «grösser
    als» always; «gleich», «höchstens» and «zwischen» when their (upper) year is this year or later;
    «kleiner als» when its year is after this year."""

    if operator == "between":
        low, high = value
        ended = and_(PRODUCTION_TO >= low, PRODUCTION_TO <= high)
    else:
        ended = {
            "equals": lambda: PRODUCTION_TO == value,
            "greaterThan": lambda: PRODUCTION_TO > value,
            "lessThan": lambda: PRODUCTION_TO < value,
            "atLeast": lambda: PRODUCTION_TO >= value,
            "atMost": lambda: PRODUCTION_TO <= value,
        }[operator]()
    return or_(ended, _STILL_PRODUCED) if _reaches(operator, value, today_in_session_zone()[0].year) else ended


# The Typenschein numbers as the cell reads them, «1AA001, 2AB111»: the stored JSON list without
# its brackets and quotes, so «enthält» never matches the punctuation; an empty list is no value
# (NULL), last in both directions like every column without one.
TYPE_APPROVALS = func.nullif(
    func.replace(func.replace(func.replace(cast(T.type_approval_numbers, Text), '"', ""), "[", ""), "]", ""),
    "",
    type_=Text,
)


def _brand_filter(operator: str, value: Any) -> ColumnElement[bool]:
    """The brand is the tree's (one per page): the condition is asked of the stored trees once
    (an uncorrelated subquery), never of every row's — the per-row read was 250 ms at ten times
    a large brand."""

    brand = CatalogueTreeSnapshot.brand
    if operator == "contains":
        matching = brand.icontains(value, autoescape=True)
    else:
        matching = func.lower(brand) == value.lower()
    trees = select(CatalogueTreeSnapshot.id).where(matching)
    return T.snapshot_id.not_in(trees) if operator == "notEquals" else T.snapshot_id.in_(trees)


def _refused(name: str) -> Callable[[str, Any], ColumnElement[bool]]:
    def builder(operator: str, value: Any) -> ColumnElement[bool]:
        raise AssertionError(f"{name} offers no condition")  # parse_filters refuses it first

    return builder


def _absent(api_name: str, label: str, reason: str) -> ColumnSpec:
    """A column the grid shows that the tree does not carry: it neither sorts nor filters."""

    return ColumnSpec(
        api_name, None, "text", _L + label,
        operators=(), operators_reason=reason, sortable=False, not_sortable_reason=reason,
        sort_column=null().label(f"grid_{api_name}"), filter_builder=_refused(api_name),
    )


def _coded(api_name: str, binding: CodeBinding | None, *, default_visible: bool) -> ColumnSpec:
    list_code, raw_column = CODED_COLUMNS[api_name]

    def builder(operator: str, value: Any) -> ColumnElement[bool]:
        assert binding is not None, "a coded filter is applied only by a bound registry"
        return raw_column.in_(binding.raw_codes_for(api_name, value))

    mapping = binding.canonical_by_raw(api_name) if binding is not None else {}
    sort_expr = case(mapping, value=raw_column, else_=None) if mapping else null()
    return ColumnSpec(
        api_name, None, "text", _L + api_name, default_visible=default_visible,
        operators=("equals",),
        operators_reason=f"one canonical {list_code} value, translated through the provider's code map (KAN-892)",
        sort_column=sort_expr.label(f"grid_{api_name}"), filter_builder=builder,
    )


def catalogue_variant_columns(binding: CodeBinding | None = None) -> Registry:
    """The registry; `binding` is the request's code map (None only for the served schema)."""

    return (
        ColumnSpec("variant", T.version, "text", _L + "variant", default_visible=True),
        ColumnSpec(
            "brand", None, "text", _L + "brand", default_visible=True,
            operators=("contains", "equals", "notEquals", "in"),
            operators_reason="the brand of the page's tree: «Nur leere» never applies (a tree has its brand)",
            # A page holds one brand's tree, so the brand sorts as its tree does: the snapshot id,
            # one value on every row of the page — the same order as the brand's name, at no cost
            # (the name read per row was 290-317 ms at the last page of ten times a large brand).
            sort_column=T.snapshot_id.label("grid_brand"), filter_builder=_brand_filter,
        ),
        ColumnSpec("modelGroup", T.model, "text", _L + "modelGroup", default_visible=True),
        _absent("trim", "trim", "the brand tree carries no trim; a car shows its own once opened (KAN-917)"),
        _coded("fuelType", binding, default_visible=True),
        _coded("bodyStyle", binding, default_visible=True),
        _coded("drivetrain", binding, default_visible=False),
        _coded("transmission", binding, default_visible=True),
        ColumnSpec("ps", T.ps, "number", _L + "ps", default_visible=True),
        ColumnSpec("kw", T.kw, "number", _L + "kw"),
        ColumnSpec("displacementCcm", T.displacement_ccm, "number", _L + "displacementCcm"),
        ColumnSpec("basePrice", T.latest_list_price, "money", _L + "basePrice"),
        ColumnSpec(
            "productionFrom", PRODUCTION_FROM, "number", _L + "productionFrom", default_visible=True,
            sort_column=PRODUCTION_FROM.label("grid_production_from"),
            operators=OPERATORS_BY_TYPE["number"],
            operators_reason="KAN-1288: every number condition, «Nur leere» included — a version with no start of "
            "its own whose model has none either shows no year; the expression's IS NULL finds it",
        ),
        ColumnSpec(
            "productionTo", None, "number", _L + "productionTo", default_visible=True,
            sort_column=func.coalesce(PRODUCTION_TO, _STILL_PRODUCED_SORTS_AS, type_=Integer).label("grid_production_to"),
            filter_builder=_production_to_filter,
            operators=tuple(op for op in OPERATORS_BY_TYPE["number"] if op != IS_EMPTY),
            operators_reason="KAN-1288: no «Nur leere» — an empty end is «Laufend», which reaches every year from "
            "this year on (KAN-1257), and «nur laufende» is «Nur aktuelle Modelle» (`currentOnly`) already",
        ),
        ColumnSpec(
            "typeApprovals", TYPE_APPROVALS, "text", _L + "typeApprovals",
            operators=("contains",),
            operators_reason="a version holds a list of Typenschein numbers: «enthält» finds one in it",
            sort_column=TYPE_APPROVALS.label("grid_type_approvals"),
        ),
        ColumnSpec("doors", T.doors, "number", _L + "doors", default_visible=True),
        ColumnSpec("seats", T.seats, "number", _L + "seats"),
        _absent("co2Gkm", "co2Gkm", "the brand tree carries no CO₂; a car shows its own once opened (KAN-892)"),
        # ADR-060: every other figure of the tree, one click away.
        ColumnSpec("gears", T.gears, "number", _L + "gears"),
        ColumnSpec("cylinders", T.cylinders, "number", _L + "cylinders"),
        ColumnSpec("totalKw", T.total_kw, "number", _L + "totalKw"),
        ColumnSpec("totalPs", T.total_ps, "number", _L + "totalPs"),
        ColumnSpec("weightEmptyKg", T.weight_empty_kg, "number", _L + "weightEmptyKg"),
        ColumnSpec("weightTotalKg", T.weight_total_kg, "number", _L + "weightTotalKg"),
    )


# The tree columns each registry column reads (a derived column names its own).
CATALOGUE_TREE_COLUMNS_READ: dict[str, tuple[str, ...]] = {
    "variant": ("version",),
    "modelGroup": ("model",),
    "fuelType": ("fuel_code",),
    "bodyStyle": ("body_code",),
    "drivetrain": ("drive_code",),
    "transmission": ("gearbox_code",),
    "ps": ("ps",),
    "kw": ("kw",),
    "displacementCcm": ("displacement_ccm",),
    "basePrice": ("latest_list_price",),
    "productionFrom": ("production_from", "model_production_year_from"),
    "productionTo": ("production_to", "model_production_year_to"),
    "typeApprovals": ("type_approval_numbers",),
    "doors": ("doors",),
    "seats": ("seats",),
    "gears": ("gears",),
    "cylinders": ("cylinders",),
    "totalKw": ("total_kw",),
    "totalPs": ("total_ps",),
    "weightEmptyKg": ("weight_empty_kg",),
    "weightTotalKg": ("weight_total_kg",),
}

# ADR-060: each persisted column of the tree that no grid column reads, with why. A new column
# fails the registry test until it is read or listed here.
CATALOGUE_TREE_EXCLUDED_COLUMNS: dict[str, str] = {
    "id": "the tree row's identity; the grid opens the stored variant",
    "snapshot_id": "the brand's stored tree the page is read from — the drill-down's scope (the brand column)",
    "fz_key": "the provider's key of the version (ADR-044: provider keys are never shown)",
    "vehicle_type": "the provider's vehicle type, the drill-down's kind (its scope, one per page)",
    "vehicle_type_nr": "the provider's number of that vehicle type (ADR-044)",
    "brand_nr": "the provider's brand number (ADR-044); the brand column shows the brand",
    "model_search": "the provider's search form of the model's name; the model column shows the name",
    "model_fr": "the French form of the model's name the provider delivers beside it; shown as delivered",
    "version_fr": "the French form of the version's name the provider delivers beside it; shown as delivered",
    "model_group_key": "the generation's key — the drill-down's generation chips, the page's scope",
    "catalogue_prices": "the list price per model year; the price column shows and sorts by the latest (`latest_list_price`)",
}

def catalogue_variant_grid_schema() -> GridSchemaRead:
    """The served schema of the catalogue grid, as `vehicle.public` hands it to the type
    generator (scripts/generate_openapi_schema.py). The same for every request."""

    return grid_schema(catalogue_variant_columns())
