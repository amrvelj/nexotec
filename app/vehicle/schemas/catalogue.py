import datetime as dt
import enum
import uuid
from decimal import Decimal

from pydantic import Field

from app.core.schemas import CamelModel
from app.vehicle.schemas.spec_block import VehicleSpecBlockRead
from app.vehicle.schemas.unmapped_code import UnmappedCodeRead


class BrandCreate(CamelModel):
    code: str = Field(max_length=64, min_length=1)
    display_name: str = Field(max_length=120, min_length=1)


class BrandUpdate(CamelModel):
    display_name: str | None = Field(default=None, max_length=120, min_length=1)


class BrandRead(CamelModel):
    id: uuid.UUID
    code: str
    display_name: str
    version: int = 1
    created_at: dt.datetime
    updated_at: dt.datetime


class BrandPage(CamelModel):
    items: list[BrandRead]
    next_cursor: str | None


class MappingGapRead(CamelModel):
    id: uuid.UUID
    provider: str
    vehicle_kind: str
    code_group: str
    provider_code: str
    first_seen_at: dt.datetime
    last_seen_at: dt.datetime
    occurrences: int
    resolved: bool
    resolved_at: dt.datetime | None
    resolved_value_code: str | None


class MappingGapPage(CamelModel):
    items: list[MappingGapRead]
    next_cursor: str | None


class MappingGapResolve(CamelModel):
    canonical_list_code: str = Field(max_length=64, min_length=1)
    canonical_value_code: str = Field(max_length=64, min_length=1)


# --- Catalogue browse & facet search (C-B / KAN-40, FR-C-01) ----------------


class CatalogueBrowseMode(str, enum.Enum):
    """`build` — configuring a new car / factory order: the production-year
    default is *currently in production* (PRD `NurNeue` on). `record` —
    identifying a used car: everything, in production or not (`NurNeue` off)."""

    BUILD = "build"
    RECORD = "record"


class CatalogueBrowseState(str, enum.Enum):
    """What a catalogue browse answer is (ADR-112 as amended, KAN-892; Anto,
    2026-11-07: a normal answer, never a 503). `ok` — the stored tree or
    brand list answered (fresh, or old data serving); `not_configured` —
    this Betrieb has no vehicle-data connection, the manual configuration is
    the path; `not_in_contract` — the provider refused the query (its 403),
    or the probe recorded the licence option behind it as not granted; the
    answer's `refusal` says which query and, only in the second case, which
    option (KAN-767); `unavailable` — the provider could not be reached or
    failed (or was not to be asked, `storedOnly`) and nothing is stored."""

    OK = "ok"
    NOT_CONFIGURED = "notConfigured"
    NOT_IN_CONTRACT = "notInContract"
    UNAVAILABLE = "unavailable"


class CatalogueBrowseOperation(str, enum.Enum):
    """KAN-767: the catalogue query a `not_in_contract` answer refused."""

    BRANDS = "brands"
    MODEL_GROUPS = "modelGroups"
    VARIANTS = "variants"
    FACET_VALUES = "facetValues"
    # KAN-892: the brand's catalogue tree (`/vehiclecatalog/brands`), the one
    # request the browse sends since it reads the shared cache.
    CATALOGUE_TREE = "catalogueTree"


class CatalogueRefusalRead(CamelModel):
    """KAN-767: which query was refused. `licenceOption` is set only when the
    refusal is tied to a licence option — the probe recorded it as not
    granted, so nothing was sent; a provider's 403 on a query whose option is
    granted names no option (the cause is not known)."""

    operation: CatalogueBrowseOperation
    licence_option: str | None = None


class CatalogueBrandRead(CamelModel):
    """One brand the provider lists for a vehicle kind (from the shared
    brand-list cache since KAN-892)."""

    name: str
    brand_nr: str | None
    models: list[str]


class CatalogueBrandPage(CamelModel):
    items: list[CatalogueBrandRead]
    state: CatalogueBrowseState
    refusal: CatalogueRefusalRead | None = None


class CatalogueModelGroupRead(CamelModel):
    """One model group of the brand's stored tree (KAN-892): `key` is
    the provider's model-group key, what `GET /catalogue/variants` takes as
    `modelGroupKey`; `productionYearTo` is null while in production. A group
    is one model in one generation: `name` carries the years («RS3
    Limousine (2020-)»), `model` is the model's name without them, shared
    by its generations — what the drill-down lists once and
    `GET /catalogue/variants` takes as `model` (KAN-981)."""

    key: str
    name: str
    model: str
    model_search: str | None
    production_year_from: int | None
    production_year_to: int | None


class CatalogueModelGroupPage(CamelModel):
    items: list[CatalogueModelGroupRead]
    state: CatalogueBrowseState
    refusal: CatalogueRefusalRead | None = None


class CatalogueVariantPrice(CamelModel):
    amount: Decimal
    year: int | None
    # Null (KAN-892): the brand tree's list price, shown on a browse row before
    # the car is opened, carries no net/gross flag; opening it stores the flag.
    is_net: bool | None


class CatalogueVariantRead(CamelModel):
    id: uuid.UUID
    brand_id: uuid.UUID
    brand_display_name: str
    model_group_id: uuid.UUID
    model_group_name: str
    variant_name: str
    model_year_from: int | None
    model_year_to: int | None
    in_production: bool
    # The five coded fields that predate the ADR-071 spec block and stay
    # declared on `ModelVariant` itself — canonical value_code strings.
    vehicle_kind: str | None
    fuel_type: str | None
    body_style: str | None
    drivetrain: str | None
    transmission: str | None
    type_approval_numbers: list[str]
    current_price: CatalogueVariantPrice | None
    spec: VehicleSpecBlockRead
    # KAN-1604 — additive: the coded fields above and in `spec` that are null
    # because the provider's code is not mapped yet, never those it did not send.
    unmapped_codes: list[UnmappedCodeRead] = Field(default_factory=list)
    updated_at: dt.datetime


class CatalogueVariantPage(CamelModel):
    """One page (25) of the brand's stored tree (KAN-892): `nextCursor` is the
    next page number, `total` the count of every match (null when no tree
    could be read). `state` says why a page is empty; `browseAvailable` is
    `state == ok`, kept for the screens that read it before KAN-548."""

    items: list[CatalogueVariantRead]
    next_cursor: str | None
    total: int | None
    total_is_estimate: bool
    browse_available: bool
    state: CatalogueBrowseState
    refusal: CatalogueRefusalRead | None = None


class CatalogueFacetValue(CamelModel):
    """A canonical value the brand's stored tree holds in the drill-down
    scope. `count` is null (since KAN-548; the stored tree keeps it so)."""

    value_code: str
    count: int | None = None


class CatalogueNumericFacet(CamelModel):
    min: Decimal | None
    max: Decimal | None


class CatalogueFacetsRead(CamelModel):
    """Every value the brand's stored tree holds in the current drill-down
    scope, a brand chosen first (KAN-892: read from the shared cache, no
    request per field). `numeric` is empty since KAN-548 and a number filter
    is typed freely."""

    browse_available: bool
    state: CatalogueBrowseState
    refusal: CatalogueRefusalRead | None = None
    coded: dict[str, list[CatalogueFacetValue]]
    numeric: dict[str, CatalogueNumericFacet]
