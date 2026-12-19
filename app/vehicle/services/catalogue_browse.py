"""Catalogue browse and facet search (FR-C-01) — **read from the shared
catalogue tree cache** (KAN-892; ADR-112 and ADR-023 as amended 2026-12-01).

auto-i-dat does not grant external clients the filtered variant list the
browse once asked live (its mail of 2026-12-01: a 403); it lets the
structured, brand-level catalogue data be stored and shared instead. So the
drill-down (vehicle kind → brand → model group → variant), the filters and
the facet values are answered from the brand's stored tree
(`catalogue_tree`): zero provider requests while it is fresh, exactly one
(`GET /vehiclecatalog/brands`, one brand, one vehicle type) when it is absent
or older than 30 days — only because a user opened the browse, never a job.
The page size is ours (`catalogue_tree.PAGE_SIZE`); the REST contract —
routes, cursor paging, states, refusal — is the one KAN-548 shipped.

Every variant a page shows is stored once as master data through the
catalogue's own upsert (`store_seen_variants`, ADR-075, fill-NULL), so a
variant opened from the results (`GET /catalogue/variants/{id}`), the
specification read and the configurator work as before; the licensed
details still load once per Betrieb on open (ADR-123).

**States, never errors** (Anto, 2026-11-07): a Betrieb without a connection
gets `not_configured`; one whose `ident_basis` option is recorded as not
granted gets `not_in_contract` naming the option — **checked first, every
time: the shared cache is no way around the licence**; the provider's 403 on
the tree fetch is `not_in_contract` refusing `catalogueTree`; a failure or
timeout with nothing stored is `unavailable` (with a tree stored, the old
tree serves). Each answer is a 200 with the state on it.

**Provider codes never appear here.** The tree holds the provider's raw
codes; this module translates a canonical value to the provider's codes
through `ProviderCodeMap` (the reverse of what `catalogue_sync` resolves on
the way in) and a facet's raw code back through `resolve_provider_code`,
which files a mapping gap for a code it does not know (FR-C-10).
"""

import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import UnprocessableEntityError
from app.core.list_query import filter_clauses, parse_filters, parse_list_sort
from app.core.text_collation import sort_by_text
from app.integration.public import (
    CatalogueBrandData,
    ConnectionRef,
    get_entitlement,
)
from app.vehicle.models.catalogue import ModelVariant
from app.vehicle.models.provider import ProviderCodeMap
from app.vehicle.schemas.catalogue import CatalogueBrowseMode, CatalogueBrowseOperation, CatalogueBrowseState
from app.vehicle.services import catalogue_tree
from app.vehicle.services.catalogue_grid import CodeBinding, catalogue_variant_columns
from app.vehicle.services.catalogue_sync import find_enabled_vehicle_data_connection, store_seen_variants
from app.vehicle.services.provider import resolve_provider_code

logger = logging.getLogger("app.vehicle.catalogue_browse")

# The identAPI licence option the catalogue sits behind (KAN-488).
_ENTITLEMENT = "ident_basis"

DEFAULT_VEHICLE_KIND = "passenger_car"


# API field (camelCase, as the frontend sends it) → the canonical reference
# list its values come from and the tree column holding the raw code. The tree
# carries no CO₂, size class or euro norm (KAN-892): `co2Gkm`, `vehicleClass`
# and `emissionStandard` went with the live query.
@dataclass(frozen=True)
class CodedField:
    list_code: str
    tree_column: str


CODED_FIELDS: dict[str, CodedField] = {
    "fuelType": CodedField("fuel_type", "fuel_code"),
    "bodyStyle": CodedField("body_style", "body_code"),
    "drivetrain": CodedField("drivetrain", "drive_code"),
    "transmission": CodedField("transmission", "gearbox_code"),
}

# The facet fields the panel shows once a brand is chosen — read from the
# stored tree, no provider request each.
FACET_FIELDS: tuple[str, ...] = ("fuelType", "bodyStyle", "drivetrain", "transmission")

# KAN-899 (R-C-5): a motorcycle's tree `drive` is a stroke count (the seed's
# group 112, `engine_cycle`), never a drive layout, so a motorcycle has no
# `drivetrain` — routed by the canonical kind the user browses, as
# `catalogue_sync` routes it by the resolved kind. The facet is offered empty
# and its codes are never resolved under `drivetrain` (no wrong mapping gap);
# a `drivetrain` filter is the user's 422, like any value the map lacks.
_NOT_FOR_KIND: dict[str, frozenset[str]] = {"motorcycle": frozenset({"drivetrain"})}


def _applies(api_field: str, *, vehicle_kind: str) -> bool:
    return api_field not in _NOT_FOR_KIND.get(vehicle_kind, frozenset())

# API field → tree column, for the numeric filters' `…Min`/`…Max` parameters (KAN-892); the
# grid sends its filters and sort over the registry since KAN-461 PR-4d (`catalogue_grid`).
NUMERIC_FIELDS: dict[str, str] = {
    "kw": "kw",
    "displacementCcm": "displacement_ccm",
    "doors": "doors",
    "seats": "seats",
}


@dataclass(frozen=True)
class VariantFilters:
    coded: dict[str, str] = field(default_factory=dict)  # apiField -> canonical value_code
    numeric_min: dict[str, Decimal] = field(default_factory=dict)  # apiField -> lower bound (inclusive)
    numeric_max: dict[str, Decimal] = field(default_factory=dict)  # apiField -> upper bound (inclusive)
    q: str | None = None  # free text over the model and the version name
    # KAN-981: produced in some year of the range (inclusive), over the
    # version's production range — not a column of the tree, so not numeric_*.
    year_min: int | None = None
    year_max: int | None = None


@dataclass(frozen=True)
class BrowseRefusal:
    """KAN-767: the query a `not_in_contract` answer refused, and the licence
    option behind it only when the probe recorded that option as not granted."""

    operation: CatalogueBrowseOperation
    licence_option: str | None = None


@dataclass(frozen=True)
class BrandsResult:
    state: CatalogueBrowseState
    items: list[CatalogueBrandData]
    refusal: BrowseRefusal | None = None


@dataclass(frozen=True)
class ModelGroupsResult:
    state: CatalogueBrowseState
    items: list[catalogue_tree.TreeModelGroup]
    refusal: BrowseRefusal | None = None


@dataclass(frozen=True)
class VariantsResult:
    state: CatalogueBrowseState
    rows: list[ModelVariant]
    page: int
    next_page: int | None
    total: int | None
    refusal: BrowseRefusal | None = None
    # KAN-892 (Anto, 2026-12-01): the tree's latest list price per row,
    # (amount, year) by variant id — shown where the stored variant has none
    # yet, never stored (the tree has no net/gross flag).
    tree_prices: dict[uuid.UUID, tuple[Decimal, int]] = field(default_factory=dict)


@dataclass(frozen=True)
class VariantFacets:
    state: CatalogueBrowseState
    coded: dict[str, list[str]]  # apiField -> canonical value codes offered
    refusal: BrowseRefusal | None = None


@dataclass(frozen=True)
class _Provider:
    """The Betrieb's connection, or the state that says why there is none to
    ask — with the licence option the probe recorded as not granted, when
    that is the reason."""

    state: CatalogueBrowseState
    connection: ConnectionRef | None
    provider_code: str | None
    licence_option: str | None = None

    def refusal(self, operation: CatalogueBrowseOperation) -> BrowseRefusal | None:
        """The refusal of `operation` this state stands for, if it is one."""

        if self.state is not CatalogueBrowseState.NOT_IN_CONTRACT:
            return None
        return BrowseRefusal(operation, licence_option=self.licence_option)


def _provider(db: Session, *, tenant_id: uuid.UUID) -> _Provider:
    """No connection → `not_configured`; the `ident_basis` option not granted
    → `not_in_contract`, naming the option; otherwise the connection to ask."""

    found = find_enabled_vehicle_data_connection(db, tenant_id=tenant_id)
    if found is None:
        return _Provider(CatalogueBrowseState.NOT_CONFIGURED, None, None)
    connection, provider_code = found
    entitlement = get_entitlement(db, connection=connection, capability_code=_ENTITLEMENT)
    if entitlement is not None and not entitlement.granted:
        return _Provider(CatalogueBrowseState.NOT_IN_CONTRACT, None, provider_code, licence_option=_ENTITLEMENT)
    return _Provider(CatalogueBrowseState.OK, connection, provider_code)


_MODEL_GROUP_KEY = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_MODEL_FORBIDDEN = re.compile(r"[\x00-\x1f]")


def _check_model(*, brand: str | None, model: str | None) -> str | None:
    """KAN-981: a model's name scopes a query to every generation of it
    (the drill-down's «Alle»). It is compared to the stored tree's own
    names, never sent anywhere, so any printable text is a name; it needs
    its brand — a name alone is no scope (ADR-112 (4))."""

    model = model.strip() if model and model.strip() else None
    if model is None:
        return None
    if _MODEL_FORBIDDEN.search(model):
        raise UnprocessableEntityError(
            "Not a model name.", details={"reason": "catalogue_scope_invalid", "invalid": {"model": model}}
        )
    if brand is None:
        raise UnprocessableEntityError(
            "A model is chosen within its brand.", details={"reason": "brand_required"}
        )
    return model


_BRAND_FORBIDDEN = re.compile(r"[/\\?#%\x00-\x1f]")


def _check_scope(*, brand: str | None, model_group_key: str | None) -> tuple[str | None, str | None]:
    """The drill-down's scope as the user sent it, checked before anything
    reaches the provider: a brand is a name (no path or query characters), a
    model-group key is the provider's key shape. Anything else is 422."""

    brand = brand.strip() if brand and brand.strip() else None
    model_group_key = model_group_key.strip() if model_group_key and model_group_key.strip() else None
    if brand is not None and (_BRAND_FORBIDDEN.search(brand) or not brand.strip(".")):
        raise UnprocessableEntityError(
            "Not a brand name.", details={"reason": "catalogue_scope_invalid", "invalid": {"brand": brand}}
        )
    if model_group_key is not None and not _MODEL_GROUP_KEY.fullmatch(model_group_key):
        raise UnprocessableEntityError(
            "Not a model-group key.", details={"reason": "catalogue_scope_invalid", "invalid": {"modelGroupKey": model_group_key}}
        )
    return brand, model_group_key


def _vehicle_kind_code(db: Session, *, provider_code: str, vehicle_kind: str) -> str:
    """The provider's code for a canonical vehicle kind — the reverse of the
    map `catalogue_sync` resolves on the way in. A kind the map does not know
    for this provider is 422 (the drill-down offers every active kind of the
    reference list; the provider answers for the ones its map names)."""

    row = db.scalar(
        select(ProviderCodeMap.provider_code)
        .where(
            ProviderCodeMap.provider == provider_code,
            ProviderCodeMap.code_group == "vehicle_kind",
            ProviderCodeMap.canonical_value_code == vehicle_kind,
        )
        .order_by(ProviderCodeMap.provider_code)
    )
    if row is None:
        raise UnprocessableEntityError(
            f"The provider knows no vehicle kind {vehicle_kind!r}.",
            details={"reason": "vehicle_kind_unknown_to_provider", "vehicleKind": vehicle_kind},
        )
    return row


def _provider_codes_for(
    db: Session, *, provider_code: str, vehicle_kind: str, kind_code: str, api_field: str, value_code: str
) -> list[str]:
    """Every provider code a canonical value maps from (the seed maps diesel
    from two auto-i codes, say): a filter on the value matches each of them."""

    coded = CODED_FIELDS[api_field]
    if not _applies(api_field, vehicle_kind=vehicle_kind):
        rows: Sequence[str] = []
    else:
        rows = db.scalars(
            select(ProviderCodeMap.provider_code)
            .where(
                ProviderCodeMap.provider == provider_code,
                ProviderCodeMap.vehicle_kind == kind_code,
                ProviderCodeMap.code_group == coded.list_code,
                ProviderCodeMap.canonical_value_code == value_code,
            )
            .order_by(ProviderCodeMap.provider_code)
        ).all()
    if not rows:
        raise UnprocessableEntityError(
            f"Not a value the provider filters on: {api_field}={value_code!r}.",
            details={"reason": "catalogue_filter_value_unknown", "invalid": {api_field: value_code}},
        )
    return list(rows)


def _in_production(mode: CatalogueBrowseMode, current_only: bool | None = None) -> bool:
    """PRD `NurNeue`, the «currently in production» toggle: when it is given,
    it decides; absent, the mode's default holds — `build` lists what is still
    produced, `record` everything (KAN-917). It narrows the model groups, a
    variants page and its facets alike. KAN-932 (Anto, 2026-12-03, option A):
    in «Neuwagen» a seller turns it off to find a run-out version and still
    configures it as new."""

    if current_only is not None:
        return current_only
    return mode == CatalogueBrowseMode.BUILD


def list_brands(db: Session, *, tenant_id: uuid.UUID, actor_id: uuid.UUID | None, vehicle_kind: str) -> BrandsResult:
    """`GET /vehiclecatalog/brand/{type}`, every brand of the kind with its
    model names — **from the shared brand-list cache** (KAN-892;
    `catalogue_tree.ensure_brand_list`): zero provider requests while it is
    fresh, one when it is absent or older than 30 days, and a failed
    re-fetch serves the old list. The Betrieb's own connection and licence
    option are checked first, every time: the cache is no way around them."""

    operation = CatalogueBrowseOperation.BRANDS
    provider = _provider(db, tenant_id=tenant_id)
    if provider.state is not CatalogueBrowseState.OK:
        return BrandsResult(state=provider.state, items=[], refusal=provider.refusal(operation))
    assert provider.provider_code is not None and provider.connection is not None
    kind_code = _vehicle_kind_code(db, provider_code=provider.provider_code, vehicle_kind=vehicle_kind)
    outcome = catalogue_tree.ensure_brand_list(
        db, connection=provider.connection, provider_code=provider.provider_code, actor_id=actor_id,
        vehicle_kind_code=kind_code,
    )
    refusal = BrowseRefusal(operation) if outcome.refused else None
    return BrandsResult(
        state=outcome.state, items=sort_by_text(db, outcome.items, key=lambda b: b.name), refusal=refusal
    )


def list_model_groups(
    db: Session, *, tenant_id: uuid.UUID, actor_id: uuid.UUID | None, vehicle_kind: str, brand: str, mode: CatalogueBrowseMode,
    current_only: bool | None = None,
) -> ModelGroupsResult:
    """A brand's model groups — **from the brand's stored tree** (KAN-892;
    `catalogue_tree.ensure_tree`): zero provider requests while it is fresh,
    one (`GET /vehiclecatalog/brands`) when it is absent or older than 30
    days; a failed re-fetch serves the old tree, a refused one is
    `not_in_contract` naming the tree's request. The connection and the
    licence option are checked first, every time."""

    checked_brand, _ = _check_scope(brand=brand, model_group_key=None)
    if checked_brand is None:
        raise UnprocessableEntityError("A brand is needed to list model groups.", details={"reason": "brand_required"})
    operation = CatalogueBrowseOperation.MODEL_GROUPS
    provider = _provider(db, tenant_id=tenant_id)
    if provider.state is not CatalogueBrowseState.OK:
        return ModelGroupsResult(state=provider.state, items=[], refusal=provider.refusal(operation))
    assert provider.provider_code is not None and provider.connection is not None
    kind_code = _vehicle_kind_code(db, provider_code=provider.provider_code, vehicle_kind=vehicle_kind)
    outcome = catalogue_tree.ensure_tree(
        db, connection=provider.connection, provider_code=provider.provider_code, actor_id=actor_id,
        vehicle_kind_code=kind_code, brand=checked_brand,
    )
    if outcome.snapshot_id is None:
        return ModelGroupsResult(state=outcome.state, items=[], refusal=_tree_refusal(outcome))
    groups = catalogue_tree.model_groups(db, snapshot_id=outcome.snapshot_id, in_production=_in_production(mode, current_only))
    db.commit()
    return ModelGroupsResult(state=outcome.state, items=sort_by_text(db, groups, key=lambda g: g.description))


def browse_variants(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    vehicle_kind: str,
    brand: str | None,
    model_group_key: str | None,
    filters: VariantFilters,
    model: str | None = None,
    sort: str | None = None,
    column_filters: Sequence[str] = (),
    page: int,
    mode: CatalogueBrowseMode = CatalogueBrowseMode.BUILD,
    current_only: bool | None = None,
) -> VariantsResult:
    """One page (`catalogue_tree.PAGE_SIZE`) of the brand's stored tree,
    filtered and sorted, `total` its count; every variant on it stored once.
    `build` keeps the versions still produced (`_in_production`). A query needs a brand or a model group — refused here, before anything is
    sent (ADR-112 (4)); a model group alone finds its brand's stored tree.
    `sort` and `column_filters` are the grid's, over the column registry (KAN-461 PR-4d,
    `catalogue_grid`; `field:dir[,…]` and `field:op[:value]`): a field, condition or value
    outside it is the user's 422, before the tree is asked for."""

    brand, model_group_key = _check_scope(brand=brand, model_group_key=model_group_key)
    model = _check_model(brand=brand, model=model)
    if brand is None and model_group_key is None:
        raise UnprocessableEntityError(
            "Choose a brand or a model group first: the catalogue is never browsed whole (ADR-112).",
            details={"reason": "catalogue_scope_required"},
        )
    if page < 1:
        raise UnprocessableEntityError("The page number starts at 1.", details={"reason": "page_invalid"})

    provider = _provider(db, tenant_id=tenant_id)
    if provider.state is not CatalogueBrowseState.OK:
        return VariantsResult(
            state=provider.state, rows=[], page=page, next_page=None, total=None,
            refusal=provider.refusal(CatalogueBrowseOperation.VARIANTS),
        )
    assert provider.provider_code is not None and provider.connection is not None
    # The user's input is translated before any provider request: a kind or a
    # value the map does not know is the user's 422, never a provider failure.
    kind_code = _vehicle_kind_code(db, provider_code=provider.provider_code, vehicle_kind=vehicle_kind)
    registry = catalogue_variant_columns(
        _code_binding(db, provider_code=provider.provider_code, vehicle_kind=vehicle_kind, kind_code=kind_code)
    )
    grid_filters = parse_filters(column_filters, registry)
    order = parse_list_sort(sort, registry, default=())
    query = catalogue_tree.TreeQuery(
        model_group_key=model_group_key,
        model=model,
        year_min=filters.year_min,
        year_max=filters.year_max,
        in_production=_in_production(mode, current_only),
        coded={
            CODED_FIELDS[api_field].tree_column: _provider_codes_for(
                db,
                provider_code=provider.provider_code,
                vehicle_kind=vehicle_kind,
                kind_code=kind_code,
                api_field=api_field,
                value_code=value_code,
            )
            for api_field, value_code in filters.coded.items()
            if api_field in CODED_FIELDS
        },
        numeric_min={NUMERIC_FIELDS[f]: v for f, v in filters.numeric_min.items() if f in NUMERIC_FIELDS},
        numeric_max={NUMERIC_FIELDS[f]: v for f, v in filters.numeric_max.items() if f in NUMERIC_FIELDS},
        text=filters.q,
        clauses=filter_clauses(grid_filters),
        order=order,
    )
    tree_brand = brand or catalogue_tree.brand_for_model_group(
        db, provider_code=provider.provider_code, vehicle_kind_code=kind_code, model_group_key=model_group_key or ""
    )
    if tree_brand is None:
        # A model-group key no stored tree holds: there is no brand to fetch for.
        db.commit()
        return VariantsResult(state=CatalogueBrowseState.OK, rows=[], page=page, next_page=None, total=0)
    outcome = _tree(db, provider, actor_id=actor_id, kind_code=kind_code, brand=tree_brand)
    if outcome.snapshot_id is None:
        return VariantsResult(
            state=outcome.state, rows=[], page=page, next_page=None,
            total=0 if outcome.state is CatalogueBrowseState.OK else None, refusal=_tree_refusal(outcome),
        )
    rows, total = catalogue_tree.variant_page(db, snapshot_id=outcome.snapshot_id, query=query, page=page)
    stored_brand = catalogue_tree.snapshot_brand(db, snapshot_id=outcome.snapshot_id)
    masters = [catalogue_tree.to_master(row, brand=stored_brand, vehicle_kind_code=kind_code) for row in rows]
    variants = store_seen_variants(db, provider_code=provider.provider_code, masters=masters)
    prices = {variant.id: price for variant, row in zip(variants, rows, strict=True) if (price := catalogue_tree.latest_price(row))}
    db.commit()
    return VariantsResult(
        state=outcome.state, rows=variants, page=page,
        next_page=page + 1 if page * catalogue_tree.PAGE_SIZE < total else None, total=total, tree_prices=prices,
    )


def _code_binding(db: Session, *, provider_code: str, vehicle_kind: str, kind_code: str) -> CodeBinding:
    """The coded columns' code map for this request (KAN-461 PR-4d): a canonical value's raw
    codes for a filter (`_provider_codes_for`: an unmapped value is the user's 422), and each
    raw code's canonical one for the sort — none for a field the kind does not have (KAN-899)."""

    def raw_codes_for(api_field: str, value_code: str) -> list[str]:
        return _provider_codes_for(
            db, provider_code=provider_code, vehicle_kind=vehicle_kind, kind_code=kind_code,
            api_field=api_field, value_code=value_code,
        )

    # The four coded columns' maps in one query, read once per request.
    maps: dict[str, dict[str, str]] = {}

    def canonical_by_raw(api_field: str) -> dict[str, str]:
        if not _applies(api_field, vehicle_kind=vehicle_kind):
            return {}
        if not maps:
            groups = {coded.list_code: field for field, coded in CODED_FIELDS.items()}
            maps.update({field: {} for field in CODED_FIELDS})
            rows = db.execute(
                select(ProviderCodeMap.code_group, ProviderCodeMap.provider_code, ProviderCodeMap.canonical_value_code)
                .where(
                    ProviderCodeMap.provider == provider_code,
                    ProviderCodeMap.vehicle_kind == kind_code,
                    ProviderCodeMap.code_group.in_(groups),
                )
            ).all()
            for group, raw, canonical in rows:
                maps[groups[group]][raw] = canonical
        return maps[api_field]

    return CodeBinding(raw_codes_for=raw_codes_for, canonical_by_raw=canonical_by_raw)


def compute_facets(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    vehicle_kind: str,
    brand: str | None,
    model_group_key: str | None,
    mode: CatalogueBrowseMode = CatalogueBrowseMode.BUILD,
    current_only: bool | None = None,
    model: str | None = None,
) -> VariantFacets:
    """The values the brand's stored tree holds for each facet field in the
    drill-down scope — read from our tables, at most one provider request
    (the tree, when absent or stale), only once a brand is chosen: before
    that the panel shows the kind and the brand, and nothing is asked
    (ADR-112 (4)). A raw code the map does not know is a mapping gap and is
    not offered."""

    brand, model_group_key = _check_scope(brand=brand, model_group_key=model_group_key)
    model = _check_model(brand=brand, model=model)
    if brand is None:
        return VariantFacets(state=CatalogueBrowseState.OK, coded={})
    provider = _provider(db, tenant_id=tenant_id)
    if provider.state is not CatalogueBrowseState.OK:
        return VariantFacets(
            state=provider.state, coded={}, refusal=provider.refusal(CatalogueBrowseOperation.FACET_VALUES)
        )
    assert provider.provider_code is not None
    kind_code = _vehicle_kind_code(db, provider_code=provider.provider_code, vehicle_kind=vehicle_kind)
    outcome = _tree(db, provider, actor_id=actor_id, kind_code=kind_code, brand=brand)
    if outcome.snapshot_id is None:
        return VariantFacets(state=outcome.state, coded={}, refusal=_tree_refusal(outcome))

    coded: dict[str, list[str]] = {}
    for api_field in FACET_FIELDS:
        coded_field = CODED_FIELDS[api_field]
        values: list[str] = []
        if not _applies(api_field, vehicle_kind=vehicle_kind):
            coded[api_field] = values
            continue
        raws = catalogue_tree.facet_codes(
            db, snapshot_id=outcome.snapshot_id, model_group_key=model_group_key, column=coded_field.tree_column,
            in_production=_in_production(mode, current_only), model=model,
        )
        for raw in raws:
            canonical = resolve_provider_code(
                db, provider=provider.provider_code, vehicle_kind=kind_code, code_group=coded_field.list_code,
                provider_code=raw,
            )
            if canonical is not None and canonical.value_code not in values:
                values.append(canonical.value_code)
        coded[api_field] = values
    db.commit()  # the gaps a facet value filed
    return VariantFacets(state=CatalogueBrowseState.OK, coded=coded)


def _tree(
    db: Session, provider: _Provider, *, actor_id: uuid.UUID | None, kind_code: str, brand: str
) -> catalogue_tree.TreeOutcome:
    assert provider.provider_code is not None and provider.connection is not None
    return catalogue_tree.ensure_tree(
        db, connection=provider.connection, provider_code=provider.provider_code, actor_id=actor_id,
        vehicle_kind_code=kind_code, brand=brand,
    )


def _tree_refusal(outcome: catalogue_tree.TreeOutcome) -> BrowseRefusal | None:
    """KAN-892: a refused tree fetch names the request that was refused —
    the tree's, whatever the screen was reading from it."""

    return BrowseRefusal(CatalogueBrowseOperation.CATALOGUE_TREE) if outcome.refused else None


def type_approval_numbers_for(variant: ModelVariant) -> list[str]:
    """De-duplicated, sorted Typenschein numbers off the variant's links."""

    numbers = {
        link.type_approval.type_approval_number
        for link in variant.type_approval_links
        if link.type_approval is not None
    }
    return sorted(numbers)
