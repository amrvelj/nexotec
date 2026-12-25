"""Wire shapes of the FR-C-02 identification waterfall (C-D / KAN-42)."""

import datetime as dt
import uuid
from decimal import Decimal

from app.core.schemas import CamelModel
from app.vehicle.models.configuration import ConfigurationMatchMethod
from app.vehicle.services.identification_types import (
    IdentificationNote,
    IdentificationOutcome,
    IdentifierKind,
    NewPriceSource,
)


class VariantCandidateRead(CamelModel):
    catalogue_variant_id: uuid.UUID
    brand_display_name: str | None
    model_group_name: str | None
    variant_name: str
    trim_name: str | None
    model_year_from: int | None
    model_year_to: int | None
    ps: int | None
    kw: int | None
    base_price: Decimal | None
    base_price_year: int | None
    new_price_for_year: Decimal | None


class PlateRecordRead(CamelModel):
    vehicle_kind_code: str
    brand_name: str
    model_description: str
    production_from: int | None
    production_to: int | None
    type_approval_number: str
    first_registration_date: dt.date | None
    # None when the provider withholds it from this account (KAN-547); the
    # record is picked by its Typenschein either way.
    stammnummer: str | None
    # KAN-592: the catalogue variant the provider named for this car, as the
    # one candidate picking the record offers (no lookup at its Typenschein);
    # None means the pick continues at the Typenschein. KAN-919: set only when
    # `variants` holds exactly one.
    variant: VariantCandidateRead | None
    # KAN-919: every variant the provider named for this car, in its order —
    # several are the car's trims, offered once it is picked.
    variants: list[VariantCandidateRead]
    # KAN-919: the car's VIN when the answer carried one.
    vin: str | None


class PlateLookupRead(CamelModel):
    """A line of the Betrieb's own plate lookups (KAN-1169): the plate, the
    car it answered and when the provider answered."""

    plate: str
    brand_name: str
    model_description: str
    looked_up_at: dt.datetime


class PlateLookupPage(CamelModel):
    items: list[PlateLookupRead]
    next_cursor: str | None


class ExistingVehicleRead(CamelModel):
    vehicle_id: uuid.UUID
    vehicle_number: str
    vin: str
    catalogue_variant_id: uuid.UUID | None
    reusable_configuration_id: uuid.UUID | None


class ObservedIdentityRead(CamelModel):
    vin: str | None
    licence_plate: str | None
    stammnummer: str | None
    type_approval_number: str | None
    first_registration_date: dt.date | None
    werkscode: str | None


class IdentificationRead(CamelModel):
    kind: IdentifierKind
    match_method: ConfigurationMatchMethod
    outcome: IdentificationOutcome
    observed: ObservedIdentityRead
    existing_vehicle: ExistingVehicleRead | None
    variants: list[VariantCandidateRead]
    plate_records: list[PlateRecordRead]
    plate_records_interchangeable: bool
    plate_records_conflict: bool
    best_match_available: bool
    notes: list[IdentificationNote]


class BestMatchFieldRead(CamelModel):
    field: str
    entered: str | None
    matched: str | None
    agrees: bool


class BestMatchProposalRead(CamelModel):
    candidate: VariantCandidateRead
    match_code: int
    new_price: Decimal
    new_price_source: NewPriceSource
    fields: list[BestMatchFieldRead]
    requires_confirmation: bool
