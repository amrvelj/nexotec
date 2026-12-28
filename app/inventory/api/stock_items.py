"""StockItem endpoints (WP-7 PR-1)."""

import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.concurrency import check_version, require_if_match
from app.core.config import get_settings
from app.core.idempotent_route import IdempotentRoute
from app.core.list_query import GridSchemaRead, ListQuery, Registry, parse_list_query
from app.core.permissions import (
    ModuleCode,
    ReadModule,
    require_entitlement,
    require_module_read,
    require_read,
    require_write,
)
from app.core.updated_since import UpdatedSince
from app.db import get_db
from app.inventory.api.stock_item_read import stock_item_read as _stock_item_read
from app.inventory.api.stock_item_read import stock_item_reads as _stock_item_reads
from app.inventory.models.stock_item import LifecycleStatus, StockItemCondition
from app.inventory.schemas.purchase import (
    NotionalInputTaxOverrideRequest,
    PurchaseDraftRead,
    PurchaseDraftWrite,
    PurchaseStornoRequest,
    RecordPurchaseRequest,
)
from app.inventory.schemas.stock_history import StockItemHistoryRead
from app.inventory.schemas.stock_item import (
    EarlierOdometerRead,
    PurchaseStornoRead,
    StockFiguresRead,
    StockHoldingList,
    StockHoldingRead,
    StockItemConditionChange,
    StockItemConfigurationAttach,
    StockItemCreateRequest,
    StockItemMarginRead,
    StockItemOrderUpdate,
    StockItemPage,
    StockItemRead,
    StockItemTakeOverUpdate,
    StockItemUpdate,
    StockItemVinCorrectionRequest,
)
from app.inventory.services import (
    odometer_mark,
    purchase_draft,
    stock_holding,
    stock_item_condition,
    stock_item_deletion,
    stock_list,
    stock_order,
    take_over,
)
from app.inventory.services import purchase as purchase_service
from app.inventory.services import stock_item as stock_item_service
from app.inventory.services.margin import GridMargin, betrieb_vat_rate, car_margin_at, grid_margin_expression
from app.inventory.services.stock_car_facts import StockFacts, read_stock_facts
from app.inventory.services.stock_grid import (
    DEFAULT_STOCK_ITEM_SORT,
    STOCK_ITEM_COLUMNS,
    StockPlates,
    names_the_car_facts,
    names_the_margin,
    names_the_plate,
    read_stock_plates,
    stock_item_columns,
    stock_item_grid_schema,
)
from app.inventory.services.stock_history import read_history
from app.inventory.services.supplier_lock import lock_supplier_contact

# KAN-198 (D-A-04): the entitlement gate runs before any role check; an
# unlicensed module is 404 for everyone (router-level, so every route).
# KAN-869: every route reads the «stock_items» row first — every role but the technician (decision 7).
router = APIRouter(
    tags=["inventory"],
    route_class=IdempotentRoute,
    dependencies=[Depends(require_entitlement(ModuleCode.SALES)), Depends(require_read("stock_items")), Depends(require_module_read(ReadModule.STOCK))],
)
settings = get_settings()


@router.post(
    "/inventory/stock-items",
    response_model=StockItemRead,
    status_code=201,
    description=(
        "Adds a car to this Betrieb's stock pipeline from the configuration the configurator produced. Every "
        "create lands as `lifecycleStatus: pipeline` — a `vin` sent with it is stored on the pipeline item, "
        "never put in stock (ADR-103, ADR-116; KAN-554). Booking the purchase "
        "(`POST /v1/inventory/stock-items/{id}/purchase`) is the only path to `in_stock`; it uses the stored "
        "VIN when the request sends none. Before KAN-554 a create with a `vin` went straight to `in_stock`. "
        "KAN-1263: a car the Betrieb already holds in stock is refused (409 `vin_already_in_stock`, naming the "
        "holder) whatever is sent — without `vin`, the configuration's VIN is the one checked."
    ),
)
def create_stock_item(
    body: StockItemCreateRequest,
    principal: Principal = Depends(require_write("stock_items")),
    db: Session = Depends(get_db),
):
    item = stock_item_service.create_stock_item(
        db, tenant_id=principal.tenant_id, data=body, actor_id=principal.user_id
    )
    return _stock_item_read(db, item, group_id=principal.group_id)


@router.get(
    "/inventory/stock-items/grid-schema",
    response_model=GridSchemaRead,
    description=(
        "KAN-461: the Stock grid's column registry — every field, its type, the conditions `filter` takes on it, "
        "whether it sorts, its label key, whether the grid shows it by default and (an enum) its options. The SPA "
        "derives its columns, sortability and filter fields from it."
    ),
)
def get_stock_item_grid_schema(principal: Principal = Depends(get_current_principal)):
    return stock_item_grid_schema()


def _legacy_filters(
    lifecycle_status: LifecycleStatus | None,
    condition: StockItemCondition | None,
    lifecycle_status_not: LifecycleStatus | None,
    condition_not: StockItemCondition | None,
) -> list[str]:
    """The hand-wired parameters before KAN-461, kept for one release as the
    registry predicates they always meant."""

    legacy = []
    if lifecycle_status is not None:
        legacy.append(f"lifecycleStatus:is:{lifecycle_status.value}")
    if condition is not None:
        legacy.append(f"condition:is:{condition.value}")
    if lifecycle_status_not is not None:
        legacy.append(f"lifecycleStatus:isNot:{lifecycle_status_not.value}")
    if condition_not is not None:
        legacy.append(f"condition:isNot:{condition_not.value}")
    return legacy


_SEARCH_IN = (
    "KAN-1205: where `q` looks — `all` (the default, as described under `q`) or `vehicle`, the car's "
    "name and colour only («Kundenansicht»: the search finds nothing the screen does not show)."
)


def _parsed_with_plates(
    db: Session, principal: Principal, filters: list[str], sort: str | None, limit: int, cursor: str | None
) -> tuple[ListQuery, StockPlates | None, GridMargin | None, StockFacts | None]:
    def parse(columns: Registry) -> ListQuery:
        return parse_list_query(
            columns, filters=filters, sort=sort, default_sort=DEFAULT_STOCK_ITEM_SORT, limit=limit, cursor=cursor
        )

    query = parse(STOCK_ITEM_COLUMNS)
    # KAN-1129 PR-4b: a sort or filter by the Kontrollschild runs on the Betrieb's plates, read once
    # from Vehicle (plain values) only when the request names it. KAN-1322: a sort or filter by
    # «Marge» runs on the Betrieb's margin expression (its VAT rate, read once) the same way.
    plates = None
    margin = None
    if names_the_plate(query):
        plates = read_stock_plates(db, tenant_id=principal.tenant_id, group_id=principal.group_id)
    if names_the_margin(query):
        margin = grid_margin_expression(betrieb_vat_rate(db, principal.tenant_id))
    # KAN-1321: a sort or filter by «Treibstoff», «Getriebe» or «PS» runs on the facts of the
    # Betrieb's cars, read once from Vehicle (plain values) only when the request names one.
    facts = read_stock_facts(db, tenant_id=principal.tenant_id) if names_the_car_facts(query) else None
    if plates is not None or margin is not None or facts is not None:
        query = parse(stock_item_columns(plates, margin, facts))
    return query, plates, margin, facts


@router.get("/inventory/stock-items", response_model=StockItemPage)
def list_stock_items(
    q: str | None = Query(
        default=None,
        description=(
            "Free text over the stock number, the VIN and the car's name; a Stammnummer (as stored or as "
            "`683.535.588`) or a Kontrollschild current in the caller's group also finds its car (KAN-922), "
            "and so does a whole VIN only the car's configuration or record carries (KAN-1263)."
        ),
    ),
    filter: list[str] | None = Query(
        default=None,
        description=(
            "KAN-461: one predicate per parameter, `field:operator[:value]`, repeatable (ANDed). Fields, operators "
            "and enum values come from `GET /v1/inventory/stock-items/grid-schema`; anything else is 422 "
            "(`details.reason`: unknown_field, operator_not_allowed, filter_malformed, invalid_filter_value). "
            "`in` and `between` take comma-separated values; dates are YYYY-MM-DD, money CHF with up to two "
            "decimals, day counts 0–36500; relative dates resolve in Europe/Zurich."
        ),
    ),
    lifecycle_status: LifecycleStatus | None = Query(
        default=None, deprecated=True, description="Before KAN-461; use `filter=lifecycleStatus:is:<code>`."
    ),
    condition: StockItemCondition | None = Query(
        default=None, deprecated=True, description="Before KAN-461; use `filter=condition:is:<code>`."
    ),
    lifecycle_status_not: LifecycleStatus | None = Query(
        default=None,
        deprecated=True,
        description="KAN-476's «ist nicht», before KAN-461; use `filter=lifecycleStatus:isNot:<code>`.",
    ),
    condition_not: StockItemCondition | None = Query(
        default=None,
        deprecated=True,
        description="KAN-476's «ist nicht», before KAN-461; use `filter=condition:isNot:<code>`.",
    ),
    sort: str | None = Query(
        default=None, description="Any grid-schema field that sorts, e.g. 'listPrice:asc,updatedAt:desc'"
    ),
    search_in: stock_list.SearchIn = Query(default="all", alias="searchIn", description=_SEARCH_IN),
    limit: int = Query(default=settings.pagination_default_limit, ge=1, le=settings.pagination_max_limit),
    cursor: str | None = Query(default=None),
    updated_since: UpdatedSince = None,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    filters = [*_legacy_filters(lifecycle_status, condition, lifecycle_status_not, condition_not), *(filter or [])]

    query, plates, margin, facts = _parsed_with_plates(db, principal, filters, sort, limit, cursor)
    rows, next_cursor, total, total_is_estimate = stock_list.list_stock_items(
        db,
        tenant_id=principal.tenant_id,
        group_id=principal.group_id,
        q=q,
        query=query,
        updated_since=updated_since,
        plates=plates,
        search_in=search_in,
        margin=margin,
        facts=facts,
    )
    return StockItemPage(
        items=_stock_item_reads(db, list(rows), group_id=principal.group_id),
        next_cursor=next_cursor,
        total=total,
        total_is_estimate=total_is_estimate,
    )


@router.get("/inventory/stock-items/figures", response_model=StockFiguresRead)
def get_stock_figures(
    q: str | None = Query(default=None, description="As on the list: the same free text."),
    filter: list[str] | None = Query(default=None, description="As on the list: the same predicates."),
    search_in: stock_list.SearchIn = Query(default="all", alias="searchIn", description=_SEARCH_IN),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """KAN-1205 (UIR-02; Anto, 22.12.2026): the key figures above the stock list — the cars the list
    holds with the same search and filters, counted and summed, never a page of them. Reads nothing
    it writes; the list's gates; «Lagerwert» withheld «ohne Preise» as the purchase price is, and
    (KAN-1322) «Marge» with its percent as the margin is (Bestand or Verkauf)."""

    query, plates, _margin, facts = _parsed_with_plates(db, principal, list(filter or []), None, 1, None)
    figures = stock_list.stock_figures(
        db,
        tenant_id=principal.tenant_id,
        group_id=principal.group_id,
        q=q,
        query=query,
        plates=plates,
        search_in=search_in,
        vat_rate=betrieb_vat_rate(db, principal.tenant_id),
        facts=facts,
    )
    return StockFiguresRead(
        vehicles=figures.vehicles,
        stock_value=figures.stock_value,
        prices=figures.prices,
        average_days_in_stock=figures.average_days_in_stock,
        over_red_days=figures.over_red_days,
        margin=figures.margin,
        margin_percent=figures.margin_percent,
    )


@router.get(
    "/inventory/stock-items/held",
    response_model=StockHoldingList,
    description=(
        "KAN-1263: the cars of this Betrieb's stock that are the car named — every item that has not left stock "
        "counts, pipeline or in stock, bought or not, oldest first. `q` counts only as a whole VIN, Stammnummer "
        "(as stored or as `683.535.588`) or Kontrollschild current in the caller's group; `vehicleId` names "
        "vehicle-mdm records. A car that is not held — unknown, another Betrieb's, left stock, or named by part "
        "of an identifier — is an empty list, never 403 or 404."
    ),
)
def list_held_stock_items(
    q: str | None = Query(default=None, max_length=64, description="A whole VIN, Stammnummer or Kontrollschild."),
    vehicle_id: list[uuid.UUID] | None = Query(
        default=None, alias="vehicleId", max_length=20, description="Vehicle-mdm record ids, repeatable (at most 20)."
    ),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    held = stock_holding.held_in_stock(
        db, tenant_id=principal.tenant_id, group_id=principal.group_id, query=q, vehicle_ids=vehicle_id or ()
    )
    return StockHoldingList(
        items=[
            StockHoldingRead(
                stock_item_id=item.id,
                stock_number=item.stock_number,
                vehicle_label=item.vehicle_label,
                vin=item.vin,
                vehicle_id=item.vehicle_id,
                created_at=item.created_at,
                lifecycle_status=item.lifecycle_status,
            )
            for item in held
        ]
    )


@router.get("/inventory/stock-items/{stock_item_id}", response_model=StockItemRead)
def get_stock_item(
    stock_item_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    return _stock_item_read(db, item, group_id=principal.group_id)


@router.get(
    "/inventory/stock-items/{stock_item_id}/history",
    response_model=StockItemHistoryRead,
    description=(
        "KAN-1265 PR 7–8 «Verlauf»: what happened to the car, every entry oldest first, never paged — its intake, "
        "then every change Stock audits on the car (the kinds `kind` lists). A day's photo writes of one kind by one "
        "user are one entry (`photoCount`). Each entry names its `kind` and facts (`params`), never a sentence; who by "
        "`actorId` (null for the system) and the name resolved on read (`actorLabel`). The figures a role reads «ohne "
        "Preise» are withheld (null); the purchase price is never sent."
    ),
)
def get_stock_item_history(
    stock_item_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
) -> StockItemHistoryRead:
    item = stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    return read_history(db, item=item, group_id=principal.group_id)


@router.get("/inventory/stock-items/{stock_item_id}/margin", response_model=StockItemMarginRead)
def get_stock_item_margin(
    stock_item_id: uuid.UUID,
    price: Decimal = Query(
        gt=0,
        max_digits=12,
        decimal_places=2,
        description="The sale price typed on the car page, gross CHF incl. MWST (ADR-057).",
    ),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """KAN-1265 PR 4: the price card's margin while the user types a sale price — computed where
    the stock read's is (KAN-1327, `services/margin.py`), so the screen never works it out.
    Reads nothing it writes; the same gates and the same withheld figures as the stock read."""

    item = stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    figures = car_margin_at(db, item, price=price)
    return StockItemMarginRead(
        cost_basis=figures.cost_basis, margin=figures.margin, margin_percent=figures.margin_percent
    )


@router.get("/inventory/stock-items/{stock_item_id}/earlier-odometer", response_model=EarlierOdometerRead)
def get_earlier_odometer(
    stock_item_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """KAN-1265 PR 12b: the km the purchase's take-over km is compared with, from the one place that works it
    out (`odometer_mark.earlier_odometer`), so the form's hint and amber line say what the booking will mark.
    Reads only; another Betrieb's car is 404."""

    item = stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    earlier = odometer_mark.earlier_odometer(db, item)
    return EarlierOdometerRead(km=earlier[0] if earlier else None, source=earlier[1] if earlier else None)


@router.patch("/inventory/stock-items/{stock_item_id}", response_model=StockItemRead)
def update_stock_item(
    stock_item_id: uuid.UUID,
    body: StockItemUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("stock_items")),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    check_version(item.version, if_match, entity_name="StockItem")
    item = stock_item_service.update_stock_item(db, item=item, data=body, actor_id=principal.user_id)
    return _stock_item_read(db, item, group_id=principal.group_id)


@router.delete(
    "/inventory/stock-items/{stock_item_id}",
    status_code=204,
    description=(
        "KAN-926 «Löschen» (FR-I-04): a pipeline car the business never bought and nothing holds. There is no undo: "
        "the car is taken in again as a new stock item, and its VIN and configuration are free for it. Open offers "
        "and pending contracts that name it are told it is gone. 409 with the first reason as `details.reason` and "
        "every one in `details.reasons`: `stock_item_delete_left_stock`, `stock_item_delete_bought` (a stornoed car "
        "too), `stock_item_delete_reserved`, `stock_item_delete_contract_live` (a trade-in whose contract is not "
        "cancelled), `stock_item_delete_listed` (`details.channels`), `stock_item_delete_purchase_draft` — the read's "
        "`deleteBlockedBy` — and `stock_item_delete_ledger` when `bookedEntries` is not the number of Wagenbuch "
        "entries the car has (the read's `bookedOnDelete.entryCount`): amounts nobody was told of. 404 once it is "
        "deleted."
    ),
)
def delete_stock_item(
    stock_item_id: uuid.UUID,
    booked_entries: int = Query(
        default=0,
        ge=0,
        alias="bookedEntries",
        description="How many Wagenbuch entries the person was told of before deleting (KAN-1727).",
    ),
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("stock_items")),
    db: Session = Depends(get_db),
) -> None:
    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    check_version(item.version, if_match, entity_name="StockItem")
    stock_item_deletion.delete_stock_item(db, item=item, actor_id=principal.user_id, entries_named=booked_entries)


@router.post("/inventory/stock-items/{stock_item_id}/configuration", response_model=StockItemRead)
def attach_configuration(
    stock_item_id: uuid.UUID,
    body: StockItemConfigurationAttach,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("stock_items")),
    db: Session = Depends(get_db),
):
    """KAN-463 — «Konfiguration zuordnen» for an item without one. KAN-1558: a configuration whose VIN
    another car the Betrieb holds in stock carries — on its item, its record or its configuration — is
    refused (409 `vin_already_in_stock`, naming the holder)."""

    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    check_version(item.version, if_match, entity_name="StockItem")
    item = stock_item_service.attach_configuration(
        db, item=item, configuration_id=body.configuration_id, actor_id=principal.user_id
    )
    return _stock_item_read(db, item, group_id=principal.group_id)


@router.post(
    "/inventory/stock-items/{stock_item_id}/condition",
    response_model=StockItemRead,
    description=(
        "FR-I-21 «Zustand ändern» (KAN-926): along PRD-Stock K-11's path only — new → demo, new → tagesz, "
        "demo ↔ tagesz (the read's `conditionChangeTargets`). `reason` is required (since KAN-926) and audited. "
        "422 `condition_unchanged`, `condition_change_not_allowed` (`details.allowed`)."
    ),
)
def change_condition(
    stock_item_id: uuid.UUID,
    body: StockItemConditionChange,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("stock_condition")),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    check_version(item.version, if_match, entity_name="StockItem")
    item = stock_item_condition.change_condition(
        db, item=item, condition=body.condition, reason=body.reason, actor_id=principal.user_id
    )
    return _stock_item_read(db, item, group_id=principal.group_id)


@router.post(
    "/inventory/stock-items/{stock_item_id}/vin-correction",
    response_model=StockItemRead,
    description=(
        "KAN-557 «VIN korrigieren» (ADR-116): corrects the VIN of a car this Betrieb bought — on the stock item, "
        "its vehicle-mdm record and its configuration together, each audited with the reason. Vehicle is asked "
        "first (its own transaction); a refusal there writes nothing here. 409 `vin_already_in_stock`, "
        "`vin_belongs_to_other_vehicle` (another record carries the VIN: one car, merged with «Merge into…»), "
        "`vin_names_merged_vehicle` (only another car's merged duplicate carries it: names the record that car "
        "lives on — the car's own merged duplicate gives the VIN up and takes the old one, KAN-730), "
        "`vin_correction_left_stock`, `vin_correction_needs_vehicle` (a car never bought: correct its "
        "configuration), `vehicle_vin_changed`, `vehicle_merged`; 422 `vin_unchanged`, `configuration_vin_differs`."
    ),
)
def correct_vin(
    stock_item_id: uuid.UUID,
    body: StockItemVinCorrectionRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("stock_vin_correction")),
    db: Session = Depends(get_db),
):
    """On the matrix's own "Stock VIN correction" row: the dealer manager
    (the ticket's «dealer manager, sales manager» — a manager is the Betrieb's
    manager flag, whatever their functional role)."""

    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    check_version(item.version, if_match, entity_name="StockItem")
    item = stock_item_service.correct_vin(db, item=item, data=body, actor_id=principal.user_id)
    return _stock_item_read(db, item, group_id=principal.group_id)


@router.post("/inventory/stock-items/{stock_item_id}/purchase", response_model=StockItemRead)
def record_purchase(
    stock_item_id: uuid.UUID,
    body: RecordPurchaseRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("stock_acquisition")),
    db: Session = Depends(get_db),
):
    lock_supplier_contact(db, body.supplier_contact_id)  # KAN-465, before the item's row lock
    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    check_version(item.version, if_match, entity_name="StockItem")
    item = purchase_service.record_purchase(db, item=item, data=body, actor_id=principal.user_id)
    return _stock_item_read(db, item, group_id=principal.group_id)


@router.patch(
    "/inventory/stock-items/{stock_item_id}/order",
    response_model=StockItemRead,
    description=(
        "KAN-1265 PR 9a «Bestellung erfassen»: the dealer's order of a car not yet bought — `orderedFromContactId` "
        "(«Bestellt bei»), `orderDate`, `expectedDelivery`. A field left out is kept, an explicit null clears it; a "
        "save that changes nothing steps no version. Audited on the car (its «Verlauf»). 409 `order_purchase_booked` "
        "(the purchase is booked), `order_trade_in` (a trade-in is not ordered); 422 `supplier_contact_unknown`, "
        "`supplier_contact_merged` (`details.field` `orderedFromContactId`). No supplier role is needed."
    ),
)
def record_order(
    stock_item_id: uuid.UUID,
    body: StockItemOrderUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("stock_acquisition")),
    db: Session = Depends(get_db),
):
    if "ordered_from_contact_id" in body.model_fields_set:
        lock_supplier_contact(db, body.ordered_from_contact_id)  # as the booking: before the item's row lock
    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    check_version(item.version, if_match, entity_name="StockItem")
    item = stock_order.record_order(db, item=item, data=body, actor_id=principal.user_id)
    return _stock_item_read(db, item, group_id=principal.group_id)


@router.patch(
    "/inventory/stock-items/{stock_item_id}/take-over",
    response_model=StockItemRead,
    description=(
        "KAN-1265 PR 12 (ruling dd): a bought car's take-over facts, changed in its «Einkauf» card — `keyCount`, "
        "`tyres`, `takeOverCondition`. A field left out is kept; `tyres` and `takeOverCondition` clear with null, "
        "`keyCount` cannot (422). A save that changes nothing steps no version. Audited on the car (its "
        "«Verlauf»). 409 `take_over_needs_purchase` before the booking, which records them."
    ),
)
def record_take_over(
    stock_item_id: uuid.UUID,
    body: StockItemTakeOverUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("stock_acquisition")),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    check_version(item.version, if_match, entity_name="StockItem")
    item = take_over.record_take_over(db, item=item, data=body, actor_id=principal.user_id)
    return _stock_item_read(db, item, group_id=principal.group_id)


@router.get(
    "/inventory/stock-items/{stock_item_id}/purchase-draft",
    response_model=PurchaseDraftRead,
    description=(
        "KAN-1265 PR 13a (rulings oo, pp): the purchase begun on this car and left with «Später weitermachen», as "
        "saved — any user of the Betrieb continues it. Its prices are null for a reader of Bestand «ohne Preise». "
        "404 when the car holds none."
    ),
)
def get_purchase_draft(
    stock_item_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_or_404(db, principal.tenant_id, stock_item_id)
    return purchase_draft.draft_read(db, item=item, group_id=principal.group_id)


@router.put(
    "/inventory/stock-items/{stock_item_id}/purchase-draft",
    response_model=PurchaseDraftRead,
    description=(
        "KAN-1265 PR 13a «Später weitermachen» (rulings oo, pp, qq): saves the purchase form as it stands — the "
        "whole draft, a field left out empty; kept as typed, the booking judges it. `If-Match` is the draft's own "
        "version, 0 while the car holds none; the car's version does not move. A save that changes nothing steps no "
        "version; none is audited. 409 `purchase_draft_purchase_booked`, `purchase_draft_left_stock`; 422 "
        "`supplier_contact_unknown`, `supplier_contact_merged` (no supplier role is needed before the booking). "
        "Booking the purchase removes the draft."
    ),
)
def save_purchase_draft(
    stock_item_id: uuid.UUID,
    body: PurchaseDraftWrite,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("stock_acquisition")),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    purchase_draft.save_draft(db, item=item, if_match=if_match, data=body, actor_id=principal.user_id)
    return purchase_draft.draft_read(db, item=item, group_id=principal.group_id)


@router.delete(
    "/inventory/stock-items/{stock_item_id}/purchase-draft",
    status_code=204,
    description=(
        "KAN-1265 PR 13a «Entwurf verwerfen» (ruling qq): removes the car's purchase draft, audited "
        "`purchase_draft_discarded` (its «Verlauf»). `If-Match` is the draft's version. 404 when the car "
        "holds none."
    ),
)
def discard_purchase_draft(
    stock_item_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("stock_acquisition")),
    db: Session = Depends(get_db),
) -> None:
    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    purchase_draft.discard_draft(db, item=item, if_match=if_match, actor_id=principal.user_id)


@router.post("/inventory/stock-items/{stock_item_id}/purchase/storno", response_model=PurchaseStornoRead)
def storno_purchase(
    stock_item_id: uuid.UUID,
    body: PurchaseStornoRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("stock_acquisition")),
    db: Session = Depends(get_db),
):
    """FR-I-05 «Einkauf stornieren» (KAN-146): on the matrix's "Stock
    acquisition, landed cost, storno" row, like the booking it reverses."""

    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    check_version(item.version, if_match, entity_name="StockItem")
    outcome = purchase_service.storno_and_name_listings(db, item=item, data=body, actor_id=principal.user_id)
    return PurchaseStornoRead(
        **_stock_item_read(db, outcome.item, group_id=principal.group_id).model_dump(),
        listed_on=outcome.listed_on,
    )


@router.patch("/inventory/stock-items/{stock_item_id}/purchase/notional-input-tax", response_model=StockItemRead)
def override_notional_input_tax(
    stock_item_id: uuid.UUID,
    body: NotionalInputTaxOverrideRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("stock_acquisition")),
    db: Session = Depends(get_db),
):
    item = stock_item_service.get_stock_item_for_update_or_404(db, principal.tenant_id, stock_item_id)
    check_version(item.version, if_match, entity_name="StockItem")
    item = purchase_service.override_notional_input_tax(db, item=item, data=body, actor_id=principal.user_id)
    return _stock_item_read(db, item, group_id=principal.group_id)
