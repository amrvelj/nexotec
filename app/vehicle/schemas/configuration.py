import datetime as dt
import uuid
from decimal import Decimal

from pydantic import Field

from app.core.schemas import CamelModel
from app.core.validators import DecimalStr, NormalisedStammnummer, NormalisedVinOrChassisNumber
from app.vehicle.models.configuration import (
    ConfigurationMatchMethod,
    ConfigurationMatchStatus,
    ConfigurationMode,
    ConfigurationSource,
)
from app.vehicle.schemas.localised import ProviderTextsRead
from app.vehicle.schemas.spec_block import VehicleSpecBlockInput, VehicleSpecBlockRead
from app.vehicle.schemas.unmapped_code import UnmappedCodeRead
from app.vehicle.services.host_configuration import PriceLineKind


class ConfigurationOptionInput(CamelModel):
    description: str = Field(min_length=1, max_length=2000)
    variant_option_id: uuid.UUID | None = None
    option_code: str | None = Field(default=None, max_length=64)
    option_group: str | None = Field(default=None, max_length=64)
    price: DecimalStr | None = None
    is_included: bool = False
    is_package: bool = False
    selected: bool = True
    equipment_features: list[str] = Field(default_factory=list)


class ConfigurationOptionRead(CamelModel):
    id: uuid.UUID
    sequence: int
    variant_option_id: uuid.UUID | None
    option_code: str | None
    description: str
    option_group: str | None
    price: Decimal | None
    is_included: bool
    is_package: bool
    selected: bool
    equipment_features: list[str]
    # KAN-595 — additive: the catalogue option's own four language texts
    # (null each on a hand-typed option); `description` is the fallback.
    descriptions: ProviderTextsRead = Field(default_factory=ProviderTextsRead)


_CODED_FIELD_RULE = (
    "An active value of the reference list of the same name. Required when `source` is `manual` "
    "(422 `coded_fields_required`), and never cleared on such a configuration (422 `coded_field_required`); "
    "on a `provider` configuration it comes from the catalogue and a change is refused (422 `coded_field_locked`)."
)


# The observed-at-capture fields and colours a host may set on create/update.
class _ConfigurationObserved(CamelModel):
    # KAN-338: normalised and validated as Stock's VIN is (FR-V-15) — the
    # vehicle link follows the VIN (KAN-326), so a lower-cased spelling of a
    # known car's VIN must find that car, never unlink it.
    # KAN-353: for a car first registered before 1981, a chassis number
    # (1-17 letters and digits) instead, which never links a car (the
    # service decides).
    vin: NormalisedVinOrChassisNumber | None = None
    # KAN-1313: typed with or without the dots of the Fahrzeugausweis.
    stammnummer: NormalisedStammnummer | None = None
    type_approval_number: str | None = Field(default=None, max_length=6)
    first_registration_date: dt.date | None = None
    licence_plate: str | None = Field(default=None, max_length=16)
    mileage_km: int | None = Field(default=None, ge=0)
    exterior_colour: str | None = Field(default=None, max_length=120)
    interior_colour: str | None = Field(default=None, max_length=120)
    exterior_colour_surcharge: DecimalStr | None = None
    interior_colour_surcharge: DecimalStr | None = None
    # KAN-211: the colour's type, chosen by the advisor — an active value of the
    # `colour_type` list for the paint finish, of `interior_colour_type` for the
    # upholstery (the identAPI delivers neither).
    exterior_colour_type: str | None = Field(default=None, max_length=64)
    interior_colour_type: str | None = Field(default=None, max_length=64)
    wheels: str | None = Field(default=None, max_length=120)
    wheels_surcharge: DecimalStr | None = None
    notes: str | None = None
    # The five coded spec fields (canonical value_code strings) — declared
    # directly on the carrier, not inside the `spec` block payload, exactly
    # like `CatalogueVariantRead`.
    # KAN-247 (Anto, 2026-10-12): required on a manual configuration's create,
    # never clearable there; locked on a provider configuration. Enforced in
    # the service (the rule depends on `source`), stated here for the contract.
    vehicle_kind: str | None = Field(default=None, max_length=64, description=_CODED_FIELD_RULE)
    fuel_type: str | None = Field(default=None, max_length=64, description=_CODED_FIELD_RULE)
    body_style: str | None = Field(default=None, max_length=64, description=_CODED_FIELD_RULE)
    drivetrain: str | None = Field(default=None, max_length=64, description=_CODED_FIELD_RULE)
    transmission: str | None = Field(default=None, max_length=64, description=_CODED_FIELD_RULE)


class ConfigurationCreate(_ConfigurationObserved):
    source: ConfigurationSource
    mode: ConfigurationMode
    match_method: ConfigurationMatchMethod
    # provider path: the variant whose spec block is copied at capture
    catalogue_variant_id: uuid.UUID | None = None
    # KAN-42 (C-D): set only when the advisor confirmed a FahrzeugeMatch
    # proposal for `catalogue_variant_id` — the MatchCode it carried. 2
    # records `best_match_confirmed`; 1 records `matched`.
    confirmed_best_match_code: int | None = Field(default=None, ge=1, le=2)
    # manual path: the spec block, field by field
    spec: VehicleSpecBlockInput | None = None
    brand_display_name: str | None = Field(default=None, max_length=120)
    model_group_name: str | None = Field(default=None, max_length=120)
    variant_name: str | None = Field(default=None, max_length=160)


class ConfigurationUpdate(_ConfigurationObserved):
    mode: ConfigurationMode | None = None
    catalogue_match_status: ConfigurationMatchStatus | None = None
    match_method: ConfigurationMatchMethod | None = None
    catalogue_variant_id: uuid.UUID | None = None
    spec: VehicleSpecBlockInput | None = None
    brand_display_name: str | None = Field(default=None, max_length=120)
    model_group_name: str | None = Field(default=None, max_length=160)
    variant_name: str | None = Field(default=None, max_length=160)


class ConfigurationOptionsReplace(CamelModel):
    options: list[ConfigurationOptionInput]


class ConfigurationEnergyRatingRead(CamelModel):
    """The Energieetikette with the year it applied to (ADR-042) — the
    catalogue variant's rating for the car's year (KAN-479 option A)."""

    category: str
    year: int
    source: str


class ConfigurationEnergyLabelRead(CamelModel):
    """KAN-597 (ADR-142) — one gearbox's Energieetikette as the identAPI
    delivers it: the class, the gearbox as delivered (null when the provider
    named none) and the link to the label as PDF. Shown to the seller beside
    the class; printed on no contact document."""

    year: int
    gearbox: str | None
    category: str
    label_url: str | None


class ConfigurationTyreSpecRead(CamelModel):
    """KAN-596 (FR-C-08) — one approved wheel of the catalogue variant as the
    Betrieb stored it: dimension, axle and season (canonical codes, null
    while a mapping gap), the provider's remark, and the rim it is approved
    with. Read from the Betrieb's own tyre rows; null fields where the
    provider sends none. Shown on the stock car's technical data."""

    axle: str | None
    size: str
    load_index: str | None
    speed_rating: str | None
    season: str | None
    remark: str | None
    rims: str | None
    rim_width: Decimal | None
    rim_size: int | None
    rim_offset: int | None
    is_standard: bool | None


class ConfigurationVehicleLinkRead(CamelModel):
    """KAN-1090 — the vehicle-mdm record a configuration carrying this VIN is linked to on its
    save: its id (for the record's readings) and its vehicle number. Never a plate."""

    vehicle_id: uuid.UUID
    vehicle_number: str


class ConfigurationPriceLineRead(CamelModel):
    """KAN-1265 PR 9b (ADR-417): one line of what a `build` configuration costs on top of its
    variant, as `configuration_host.price_lines` reads it — the same lines a host's snapshot
    itemises. `labels` is an option line's provider text by language; the colour and wheels
    lines carry `label` alone."""

    kind: PriceLineKind
    code: str | None
    label: str
    price: Decimal
    labels: ProviderTextsRead = Field(default_factory=ProviderTextsRead)


class ConfigurationRead(CamelModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    source: ConfigurationSource
    mode: ConfigurationMode
    catalogue_match_status: ConfigurationMatchStatus
    match_method: ConfigurationMatchMethod
    catalogue_variant_id: uuid.UUID | None
    catalogue_variant_label: str | None
    vehicle_id: uuid.UUID | None
    vehicle_label: str | None
    vin: str | None
    stammnummer: str | None
    type_approval_number: str | None
    first_registration_date: dt.date | None
    licence_plate: str | None
    mileage_km: int | None
    brand_display_name: str | None
    model_group_name: str | None
    variant_name: str | None
    vehicle_kind: str | None
    fuel_type: str | None
    body_style: str | None
    drivetrain: str | None
    transmission: str | None
    exterior_colour: str | None
    interior_colour: str | None
    exterior_colour_surcharge: Decimal | None
    interior_colour_surcharge: Decimal | None
    exterior_colour_type: str | None
    interior_colour_type: str | None
    wheels: str | None
    wheels_surcharge: Decimal | None
    # Populated by the API layer from the configuration's own flat spec-block
    # columns — see `configuration.py::_read`.
    spec: VehicleSpecBlockRead
    # KAN-547 / KAN-479: read from the variant's per-year ratings, never a block field.
    energy_rating: ConfigurationEnergyRatingRead | None = None
    # KAN-597 — additive: the variant's per-gearbox labels for the same year.
    energy_labels: list[ConfigurationEnergyLabelRead] = Field(default_factory=list)
    # KAN-596 — additive: the catalogue variant's approved wheels, this Betrieb's rows.
    catalogue_tyre_specs: list[ConfigurationTyreSpecRead] = Field(default_factory=list)
    overridden_fields: list[str]
    # KAN-1604 — additive: the coded fields (the five and the spec block's) that
    # are null because the variant's code is not mapped yet; none on a manual one.
    unmapped_codes: list[UnmappedCodeRead] = Field(default_factory=list)
    options: list[ConfigurationOptionRead]
    # KAN-1265 PR 9b (ADR-417) — additive: what a `build` configuration costs on top of its
    # variant, by the rule a host's snapshot itemises (`configuration_host.price_lines`).
    price_lines: list[ConfigurationPriceLineRead] = Field(default_factory=list)
    notes: str | None
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime


class ResyncFieldRead(CamelModel):
    """FR-C-16 — one field on which the catalogue now disagrees. Values are
    rendered as strings or numbers exactly as stored."""

    field: str
    current: str | int | float | bool | None
    catalogue: str | int | float | bool | None
    overridden: bool


class ResyncRequest(CamelModel):
    fields: list[str] = Field(min_length=1)
