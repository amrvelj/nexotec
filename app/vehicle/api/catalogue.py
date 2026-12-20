"""Catalogue browse & facet search endpoints (FR-C-01) — `/v1/catalogue/*`,
**read from the shared catalogue tree cache** since KAN-892 (ADR-112 as
amended 2026-12-01).

Authenticated read on the Betrieb's own connection and licence option: the
browser asks for a vehicle kind, a brand, a model group and a page, and the
vehicle API answers from the brand's stored tree — zero provider requests
while it is fresh, one (`/vehiclecatalog/brands`) when it is absent or older
than 30 days (two hops at most, rule 11; the gateway runs in process). Every
variant a page shows is stored once as master data (ADR-075), so
`GET /catalogue/variants/{id}` and the configurator read a stored row. A
Betrieb without a connection, a refused fetch and a provider outage with
nothing stored are **states** on a 200 answer (`notConfigured`,
`notInContract`, `unavailable`), never a 500 or a 503 (Anto, 2026-11-07).

Bounded by `tests/architecture/test_catalogue_browse_asks_the_provider_at_most_once.py`
(a fresh tree sends nothing, an absent or stale one one request) and
`tests/architecture/test_no_bulk_catalogue_retrieval.py` (one tree per brand
and vehicle type, never in a loop, never by a job).
"""

import re
import uuid
from decimal import Decimal
from typing import Final

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import AccessRole, Principal, get_current_principal
from app.core.errors import ForbiddenError, NotFoundError, UnprocessableEntityError
from app.core.idempotent_route import IdempotentRoute
from app.core.list_query import GridSchemaRead, parse_filters, parse_list_sort
from app.db import get_db
from app.vehicle.models.catalogue import ModelVariant
from app.vehicle.schemas.catalogue import (
    CatalogueBrandPage,
    CatalogueBrandRead,
    CatalogueBrowseMode,
    CatalogueBrowseState,
    CatalogueFacetsRead,
    CatalogueFacetValue,
    CatalogueModelGroupPage,
    CatalogueModelGroupRead,
    CatalogueRefusalRead,
    CatalogueVariantPage,
    CatalogueVariantPrice,
    CatalogueVariantRead,
)
from app.vehicle.schemas.spec_block import VehicleSpecBlockRead
from app.vehicle.schemas.vehicle_mdm import (
    CatalogueColourRead,
    CatalogueDetailStateRead,
    CatalogueDetailStatesRead,
    CatalogueImageRead,
    CatalogueOptionRead,
    CatalogueOptionRelationRead,
    CatalogueSpecificationRead,
    CatalogueTyreSpecRead,
    EnergyLabelFetchRead,
)
from app.vehicle.services import catalogue_browse, catalogue_details, catalogue_entitlements, catalogue_tree
from app.vehicle.services.catalogue_browse import (
    CODED_FIELDS,
    DEFAULT_VEHICLE_KIND,
    NUMERIC_FIELDS,
    VariantFilters,
)
from app.vehicle.services.catalogue_grid import catalogue_variant_columns, catalogue_variant_grid_schema
from app.vehicle.services.energy_rating import get_energy_rating_for_year
from app.vehicle.services.plate import swiss_today

router = APIRouter(route_class=IdempotentRoute, tags=["catalogue"])


def _catalogue_filters(
    fuelType: str | None = None,
    bodyStyle: str | None = None,
    drivetrain: str | None = None,
    transmission: str | None = None,
    kwMin: Decimal | None = None,
    kwMax: Decimal | None = None,
    displacementCcmMin: Decimal | None = None,
    displacementCcmMax: Decimal | None = None,
    doorsMin: Decimal | None = None,
    doorsMax: Decimal | None = None,
    seatsMin: Decimal | None = None,
    seatsMax: Decimal | None = None,
    yearMin: int | None = Query(default=None, ge=1, le=9999),
    yearMax: int | None = Query(default=None, ge=1, le=9999),
    q: str | None = None,
) -> VariantFilters:
    """The filters a browse applies to the brand's stored tree (KAN-892): one
    value per coded field, inclusive `…Min`/`…Max` per number, free text over
    the model and the version name. The tree carries no CO₂, size class or
    euro norm, so `co2Gkm`, `vehicleClass` and `emissionStandard` are gone;
    `ps` and the list price were never filters (KAN-548); «ist nicht»
    (KAN-476) went with the mirror. `yearMin`/`yearMax` (KAN-981) keep a
    version produced in some year of the range, over its production range."""

    coded = {
        "fuelType": fuelType,
        "bodyStyle": bodyStyle,
        "drivetrain": drivetrain,
        "transmission": transmission,
    }
    numeric_min = {
        "kw": kwMin,
        "displacementCcm": displacementCcmMin,
        "doors": doorsMin,
        "seats": seatsMin,
    }
    numeric_max = {
        "kw": kwMax,
        "displacementCcm": displacementCcmMax,
        "doors": doorsMax,
        "seats": seatsMax,
    }
    return VariantFilters(
        coded={k: v for k, v in coded.items() if v is not None and k in CODED_FIELDS},
        numeric_min={k: v for k, v in numeric_min.items() if v is not None and k in NUMERIC_FIELDS},
        numeric_max={k: v for k, v in numeric_max.items() if v is not None and k in NUMERIC_FIELDS},
        q=q,
        year_min=yearMin,
        year_max=yearMax,
    )


def _check_grid_query(sort: str | None, filters: list[str] | None) -> None:
    """KAN-461 PR-4d: the grid's sort and column filters over the registry, checked before the
    Betrieb's provider is looked at — a field, condition or value outside it is the user's 422
    whatever the provider's state (a coded value the code map lacks is checked once bound)."""

    registry = catalogue_variant_columns()
    parse_filters(filters, registry)
    parse_list_sort(sort, registry, default=())


# KAN-900: the highest page whose OFFSET `(page - 1) * PAGE_SIZE` still fits
# Postgres' bigint — a larger one would be a 500 from the database.
_MAX_PAGE: Final = (2**63 - 1) // catalogue_tree.PAGE_SIZE
_PAGE_NUMBER: Final = re.compile(r"[0-9]{1,19}")


def _page(cursor: str | None) -> int:
    """`cursor` is the page number (the first page when absent) — the name the
    grid's cursor paging already sends; since KAN-892 a page of the stored tree.

    Only ASCII digits (KAN-900: `str.isdigit()` also accepts `²`, which
    `int()` refuses), at most 19 of them (so `int()` never meets its
    digit limit), from 1 to `_MAX_PAGE`; anything else is the 422
    `cursor_invalid`. A page past the total within that range is an empty
    page, as before."""

    if cursor is None or cursor == "":
        return 1
    if _PAGE_NUMBER.fullmatch(cursor) is None or not 1 <= int(cursor) <= _MAX_PAGE:
        raise UnprocessableEntityError("cursor must be a page number from 1.", details={"reason": "cursor_invalid"})
    return int(cursor)


def _variant_read(variant: ModelVariant, *, tree_price: tuple[Decimal, int] | None = None) -> CatalogueVariantRead:
    """`tree_price` (KAN-892; Anto, 2026-12-01): the brand tree's latest list
    price, shown where the stored variant has none yet — never stored, its
    net/gross flag unknown (`isNet` null) until the car is opened."""

    group = variant.model_group
    price = None
    if variant.base_price is not None:
        price = CatalogueVariantPrice(
            amount=variant.base_price, year=variant.base_price_year, is_net=bool(variant.price_is_net)
        )
    elif tree_price is not None:
        price = CatalogueVariantPrice(amount=tree_price[0], year=tree_price[1], is_net=None)
    return CatalogueVariantRead(
        id=variant.id,
        brand_id=group.brand_id,
        brand_display_name=group.brand.display_name,
        model_group_id=group.id,
        model_group_name=group.name,
        variant_name=variant.name,
        model_year_from=variant.model_year_from,
        model_year_to=variant.model_year_to,
        in_production=variant.model_year_to is None,
        vehicle_kind=variant.vehicle_kind,
        fuel_type=variant.fuel_type,
        body_style=variant.body_style,
        drivetrain=variant.drivetrain,
        transmission=variant.transmission,
        type_approval_numbers=catalogue_browse.type_approval_numbers_for(variant),
        current_price=price,
        spec=VehicleSpecBlockRead.model_validate(variant, from_attributes=True),
        updated_at=variant.updated_at,
    )


@router.get("/catalogue/brands", response_model=CatalogueBrandPage)
def list_brands(
    vehicle_kind: str = Query(default=DEFAULT_VEHICLE_KIND, alias="vehicleKind", max_length=64),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """Every brand the provider lists for a vehicle kind, with its model
    names — live, one request, not stored (ADR-112)."""

    result = catalogue_browse.list_brands(
        db, tenant_id=principal.tenant_id, actor_id=principal.user_id, vehicle_kind=vehicle_kind
    )
    return CatalogueBrandPage(
        items=[CatalogueBrandRead(name=b.name, brand_nr=b.brand_nr, models=list(b.models)) for b in result.items],
        state=result.state,
        refusal=_refusal_read(result.refusal),
    )


def _refusal_read(refusal: catalogue_browse.BrowseRefusal | None) -> CatalogueRefusalRead | None:
    """KAN-767: which query a `notInContract` answer refused, and the licence
    option only when the probe recorded it as not granted."""

    if refusal is None:
        return None
    return CatalogueRefusalRead(operation=refusal.operation, licence_option=refusal.licence_option)


@router.get("/catalogue/model-groups", response_model=CatalogueModelGroupPage)
def list_model_groups(
    brand: str = Query(min_length=1, max_length=120),
    vehicle_kind: str = Query(default=DEFAULT_VEHICLE_KIND, alias="vehicleKind", max_length=64),
    mode: CatalogueBrowseMode = CatalogueBrowseMode.BUILD,
    current_only: bool | None = Query(
        default=None,
        alias="currentOnly",
        description="«Nur aktuelle Modelle» (PRD NurNeue, KAN-932): true keeps what is still produced, false lists "
        "every version; absent, the mode decides (build true, record false).",
    ),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """The provider's model groups of a brand — live, one request. In `build`
    mode only the groups in production (PRD `NurNeue`)."""

    result = catalogue_browse.list_model_groups(
        db, tenant_id=principal.tenant_id, actor_id=principal.user_id, vehicle_kind=vehicle_kind, brand=brand, mode=mode,
        current_only=current_only,
    )
    return CatalogueModelGroupPage(
        items=[
            CatalogueModelGroupRead(
                key=g.model_group_key,
                name=g.description,
                model=g.model,
                model_search=g.model_search,
                production_year_from=g.production_year_from,
                production_year_to=g.production_year_to,
            )
            for g in result.items
        ],
        state=result.state,
        refusal=_refusal_read(result.refusal),
    )


@router.get("/catalogue/variants/grid-schema", response_model=GridSchemaRead)
def catalogue_variant_grid(principal: Principal = Depends(get_current_principal)) -> GridSchemaRead:
    """KAN-461 PR-4d: the catalogue grid's column registry — which columns sort, the filter
    fields and their conditions, the default columns (ADR-179). The same for every Betrieb."""

    return catalogue_variant_grid_schema()


@router.get("/catalogue/variants", response_model=CatalogueVariantPage)
def browse_variants(
    vehicle_kind: str = Query(default=DEFAULT_VEHICLE_KIND, alias="vehicleKind", max_length=64),
    brand: str | None = Query(default=None, max_length=120),
    model_group_key: str | None = Query(default=None, alias="modelGroupKey", max_length=64),
    model: str | None = Query(
        default=None,
        max_length=200,  # the stored tree's `model` column (String(200)): every listed name is accepted
        description="A model's name, every generation of it (KAN-981, the drill-down's «Alle»); needs the brand.",
    ),
    filters: VariantFilters = Depends(_catalogue_filters),
    column_filters: list[str] | None = Query(
        default=None,
        alias="filter",
        description="KAN-461 PR-4d: `field:operator[:value]` over the grid schema (repeatable; ANDed)",
    ),
    sort: str | None = Query(default=None, description="`field:dir[,field:dir]` over the grid schema, e.g. 'kw:desc,doors:asc'"),
    cursor: str | None = Query(default=None, description="the page number; absent = page 1"),
    mode: CatalogueBrowseMode = CatalogueBrowseMode.BUILD,
    current_only: bool | None = Query(
        default=None,
        alias="currentOnly",
        description="«Nur aktuelle Modelle» (PRD NurNeue, KAN-932): true keeps what is still produced, false lists "
        "every version; absent, the mode decides (build true, record false).",
    ),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """One page (25) of the brand's stored tree for the drill-down and the
    filters (KAN-892): zero provider requests while the tree is fresh, one
    when it is absent or stale; every variant on the page stored once. In
    `build` mode only the versions still produced (PRD `NurNeue`; KAN-917),
    as on the model-group list; `record` lists every version."""

    _check_grid_query(sort, column_filters)
    result = catalogue_browse.browse_variants(
        db,
        tenant_id=principal.tenant_id,
        actor_id=principal.user_id,
        vehicle_kind=vehicle_kind,
        brand=brand,
        model_group_key=model_group_key,
        model=model,
        filters=filters,
        sort=sort,
        column_filters=column_filters or (),
        page=_page(cursor),
        mode=mode,
        current_only=current_only,
    )
    return CatalogueVariantPage(
        items=[_variant_read(v, tree_price=result.tree_prices.get(v.id)) for v in result.rows],
        next_cursor=str(result.next_page) if result.next_page is not None else None,
        total=result.total,
        total_is_estimate=False,
        browse_available=result.state is CatalogueBrowseState.OK,
        state=result.state,
        refusal=_refusal_read(result.refusal),
    )


@router.get("/catalogue/facets", response_model=CatalogueFacetsRead)
def catalogue_facets(
    vehicle_kind: str = Query(default=DEFAULT_VEHICLE_KIND, alias="vehicleKind", max_length=64),
    brand: str | None = Query(default=None, max_length=120),
    model_group_key: str | None = Query(default=None, alias="modelGroupKey", max_length=64),
    model: str | None = Query(
        default=None,
        max_length=200,  # the stored tree's `model` column (String(200)): every listed name is accepted
        description="A model's name, every generation of it (KAN-981, the drill-down's «Alle»); needs the brand.",
    ),
    mode: CatalogueBrowseMode = CatalogueBrowseMode.BUILD,
    current_only: bool | None = Query(
        default=None,
        alias="currentOnly",
        description="«Nur aktuelle Modelle» (PRD NurNeue, KAN-932): true keeps what is still produced, false lists "
        "every version; absent, the mode decides (build true, record false).",
    ),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """The values the brand's stored tree holds per facet field in the
    drill-down scope, only once a brand is chosen (before that: nothing
    asked, nothing offered) — no request per field (KAN-892); in `build`
    mode those of the versions still produced, as the page (KAN-917)."""

    facets = catalogue_browse.compute_facets(
        db,
        tenant_id=principal.tenant_id,
        actor_id=principal.user_id,
        vehicle_kind=vehicle_kind,
        brand=brand,
        model_group_key=model_group_key,
        model=model,
        mode=mode,
        current_only=current_only,
    )
    return CatalogueFacetsRead(
        browse_available=facets.state is CatalogueBrowseState.OK,
        state=facets.state,
        refusal=_refusal_read(facets.refusal),
        coded={
            api_field: [CatalogueFacetValue(value_code=code) for code in codes]
            for api_field, codes in facets.coded.items()
        },
        numeric={},
    )


@router.get("/catalogue/variants/{model_variant_id}", response_model=CatalogueVariantRead)
def get_variant(
    model_variant_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """One variant, the same shape a browse row has (KAN-42, C-D): the
    identification picker names variants by id, and the configurator starts
    from the full row exactly as it does from a browse selection. A mirror
    read — no provider call."""

    variant = db.get(ModelVariant, model_variant_id)
    if variant is None:
        raise NotFoundError(f"Catalogue variant {model_variant_id} was not found.")
    return _variant_read(variant)


@router.get("/catalogue/variants/{model_variant_id}/specification", response_model=CatalogueSpecificationRead)
def get_variant_specification(
    model_variant_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """The Configurator's own read of PR-4's tenant-scoped catalogue
    mirror (KAN-43, C-E) — options/colours/tyres/images/relations for a
    variant the advisor is building or has matched a record to.

    Keyed by `model_variant_id` directly, never by a `vehicle_id`: a
    configuration attaches to a catalogue variant (ADR-070 — never
    `vehicle_mdm`), so `/vehicle-mdm/{id}/catalogue-specification`
    (WP-6 PR-5, still used by the vehicle 360 screen) does not apply here.
    Both routes share the same service function and the same
    entitlement-degradation posture.
    """

    if db.get(ModelVariant, model_variant_id) is None:
        raise NotFoundError(f"Catalogue variant {model_variant_id} was not found.")

    # KAN-211 (ADR-123): opening the car loads the details this Betrieb has
    # not stored, once; the signed-in user is who the identAPI enrols.
    result = catalogue_entitlements.get_catalogue_specification(
        db, tenant_id=principal.tenant_id, model_variant_id=model_variant_id, actor_id=principal.user_id
    )
    return specification_read(result)


def specification_read(result: catalogue_entitlements.CatalogueSpecificationResult) -> CatalogueSpecificationRead:
    """The one serialisation of a specification result, shared with the
    vehicle-mdm route (`vehicle_mdm_detail.py`) and the reload below."""

    return CatalogueSpecificationRead(
        has_catalogue_match=result.has_catalogue_match,
        has_provider_connection=result.has_provider_connection,
        packages_available=result.packages_available,
        images_available=result.images_available,
        dealer_can_upload_images=result.dealer_can_upload_images,
        options=[CatalogueOptionRead.model_validate(o, from_attributes=True) for o in result.options],
        colours=[CatalogueColourRead.model_validate(c, from_attributes=True) for c in result.colours],
        tyre_specs=[CatalogueTyreSpecRead.model_validate(t, from_attributes=True) for t in result.tyre_specs],
        images=[CatalogueImageRead.model_validate(i, from_attributes=True) for i in result.images],
        option_relations=[
            CatalogueOptionRelationRead.model_validate(r, from_attributes=True) for r in result.option_relations
        ],
        details=CatalogueDetailStatesRead.model_validate(result.details, from_attributes=True),
    )


@router.post(
    "/catalogue/variants/{model_variant_id}/details/reload",
    response_model=CatalogueSpecificationRead,
    status_code=200,
)
def reload_variant_details(
    model_variant_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """«Neu laden» (KAN-211, ADR-123): one fresh provider request per detail,
    replacing the Betrieb's stored rows — the dealer manager's action on the
    stock car's technical data, nowhere else, and audited. Platform staff may
    run it too (D-A-24's write posture). The variant is global, so a wrong id
    is a 404 for everyone; the details written are the caller's tenant's. No
    `If-Match`: what changes is the tenant's detail rows, which carry no version;
    the shared variant row is only ever filled where it is NULL (KAN-83).
    """

    if not (principal.is_dealer_manager or AccessRole.PLATFORM_ADMIN in principal.roles):
        raise ForbiddenError("Only a dealer manager may reload a car's catalogue details.")
    variant = db.get(ModelVariant, model_variant_id)
    if variant is None:
        raise NotFoundError(f"Catalogue variant {model_variant_id} was not found.")
    catalogue_details.reload_details(db, tenant_id=principal.tenant_id, variant=variant, actor_id=principal.user_id)
    result = catalogue_entitlements.get_catalogue_specification(
        db,
        tenant_id=principal.tenant_id,
        model_variant_id=model_variant_id,
        actor_id=principal.user_id,
        load_on_open=False,
    )
    return specification_read(result)


@router.post(
    "/catalogue/variants/{model_variant_id}/details/energy-label/reload",
    response_model=EnergyLabelFetchRead,
    status_code=200,
)
def reload_variant_energy_label(
    model_variant_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """«Energieetikette abrufen» (KAN-927, FR-I-18; Anto, 2026-12-07, D4 = A: the identAPI's label
    is the Energieetikette): one fresh energy-label request for the car's Typenschein, nothing else
    asked. A year the provider sends that is not held yet is stored for every Betrieb (ADR-042). The
    answer says whether a request was sent (`notAskedReason`: `provider_connection_required`,
    `no_provider_key`, `type_approval_required`), the label's state as the specification read words
    it, and the class held for the current
    Swiss year, or none. The same gate as «Neu laden»: the dealer manager or platform staff, audited.
    No `If-Match`, as there."""

    if not (principal.is_dealer_manager or AccessRole.PLATFORM_ADMIN in principal.roles):
        raise ForbiddenError("Only a dealer manager may fetch a car's Energieetikette again.")
    variant = db.get(ModelVariant, model_variant_id)
    if variant is None:
        raise NotFoundError(f"Catalogue variant {model_variant_id} was not found.")
    fetch = catalogue_details.reload_energy_label(
        db, tenant_id=principal.tenant_id, variant=variant, actor_id=principal.user_id
    )
    # The state as the specification read words it (its notes derived on read, KAN-982, KAN-1030).
    result = catalogue_entitlements.get_catalogue_specification(
        db,
        tenant_id=principal.tenant_id,
        model_variant_id=model_variant_id,
        actor_id=principal.user_id,
        load_on_open=False,
    )
    year = swiss_today().year
    rating = get_energy_rating_for_year(db, model_variant_id=model_variant_id, rating_year=year)
    return EnergyLabelFetchRead(
        asked=fetch.asked,
        not_asked_reason=fetch.not_asked_reason,
        state=CatalogueDetailStateRead.model_validate(result.details.energy_label, from_attributes=True),
        year=year,
        category=rating.energy_efficiency_category if rating is not None else None,
    )
