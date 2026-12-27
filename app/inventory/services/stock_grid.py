"""The Stock grid's column registry (KAN-461; ADR-060, FR-UI-01, U-10): every
persisted `stock_item` field a column, each sortable and filterable through
`app.core.list_query`, or on `STOCK_ITEM_EXCLUDED_COLUMNS` with the reason
it is not a column. `tests/inventory/test_kan461_stock_grid.py` holds the two lists to
the model: a new column fails until someone decides.

The default-visible set is the grid's documented one (unchanged by
KAN-461; KAN-739 adds «Standort», Anto's ruling of 2026-11-15). KAN-1321 adds the car's
«Treibstoff», «Getriebe» and «PS»: Vehicle's facts, asked through `vehicle.public` and bound per
request (`services/stock_car_facts.py`) — Stock never reads vehicle-mdm's tables (rule 2).

KAN-1129 PR-4b (ADR-361): «Kontrollschild» is the car's current plate in the caller's group's
register. Stock holds no plate and never queries Vehicle's tables: when a request sorts or filters
by it, `read_stock_plates` asks `vehicle.public.current_plates` for the plates of the Betrieb's
cars in stock (plain values, one call) and `stock_item_columns` binds the column to them — the
filter as the matching cars' ids, the sort as a join to those values (ADR-384)."""

import dataclasses
import datetime as dt
import math
import re
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    ColumnElement,
    String,
    and_,
    any_,
    bindparam,
    case,
    false,
    func,
    not_,
    null,
    or_,
    select,
    type_coerce,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import Label
from sqlalchemy.sql.selectable import FromClause

from app.core.base import utcnow
from app.core.list_query import (
    IS_EMPTY,
    OPERATORS_BY_TYPE,
    ColumnSpec,
    GridSchemaRead,
    ListQuery,
    Registry,
    grid_schema,
)
from app.core.permissions import MARGIN_FIGURE, STOCK_FIGURE, VALUATION_FIGURE
from app.core.relative_dates import start_of_day, today_in_session_zone
from app.inventory.models.stock_item import (
    AgeingBucket,
    LifecycleStatus,
    PlateText,
    ReservationState,
    StockItem,
    StockItemCondition,
)
from app.inventory.services.margin import GridMargin
from app.inventory.services.stock_car_facts import StockFacts
from app.inventory.services.stock_item import AGEING_AMBER_MAX_DAYS, AGEING_GREEN_MAX_DAYS
from app.vehicle.public import current_plates

_L = "stockList.columns."


_ON_LOT_SINCE = StockItem.grid_on_lot_since  # type: ignore[attr-defined]


def on_lot_for_at_least(days: int, now: dt.datetime) -> ColumnElement[bool]:
    """`compute_days_in_stock(item) >= days` for the cars this list holds —
    never one that left stock (`left_stock_at` is excluded below), so the
    count runs to today: its Standtage started at least `days` whole days ago,
    from the purchase date where one is recorded (KAN-1319,
    `StockItem.grid_on_lot_since`). False for a pipeline car (no `in_stock_at`)."""

    # KAN-1575: Swiss calendar days, as `swiss_days_between` counts them — its Standtage are at
    # least `days` exactly when its Swiss lot date is on or before today − `days`, i.e. its
    # `grid_on_lot_since` falls before the Swiss midnight that starts the day after that one.
    today, _zone = today_in_session_zone(now)
    day_after = start_of_day(today - dt.timedelta(days=days - 1))
    return and_(StockItem.in_stock_at.is_not(None), _ON_LOT_SINCE < day_after)


def _bucket_clause(bucket: str, now: dt.datetime) -> ColumnElement[bool]:
    """The days on the lot `compute_ageing_bucket` reads as `bucket`:
    ≤ 60 green, ≤ 120 amber, else red."""

    past_green = on_lot_for_at_least(AGEING_GREEN_MAX_DAYS + 1, now)
    past_amber = on_lot_for_at_least(AGEING_AMBER_MAX_DAYS + 1, now)
    if bucket == AgeingBucket.GREEN.value:
        return and_(StockItem.in_stock_at.is_not(None), ~past_green)
    if bucket == AgeingBucket.AMBER.value:
        return and_(past_green, ~past_amber)
    return past_amber


def _ageing_bucket_filter(operator: str, value: Any) -> ColumnElement[bool]:
    now = utcnow()
    if operator == "in":
        return or_(false(), *(_bucket_clause(code, now) for code in value))
    clause = _bucket_clause(value, now)
    if operator == "is":
        return clause
    # «ist nicht»: a pipeline car (no bucket) is kept (ADR-102).
    return or_(StockItem.in_stock_at.is_(None), ~clause)


_MAX_FILTER_DAYS = 36_500  # a century on the lot: any larger count matches the same cars


def _days_in_stock_filter(operator: str, value: Any) -> ColumnElement[bool]:
    """KAN-926: the number filter over `daysInStock` (whole days, derived on
    read). A pipeline car has no days on the lot and matches no comparison; a
    fractional bound is read against whole days (≥ 30.5 is ≥ 31). «Nur leere»
    (KAN-1287) finds exactly those cars: `compute_days_in_stock` is None only
    without `in_stock_at`."""

    if operator == IS_EMPTY:
        return StockItem.in_stock_at.is_(None)
    now = utcnow()
    on_lot = StockItem.in_stock_at.is_not(None)

    def at_least(days: int) -> ColumnElement[bool]:
        if days <= 0:
            return on_lot
        return on_lot_for_at_least(min(days, _MAX_FILTER_DAYS + 1), now)

    def at_most(days: int) -> ColumnElement[bool]:
        if days < 0:
            return false()
        if days >= _MAX_FILTER_DAYS:
            return on_lot
        return and_(on_lot, ~on_lot_for_at_least(days + 1, now))

    if operator == "between":
        low, high = value
        return and_(at_least(math.ceil(low)), at_most(math.floor(high)))
    number = Decimal(value)
    if operator == "atLeast":
        return at_least(math.ceil(number))
    if operator == "greaterThan":
        return at_least(math.floor(number) + 1)
    if operator == "atMost":
        return at_most(math.floor(number))
    if operator == "lessThan":
        return at_most(math.ceil(number) - 1)
    if operator == "equals":
        if number != number.to_integral_value():
            return false()
        return and_(at_least(int(number)), at_most(int(number)))
    raise ValueError(f"daysInStock does not filter by {operator!r}")


_PLATE_SEPARATORS = re.compile(r"[\s.\-]")


def _compact_plate(plate: str) -> str:
    """A plate compared without spaces, dots, dashes or case, as on the Vehicles grid."""

    return _PLATE_SEPARATORS.sub("", plate.upper())


@dataclasses.dataclass(frozen=True)
class StockPlates:
    """The current plate of each car of the Betrieb's stock list, Vehicle's answer (plain values),
    and the grid column bound to them: `table` is those values as a row source the list joins by
    `vehicle_id` (None when no car has a plate), `column` the plate each row sorts by. `on_postgres`
    picks how the values travel (below)."""

    by_vehicle: dict[uuid.UUID, str]
    table: FromClause | None
    column: Label[str]
    on_postgres: bool


def _uuid_array(name: str, ids: list[uuid.UUID]) -> Any:
    return bindparam(name, ids, type_=ARRAY(PG_UUID(as_uuid=True)), unique=True)


def _plate_rows(pairs: list[tuple[uuid.UUID, str]]) -> FromClause:
    """The values as rows (vehicle_id, plate) on Postgres: two array parameters, whatever the
    number of cars — bound pair by pair, 5'000 cars cost about half a second to compile and send
    (measured, KAN-1129 PR-4b)."""

    return (
        func.unnest(
            _uuid_array("stock_plate_vehicle", [vehicle_id for vehicle_id, _ in pairs]),
            bindparam("stock_plate_value", [plate for _, plate in pairs], type_=ARRAY(String()), unique=True),
        )
        .table_valued("vehicle_id", "plate")
        .render_derived(name="stock_plate")
    )


def read_stock_plates(db: Session, *, tenant_id: uuid.UUID, group_id: uuid.UUID) -> StockPlates:
    """The plates of the cars the Betrieb's stock list holds (its own items not yet out of stock,
    each with a vehicle record), current on the Swiss day in the caller's group's register — one
    call through `vehicle.public` (rule 3), never a query of Vehicle's tables (rule 2). At the
    planning size that is 5'000 cars (Anto, 2026-11-15)."""

    on_postgres = db.get_bind().dialect.name == "postgresql"
    vehicle_ids = db.scalars(
        select(StockItem.vehicle_id).where(
            StockItem.tenant_id == tenant_id, StockItem.left_stock_at.is_(None), StockItem.vehicle_id.is_not(None)
        )
    ).all()
    by_vehicle = current_plates(db, group_id=group_id, vehicle_ids=[v for v in vehicle_ids if v is not None])
    if not by_vehicle:
        empty = type_coerce(null(), PlateText()).label("grid_plate")
        return StockPlates(by_vehicle={}, table=None, column=empty, on_postgres=on_postgres)
    if not on_postgres:
        # The SQLite fast lane (never verification, ADR-011) has no arrays: the plate per car as a CASE.
        mapped = case(*((StockItem.vehicle_id == vehicle_id, plate) for vehicle_id, plate in by_vehicle.items()))
        return StockPlates(
            by_vehicle=by_vehicle, table=None, column=type_coerce(mapped, PlateText()).label("grid_plate"),
            on_postgres=False,
        )
    table = _plate_rows(sorted(by_vehicle.items()))
    plate = type_coerce(table.c.plate, PlateText()).label("grid_plate")
    return StockPlates(by_vehicle=by_vehicle, table=table, column=plate, on_postgres=True)


def _plate_filter(plates: StockPlates):
    """Text conditions over the current plate, compared without spaces, dots, dashes or case;
    «ist nicht gleich» keeps the cars with no current plate (ADR-102). Matched in Python over
    Vehicle's answer, applied as the matching cars' ids (one array parameter on Postgres)."""

    def build(operator: str, value: Any) -> ColumnElement[bool]:
        wanted = _compact_plate(value)

        def matches(plate: str) -> bool:
            return wanted in _compact_plate(plate) if operator == "contains" else _compact_plate(plate) == wanted

        hits = sorted(vehicle_id for vehicle_id, plate in plates.by_vehicle.items() if matches(plate))
        held: ColumnElement[bool] = (
            StockItem.vehicle_id == any_(_uuid_array("stock_plate_hit", hits))
            if plates.on_postgres
            else StockItem.vehicle_id.in_(hits)
        )
        if operator == "notEquals":
            return or_(StockItem.vehicle_id.is_(None), not_(held))
        return held

    return build


def _unbound_plate_filter(operator: str, value: Any) -> ColumnElement[bool]:
    raise AssertionError("the plate column reads the caller's group's plates: run the list on stock_item_columns(…)")


def _unbound_margin_filter(operator: str, value: Any) -> ColumnElement[bool]:
    raise AssertionError("the margin column reads the business's VAT rate: run the list on stock_item_columns(…)")


def _unbound_fact_filter(operator: str, value: Any) -> ColumnElement[bool]:
    raise AssertionError("the car's facts are Vehicle's: run the list on stock_item_columns(…)")


# KAN-1321: the three facts Vehicle holds (`services/stock_car_facts.py`), each bound per request.
CAR_FACT_FIELDS: tuple[str, ...] = ("fuelType", "transmission", "powerPs")
_CODE_OPERATORS = ("equals", "notEquals", "isEmpty")
_BODY_REASON = (
    "KAN-1310: a configured car's body is its configuration's canonical reference code (ADR-044) — the "
    "screen ticks the list's values, so «enthält» would match a code nobody sees"
)
_CODE_REASON = (
    "KAN-1321: a canonical reference code (ADR-044) — the screen ticks the list's values, so «enthält» "
    "would match a code nobody sees; «Nur leere» finds the cars Vehicle knows none for"
)


STOCK_ITEM_COLUMNS: Registry = (
    # The documented default-visible set (StockListPage, ADR-060), decided by Anto in the attended
    # session of 22.12.2026 (KAN-1205): the car's facts, then availability, then money —
    # Lagernr., Fahrzeug, Zustand, Erstinverkehrsetzung, Kilometerstand, Aussenfarbe, Lagerstatus,
    # Reservation, Standort, Standtage, Effektivpreis; Treibstoff, Getriebe and PS after
    # Kilometerstand (KAN-1321). Marge (KAN-1322), Karosserie, Listenpreis, Einkaufsdatum, Einkaufspreis and Kontrollschild
    # show by themselves as the width allows (the list's `meta.auto`).
    ColumnSpec("stockNumber", StockItem.stock_number, "text", _L + "stockNumber", default_visible=True),
    ColumnSpec("vehicleLabel", StockItem.vehicle_label, "text", _L + "vehicle", default_visible=True),
    ColumnSpec(
        "condition",
        StockItem.condition,
        "enum",
        _L + "condition",
        default_visible=True,
        enum=StockItemCondition,
        enum_label_prefix="stockEnums.condition",
    ),
    ColumnSpec(
        "lifecycleStatus",
        StockItem.lifecycle_status,
        "enum",
        _L + "lifecycleStatus",
        default_visible=True,
        enum=LifecycleStatus,
        enum_label_prefix="stockEnums.lifecycleStatus",
    ),
    ColumnSpec(
        "reservationState",
        StockItem.reservation_state,
        "enum",
        _L + "reservationState",
        default_visible=True,
        enum=ReservationState,
        enum_label_prefix="stockEnums.reservationState",
    ),
    ColumnSpec("odometerKm", StockItem.odometer_km, "number", _L + "odometerKm", default_visible=True),
    # KAN-1321 (Anto, 22.12.2026, KAN-1205): Treibstoff, Getriebe and PS after «Kilometerstand», in
    # the default set — Vehicle's facts, never stored here (rules 1–2), read per request.
    ColumnSpec(
        "fuelType", None, "text", _L + "fuelType", default_visible=True,
        operators=_CODE_OPERATORS, operators_reason=_CODE_REASON,
        sort_column=StockItem.grid_fuel_type, filter_builder=_unbound_fact_filter,  # type: ignore[attr-defined]
    ),
    ColumnSpec(
        "transmission", None, "text", _L + "transmission", default_visible=True,
        operators=_CODE_OPERATORS, operators_reason=_CODE_REASON,
        sort_column=StockItem.grid_transmission, filter_builder=_unbound_fact_filter,  # type: ignore[attr-defined]
    ),
    ColumnSpec(
        # The power of the whole car: the system's where it has one, else the engine's (Anto, 24.12.2026).
        "powerPs", None, "number", _L + "powerPs", default_visible=True,
        operators=OPERATORS_BY_TYPE["number"],
        operators_reason="KAN-1321: every number condition, «Nur leere» included — a car Vehicle knows no power for",
        sort_column=StockItem.grid_power_ps, filter_builder=_unbound_fact_filter,  # type: ignore[attr-defined]
    ),
    ColumnSpec("effectivePrice", StockItem.effective_price, "money", _L + "effectivePrice", default_visible=True),
    # KAN-1205 (Anto, 22.12.2026, attended session): «Geändert» leaves the default set.
    ColumnSpec("updatedAt", StockItem.updated_at, "datetime", _L + "changed"),
    # KAN-739 (Anto, 2026-11-15): «Standort» joins the documented default-visible
    # set — the location's name, rule 2's copy beside `location_id`.
    ColumnSpec("locationLabel", StockItem.location_label, "text", _L + "location", default_visible=True),
    # KAN-1129 PR-4b (ADR-361; Anto, 2026-12-11: plates are shown wherever a car is, «very important
    # information»): the car's current Kontrollschild, as on the Vehicles grid. Bound to the caller's
    # group per request (`stock_item_columns`); this entry is the schema's.
    ColumnSpec(
        # KAN-1205: the list shows it by itself as the width allows (its `meta.auto`), last of those.
        "plate", None, "text", _L + "plate",
        sort_column=StockItem.grid_plate, filter_builder=_unbound_plate_filter,  # type: ignore[attr-defined]
    ),
    # KAN-1322 (Anto, 22.12.2026, KAN-1205): «Marge», the first of the columns the list shows by
    # itself as the width allows — the read's `margin` (services/margin.py, KAN-1327), a private
    # figure of Bestand and Verkauf: withheld «ohne Preise», it neither sorts nor filters
    # (ADR-370). It needs the Betrieb's VAT rate, so it is bound per request (`stock_item_columns`);
    # this entry is the schema's.
    ColumnSpec(
        "margin", None, "money", _L + "margin", figure=MARGIN_FIGURE,
        sort_column=StockItem.grid_margin, filter_builder=_unbound_margin_filter,  # type: ignore[attr-defined]
    ),
    # Every other persisted field, one click away.
    ColumnSpec("vin", StockItem.vin, "text", _L + "vin"),
    ColumnSpec("listPrice", StockItem.list_price, "money", _L + "listPrice"),
    ColumnSpec(
        "ageingBucket",
        None,
        "enum",
        _L + "ageingBucket",
        enum=AgeingBucket,
        enum_label_prefix="stockEnums.ageingBucket",
        # Derived on read from the purchase date, else in_stock_at (never
        # stored, KAN-1319): green first means the most recent arrival first.
        sort_column=_ON_LOT_SINCE,
        sort_inverted=True,
        filter_builder=_ageing_bucket_filter,
    ),
    # KAN-926 (FR-I-14): whole days on the lot, derived on read. Sorted by
    # the day the count starts (KAN-1319: the purchase date, else arrival; the
    # most recent first when ascending) — exact, as the list holds
    # only cars that have not left stock (`left_stock_at` is excluded below).
    ColumnSpec(
        "daysInStock",
        None,
        "number",
        _L + "daysInStock",
        default_visible=True,
        sort_column=_ON_LOT_SINCE,
        sort_inverted=True,
        filter_builder=_days_in_stock_filter,
        operators=OPERATORS_BY_TYPE["number"],
        operators_reason="KAN-1287: every number condition, «Nur leere» included — a pipeline car has no days "
        "on the lot, and the builder answers it",
    ),
    ColumnSpec("basePrice", StockItem.base_price, "money", _L + "basePrice"),
    ColumnSpec("purchasePrice", StockItem.purchase_price, "money", _L + "purchasePrice", figure=STOCK_FIGURE),
    ColumnSpec(
        "notionalInputTaxAmount", StockItem.notional_input_tax_amount, "money", _L + "notionalInputTaxAmount",
        figure=STOCK_FIGURE,
    ),
    ColumnSpec("isInvoiceable", StockItem.is_invoiceable, "boolean", _L + "isInvoiceable"),
    # KAN-465: the supplier contact's name (rule 2's copy) — `supplierLabel`, a
    # field of the read like every column; its header keeps the «Lieferant» key.
    ColumnSpec("supplierLabel", StockItem.supplier_label, "text", _L + "supplierName"),
    ColumnSpec("purchaseDate", StockItem.purchase_date, "date", _L + "purchaseDate"),
    ColumnSpec("orderDate", StockItem.order_date, "date", _L + "orderDate"),
    ColumnSpec("expectedDelivery", StockItem.expected_delivery, "date", _L + "expectedDelivery"),
    ColumnSpec("pipelineRef", StockItem.pipeline_ref, "text", _L + "pipelineRef"),
    ColumnSpec("configurationLabel", StockItem.configuration_label, "text", _L + "configuration"),
    # KAN-461: the persisted fields the grid did not offer yet.
    ColumnSpec("exteriorColour", StockItem.exterior_colour, "text", _L + "exteriorColour", default_visible=True),
    ColumnSpec(
        "bodyStyle", StockItem.body_style, "text", _L + "bodyStyle",
        operators=_CODE_OPERATORS, operators_reason=_BODY_REASON,
    ),
    ColumnSpec(
        "firstRegistrationDate",
        StockItem.first_registration_date,
        "date",
        _L + "firstRegistrationDate",
        default_visible=True,
    ),
    ColumnSpec("inStockAt", StockItem.in_stock_at, "datetime", _L + "inStockAt"),
    ColumnSpec("tradeInVin", StockItem.trade_in_vin, "text", _L + "tradeInVin"),
    ColumnSpec("tradeInSignedAt", StockItem.trade_in_signed_at, "datetime", _L + "tradeInSignedAt"),
    ColumnSpec(
        "supplierIsVatRegistered", StockItem.supplier_is_vat_registered, "boolean", _L + "supplierIsVatRegistered"
    ),
    ColumnSpec("purchaseInvoiceRef", StockItem.purchase_invoice_ref, "text", _L + "purchaseInvoiceRef"),
    ColumnSpec(
        "notionalInputTaxApplicable",
        StockItem.notional_input_tax_applicable,
        "boolean",
        _L + "notionalInputTaxApplicable",
    ),
    ColumnSpec("notionalInputTaxRate", StockItem.notional_input_tax_rate, "number", _L + "notionalInputTaxRate"),
    ColumnSpec(
        "notionalInputTaxOverridden",
        StockItem.notional_input_tax_overridden,
        "boolean",
        _L + "notionalInputTaxOverridden",
    ),
    ColumnSpec(
        "valuationRefAmount", StockItem.valuation_ref_amount, "money", _L + "valuationRefAmount", figure=VALUATION_FIGURE
    ),
    ColumnSpec("valuationRefValuedAt", StockItem.valuation_ref_valued_at, "datetime", _L + "valuationRefValuedAt"),
    ColumnSpec("valuationRefSource", StockItem.valuation_ref_source, "text", _L + "valuationRefSource"),
    ColumnSpec("createdAt", StockItem.created_at, "datetime", _L + "createdAt"),
    # KAN-1263's used-car facts: columns hidden by default, as every stored field not in Anto's set
    # (KAN-1205; ADR-060). The Betrieb's own list only: the group read does not carry them.
    ColumnSpec("lastMfkDate", StockItem.last_mfk_date, "date", _L + "lastMfkDate"),
    ColumnSpec("previousOwnerCount", StockItem.previous_owner_count, "number", _L + "previousOwnerCount"),
    ColumnSpec("serviceBookComplete", StockItem.service_book_complete, "boolean", _L + "serviceBookComplete"),
    ColumnSpec("internalNote", StockItem.internal_note, "text", _L + "internalNote"),
)

# Each persisted column that is not a grid column, and why (ADR-060: a
# stored field that cannot be put on screen is a defect — these are ids,
# bookkeeping or a scope, not a business fact of their own). FR-UI-01's PRD justification: PRD-Stock's delivery
# line for KAN-461 records this list.
STOCK_ITEM_EXCLUDED_COLUMNS: dict[str, str] = {
    "id": "the row's identity; the grid opens the car by it",
    "tenant_id": "the list's scope (rule 7), the same for every row",
    "version": "If-Match bookkeeping, no business fact",
    "created_by": "a user id with no label column; the History tab names it",
    "updated_by": "a user id with no label column; the History tab names it",
    "vehicle_id": "the vehicle-mdm record's id; the car is shown by its label and VIN",
    "configuration_id": "the configuration's id; shown by `configurationLabel`",
    "configuration_label_refreshed_at": "label-refresh bookkeeping (the three-column pattern)",
    "reserved_by_contract_id": "Sales' contract id; `reservationState` shows the reservation",
    "active_reservation_id": "the reservation row's id; `reservationState` shows the reservation",
    "trade_in_contact_id": "a contact id relayed from Sales with no label on the item",
    "supplier_contact_id": "the supplier contact's id; shown by `supplierLabel`, which links to it (KAN-465)",
    "supplier_label_refreshed_at": "label-refresh bookkeeping (the three-column pattern)",
    "valuation_ref_id": "the valuation's id; its amount, source and date are columns",
    "left_stock_at": "always empty in this list: a car that left stock is not in it (FR-I-12)",
    "ageing_checked_days": "the nightly ageing check's bookkeeping (KAN-926); the car shows `daysInStock`",
    "not_for_listing_at": "«Nicht inserieren» (KAN-1265 PR 6): the car page's line and badge say it; no list column asked",
    "not_for_listing_by": "the user id of «Nicht inserieren»; the car page names them by `notForListingByLabel`",
    "not_for_listing_by_label": "who chose «Nicht inserieren», on the car page's line only (KAN-1265 PR 6)",
    "deleted_at": "always empty in this list: a deleted car is not in it (KAN-926, FR-I-04)",
    "deleted_by": "always empty in this list, as `deleted_at` (KAN-926)",
    "deleted_by_label": "always empty in this list, as `deleted_at` (KAN-926)",
    "ordered_from_contact_id": "«Bestellt bei» (KAN-1265 PR 9a): the contact's id; the car page names it by `ordered_from_label`",
    "ordered_from_label": "«Bestellt bei» (KAN-1265 PR 9a), on the car page only; no list column asked",
    "ordered_from_label_refreshed_at": "label bookkeeping (rule 2's three-column pattern), no business fact",
    # KAN-1265 PR 12 (Anto, 25.12.2026, rulings cc, dd): the car page's «Einkauf» card shows them; not on the list.
    "key_count": "take-over fact (KAN-1265 PR 12): the «Einkauf» card shows it, not the Stock list (ruling dd)",
    "tyres": "take-over fact (KAN-1265 PR 12): the «Einkauf» card shows it, not the Stock list (ruling dd)",
    "take_over_condition": "take-over fact (KAN-1265 PR 12): internal free text on the «Einkauf» card (ruling dd)",
    "odometer_earlier_km": "the low-km mark (KAN-1265 PR 12): the car page's note, never the Stock list (ruling cc)",
    "odometer_earlier_source": "the low-km mark's source (KAN-1265 PR 12): the car page's note only (ruling cc)",
    "location_id": "the location's id; shown by `locationLabel` (KAN-739)",
    "location_label_refreshed_at": "label-refresh bookkeeping (the three-column pattern)",
}

DEFAULT_STOCK_ITEM_SORT: tuple[tuple[str, str], ...] = (("updatedAt", "desc"),)


def names_the_plate(query: ListQuery) -> bool:
    """The request sorts or filters by the plate, so the list needs the Betrieb's plates."""

    return any(field.api_name == "plate" for field in query.sort_fields) or any(
        f.spec.api_name == "plate" for f in query.filters
    )


def names_the_margin(query: ListQuery) -> bool:
    """The request sorts or filters by the margin, so the list needs the Betrieb's VAT rate."""

    return any(field.api_name == "margin" for field in query.sort_fields) or any(
        f.spec.api_name == "margin" for f in query.filters
    )


def names_the_car_facts(query: ListQuery) -> bool:
    """The request sorts or filters by «Treibstoff», «Getriebe» or «PS» (KAN-1321), so the list
    needs the facts of the Betrieb's cars."""

    return any(field.api_name in CAR_FACT_FIELDS for field in query.sort_fields) or any(
        f.spec.api_name in CAR_FACT_FIELDS for f in query.filters
    )


def stock_item_columns(
    plates: StockPlates | None = None, margin: GridMargin | None = None, facts: StockFacts | None = None
) -> Registry:
    """The registry a list request that names the plate, the margin or a car fact runs on:
    `STOCK_ITEM_COLUMNS` with the plate bound to `plates` (KAN-1129 PR-4b), the margin to the
    Betrieb's expression (KAN-1322: filtered by it, sorted by its `grid_margin` label, which the list
    binds with it) and the car's facts to `facts` (KAN-1321: filtered and sorted by Vehicle's values,
    each sorted by its `grid_*` label, which the list binds with them)."""

    fact_columns = (
        {
            "fuelType": (facts.fuel_type, "grid_fuel_type"),
            "transmission": (facts.transmission, "grid_transmission"),
            "powerPs": (facts.power_ps, "grid_power_ps"),
        }
        if facts is not None
        else {}
    )

    def bound(spec: ColumnSpec) -> ColumnSpec:
        if spec.api_name in fact_columns:
            expression, label = fact_columns[spec.api_name]
            return dataclasses.replace(spec, column=expression, sort_column=expression.label(label), filter_builder=None)
        if spec.api_name == "plate" and plates is not None:
            return dataclasses.replace(spec, sort_column=plates.column, filter_builder=_plate_filter(plates))
        if spec.api_name == "margin" and margin is not None:
            return dataclasses.replace(
                spec, column=margin.margin, sort_column=margin.margin.label("grid_margin"), filter_builder=None
            )
        return spec

    return tuple(bound(spec) for spec in STOCK_ITEM_COLUMNS)


def stock_item_grid_schema() -> GridSchemaRead:
    """The served schema of the Stock grid, as `inventory.public` hands it to
    the type generator (scripts/generate_openapi_schema.py; ADR-047)."""

    return grid_schema(STOCK_ITEM_COLUMNS)
