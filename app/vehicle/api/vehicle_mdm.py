"""VehicleMdm endpoints (WP-5 PR-9): identity editing and the one search box.
«Allocate to contact» is contact's write and lives at the composition
root (`app/api/v1/vehicle_parties.py`, KAN-634). No tenant scoping on reads —
VehicleMdm is a global fact; writes require the "vehicle_mdm" capability.
"""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.concurrency import check_version, require_if_match
from app.core.config import get_settings
from app.core.idempotent_route import IdempotentRoute
from app.core.list_query import GridSchemaRead, parse_list_query
from app.core.permissions import require_write
from app.db import get_db
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.schemas.vehicle_mdm import (
    VehicleListItem,
    VehicleMdmCreate,
    VehicleMdmCreateResult,
    VehicleMdmDetailRead,
    VehicleMdmMerge,
    VehicleMdmPage,
    VehicleMdmRead,
    VehicleMdmUpdate,
    VehicleSearchHit,
    VehicleSearchResult,
    VehicleStockItemLink,
)
from app.vehicle.services import plate as plate_service
from app.vehicle.services import vehicle_grid
from app.vehicle.services import vehicle_mdm as vehicle_mdm_service
from app.vehicle.services.group_vehicle import known_rows
from app.vehicle.services.merge import merge_vehicle_records
from app.vehicle.services.search import filter_vehicles, resolve_identifier
from app.vehicle.services.stock_holding import held_stock_item

router = APIRouter(tags=["vehicle-mdm"], route_class=IdempotentRoute)
settings = get_settings()


@router.get(
    "/vehicle-mdm/grid-schema",
    response_model=GridSchemaRead,
    description=(
        "KAN-461: the Vehicles grid's column registry — every field, its type, the conditions `filter` takes on "
        "it, whether it sorts, its label key, whether the grid shows it by default and (an enum) its options. "
        "The Kontrollschild is not a field: it is found by exact match in the search box (`q`, FR-V-06; ADR-039)."
    ),
)
def get_vehicle_grid_schema(principal: Principal = Depends(get_current_principal)):
    return vehicle_grid.vehicle_grid_schema()


@router.get("/vehicle-mdm/search", response_model=VehicleSearchResult)
def search_vehicles(
    q: str = "",
    filter: list[str] | None = Query(
        default=None,
        description=(
            "KAN-461: one predicate per parameter, `field:operator[:value]`, repeatable (ANDed with each other and "
            "with `q`'s filter). Fields, operators and enum values come from `GET /v1/vehicle-mdm/grid-schema`; "
            "anything else is 422 (`details.reason`: unknown_field, operator_not_allowed, filter_malformed, "
            "invalid_filter_value). `in` and `between` take comma-separated values; dates are YYYY-MM-DD, day "
            "counts 0–36500; relative dates resolve in Europe/Zurich. Applies to `filtered` only."
        ),
    ),
    sort: str | None = Query(default=None, description="Any grid-schema field, e.g. 'make:asc,mileage:desc'"),
    limit: int = Query(default=settings.pagination_default_limit, ge=1, le=settings.pagination_max_limit),
    cursor: str | None = Query(default=None),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """FR-V-06/FR-V-16: ONE search box, two behaviours, decided by the
    string's own shape — never a second field, never a mode the caller
    picks. When `q` resolves as an identifier, `resolved` (or
    `pickerCandidates`) carries the answer and `filtered` is an empty page
    (KAN-82): never a page unrelated to `q` beside the hit. Otherwise —
    free text, or an identifier-shaped string that found neither a hit nor
    a picker — `filtered` is the ordinary grid filtered by `q` and the
    other two are empty. The fall-through matters because the shapes are
    loose: a half-typed vehicle number (`F-0001`) or VIN prefix (`VF1`)
    looks like a plate, and must still filter; a real identifier that
    matches nothing filters to an empty page, i.e. "no such vehicle".
    `sort`, `filter`, the cursor and the count apply to `filtered` only;
    a malformed `sort` or `filter` is 422 even when `q` resolves.

    KAN-1339 (Anto, 2026-12-22): `filtered` holds only the cars the caller's
    dealer group has dealt with; it never browses the platform's cars. Any
    other car is found by its full VIN or its Stammnummer, as `resolved`
    (ADR-043). A whole vehicle number (F-000123) resolves only a car the
    group knows (KAN-1672), any other answers like a number that does not
    exist; a plate resolves in the group's register.

    The Vehicles screen keeps its grid where it was under a hit (FR-V-06,
    "resolves above the grid") by reading the unfiltered page itself.
    """

    # KAN-1112: the caller's group's list rows, and the registry bound to them.
    known = known_rows(db, group_id=principal.group_id)
    columns = vehicle_grid.vehicle_columns(known.rows)
    query = parse_list_query(
        columns, filters=filter, sort=sort, default_sort=vehicle_grid.DEFAULT_VEHICLE_SORT,
        limit=limit, cursor=cursor,
    )

    resolution = resolve_identifier(db, q, group_id=principal.group_id) if q else None
    if resolution is not None and (resolution.resolved or resolution.picker_candidates):
        return VehicleSearchResult(
            resolved=_search_hit(db, resolution.resolved, principal) if resolution.resolved else None,
            picker_candidates=resolution.picker_candidates,
            filtered=_page([], None, 0, False),
        )

    rows, next_cursor, total, total_is_estimate = filter_vehicles(db, text=q or None, query=query, known=known)
    return VehicleSearchResult(
        resolved=None,
        picker_candidates=[],
        filtered=_page(rows, next_cursor, total, total_is_estimate),
    )


def _search_hit(db: Session, vehicle: VehicleMdm, principal: Principal) -> VehicleSearchHit:
    """The resolved vehicle plus its Kontrollschild valid today (KAN-82, the Swiss day) in
    the caller's group's register — a plain read (KAN-1129, superseding ADR-085)."""

    read = VehicleMdmRead.model_validate(vehicle, from_attributes=True)
    current_plate = plate_service.current_plates(db, group_id=principal.group_id, vehicle_ids=[vehicle.id]).get(
        vehicle.id
    )
    return VehicleSearchHit(**read.model_dump(), current_plate=current_plate)


def _list_item(vehicle: VehicleMdm) -> VehicleListItem:
    """A grid row: the record and the worked-out cells (KAN-461 PR-3) — read from the
    list row it was ordered by, loaded with the page (`filter_vehicles`)."""

    read = VehicleMdmRead.model_validate(vehicle, from_attributes=True)
    return VehicleListItem(
        **read.model_dump(),
        variant=vehicle.trim,
        mileage=vehicle.grid_mileage,  # type: ignore[attr-defined]
        plate=vehicle.grid_plate,  # type: ignore[attr-defined]
        identifier_kind=vehicle.identifier_kind,
        ausstattung_codes=vehicle.ausstattung_codes or [],
        extras=vehicle.extras or [],
        eigenschaften=vehicle.eigenschaften or [],
        provider_ausstattung=vehicle.provider_ausstattung or {},
    )


def _page(rows: list[VehicleMdm], next_cursor: str | None, total: int, total_is_estimate: bool) -> VehicleMdmPage:
    return VehicleMdmPage(
        items=[_list_item(v) for v in rows],
        next_cursor=next_cursor,
        total=total,
        total_is_estimate=total_is_estimate,
    )


@router.post("/vehicle-mdm", response_model=VehicleMdmCreateResult, status_code=200)
def create_vehicle(
    body: VehicleMdmCreate,
    principal: Principal = Depends(require_write("vehicle_mdm")),
    db: Session = Depends(get_db),
):
    """Always 200, never 422/409 on a duplicate VIN (FR-V-15) — `created`
    tells the caller which case they're in; `vehicle` is a real, complete
    record either way, so the UI can offer to open it without a second call.
    Either way the car is in the caller's group's list from now on (KAN-1339).
    """

    vehicle, created = vehicle_mdm_service.create_or_get_vehicle_mdm(
        db, vin=body.vin, catalogue_variant_id=body.catalogue_variant_id, stammnummer=body.stammnummer,
        type_approval_number=body.type_approval_number, first_registration_date=body.first_registration_date,
        actor_id=principal.user_id, known_to_group=principal.group_id,
    )
    return VehicleMdmCreateResult(created=created, vehicle=VehicleMdmRead.model_validate(vehicle, from_attributes=True))


def _detail(db: Session, vehicle: VehicleMdm, principal: Principal) -> VehicleMdmDetailRead:
    """KAN-667: the record, and the stock car of the caller's own Betrieb
    (the token's tenant, never a parameter) that holds it — another
    Betrieb's stock is never named (rule 7). KAN-1129: and its current plate
    in the caller's group's register (the token's group), for the header."""

    held = held_stock_item(db, tenant_id=principal.tenant_id, vehicle_id=vehicle.id)
    read = VehicleMdmRead.model_validate(vehicle, from_attributes=True)
    return VehicleMdmDetailRead(
        **read.model_dump(),
        stock_item=(
            VehicleStockItemLink(id=held.stock_item_id, stock_number=held.stock_number) if held is not None else None
        ),
        current_plate=plate_service.current_plates(db, group_id=principal.group_id, vehicle_ids=[vehicle.id]).get(
            vehicle.id
        ),
    )


@router.get("/vehicle-mdm/{vehicle_id}", response_model=VehicleMdmDetailRead)
def get_vehicle(
    vehicle_id: uuid.UUID, principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)
):
    vehicle = vehicle_mdm_service.get_vehicle_mdm_or_404(db, vehicle_id)
    return _detail(db, vehicle, principal)


@router.patch("/vehicle-mdm/{vehicle_id}", response_model=VehicleMdmDetailRead)
def update_vehicle(
    vehicle_id: uuid.UUID,
    body: VehicleMdmUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("vehicle_mdm")),
    db: Session = Depends(get_db),
):
    """The identity fields (ADR-045). A VIN change on a car the caller's
    Betrieb holds in stock is 409 `vin_change_needs_vin_correction` (KAN-667):
    it is corrected there with «VIN korrigieren»."""

    vehicle = vehicle_mdm_service.get_vehicle_mdm_or_404(db, vehicle_id)
    check_version(vehicle.version, if_match, entity_name="VehicleMdm")
    vehicle = vehicle_mdm_service.update_vehicle_mdm(
        db, vehicle=vehicle, data=body, actor_id=principal.user_id, tenant_id=principal.tenant_id
    )
    return _detail(db, vehicle, principal)


@router.post("/vehicle-mdm/{vehicle_id}/merge", response_model=VehicleMdmDetailRead)
def merge_vehicle(
    vehicle_id: uuid.UUID,
    body: VehicleMdmMerge,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("vehicle_mdm")),
    db: Session = Depends(get_db),
):
    """KAN-524 (FR-V-12): «Zusammenführen mit…» — the record in the path is
    merged into `survivorId` for good; there is no unmerge, and every Betrieb
    shares both records. Any user who may edit vehicles may do it (Anto, Q1 B).
    Answers the survivor. Refusals: `services/merge.py::merge_vehicle_records`.
    Contacts' party rows and Stock's items follow when the fact is consumed."""

    survivor = merge_vehicle_records(
        db,
        duplicate_id=vehicle_id,
        survivor_id=body.survivor_id,
        duplicate_version=if_match,
        survivor_version=body.survivor_version,
        actor_id=principal.user_id,
        tenant_id=principal.tenant_id,
    )
    return _detail(db, survivor, principal)
