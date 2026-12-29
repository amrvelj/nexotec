"""The only surface other contexts may import from vehicle. Import-linter's
contract allows `app.<other-context>` to import `app.vehicle.public`, never
`app.vehicle.models` / `app.vehicle.services` / `app.vehicle.api` directly.

`STOCK_HOLDING_CONSUMERS` (KAN-667) is the worker's list of Vehicle's
consumers of Stock's facts of which records a Betrieb holds in stock;
`apply_backfilled_holding` is that projection's backfill write
(scripts/backfill_vehicle_stock_holding.py), commit-free.
`backfill_from_stock_purchase` (KAN-1089) is the write of Vehicle's consumer of
Stock's purchase fact (KAN-949) for a car bought before that fact carried its
configuration and mileage (scripts/backfill_vehicle_record_from_stock_purchase.py),
commit-free; it answers `StockPurchaseLearned`, plain data.
The `note_vehicles_*` writes and the `group_vehicle_fill` pair (KAN-1339) are the fill of the cars a
dealer group knows (app/group_vehicle_fill.py, its only caller), commit-free.
"""

import dataclasses
import datetime as dt
import logging
import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy.orm import Session

from app.vehicle.models.spec_block import (
    SPEC_BLOCK_ALL_FIELDS,
    spec_block_as_dict,
    spec_block_field_names,
)
from app.vehicle.services.catalogue import CatalogueVariantPick
from app.vehicle.services.catalogue import variants_across_brands as _catalogue_variants_across_brands
from app.vehicle.services.catalogue_grid import catalogue_variant_grid_schema
from app.vehicle.services.configuration_vin_arrival import ConfigurationVinAssigned
from app.vehicle.services.configuration_vin_arrival import (
    assign_vin_to_record_configuration as _assign_vin_to_record_configuration,
)
from app.vehicle.services.configuration_vin_arrival import (
    find_record_for_configuration_vin as _find_record_for_configuration_vin,
)
from app.vehicle.services.configuration_vin_correction import (
    ConfigurationVinCorrected,
    correct_record_configuration_vin,
    revert_record_configuration_vin_correction,
)
from app.vehicle.services.data_export import VehicleExporter
from app.vehicle.services.document_car_facts import CarEquipment, DocumentCarFacts
from app.vehicle.services.document_car_facts import document_car_facts as _document_car_facts
from app.vehicle.services.group_vehicle import (
    group_vehicle_fill_recorded,
    note_vehicles_known_to_betriebe,
    note_vehicles_known_to_groups,
    note_vehicles_vehicle_holds,
    record_group_vehicle_fill,
    refresh_stale_list_rows,
)
from app.vehicle.services.host_configuration import BUILD as CONFIGURATION_MODE_BUILD
from app.vehicle.services.host_configuration import RECORD as CONFIGURATION_MODE_RECORD
from app.vehicle.services.host_configuration import (
    ConfigurationLabel,
    ConfigurationListingFacts,
    ConfigurationModeNotAllowedError,
    ConfigurationPriceLine,
    HostConfiguration,
    NoCatalogueVariantError,
    ProviderValuationInput,
)
from app.vehicle.services.merge import MERGED_EVENT as VEHICLE_MERGED_EVENT
from app.vehicle.services.merge import follow_vehicle_merge_on_configuration
from app.vehicle.services.merge import resolve_merged_id as _resolve_merged_id
from app.vehicle.services.merge_chain import find_merged_vehicle_ids, merged_vehicle_chain
from app.vehicle.services.order_plate import KnownCar, OrderPlate
from app.vehicle.services.order_plate import check_order_plate as _check_order_plate
from app.vehicle.services.order_plate import known_cars_by_plate as _known_cars_by_plate
from app.vehicle.services.plate import (
    PLATE_ENDED_EVENT,
    PLATE_RECORDED_EVENT,
    PlateRecordingCheck,
    PlateVersionRef,
    normalise_kontrollschild,
)
from app.vehicle.services.plate_lookup_cache import purge_expired_plate_lookups
from app.vehicle.services.reconciliation_targets import (
    configuration_exists,
    configuration_has_record,
    configuration_names_another_record,
    configuration_reference_check,
    configuration_untaken,
    configuration_vin_distinct_from,
    configuration_vin_of,
    sale_plate_applied,
    vehicle_is_merged,
    vehicle_reference_check,
    vehicle_vin_differs,
    vehicle_vin_distinct_from,
    vehicle_vin_of,
)
from app.vehicle.services.record_writer_fence import held_by_another_host as configuration_held_by_another_host
from app.vehicle.services.record_writer_fence import (
    register_hosts_fencing_record_writers,
    register_hosts_judging_a_typed_vin,
    register_hosts_keeping_car_identity,
    register_hosts_naming_stock_cars,
)
from app.vehicle.services.stock_holding import CONSUMERS as STOCK_HOLDING_CONSUMERS
from app.vehicle.services.stock_holding import apply_backfilled_holding
from app.vehicle.services.stock_list_facts import CarListFacts, StockListFacts
from app.vehicle.services.stock_list_facts import stock_list_facts as _stock_list_facts
from app.vehicle.services.stock_purchase_record import (
    StockPurchaseLearned,
    backfill_from_stock_purchase,
    count_unapplied_stock_purchase_facts,
)
from app.vehicle.services.vehicle_grid import vehicle_grid_schema
from app.vehicle.services.vin_correction import VIN_CORRECTED_EVENT, CorrectedVehicleVin
from app.vehicle.services.vin_correction import correct_vehicle_vin as _correct_vehicle_vin
from app.vehicle.services.vin_correction import find_other_record_carrying as _find_other_record_carrying
from app.vehicle.services.vin_resolution import ResolvedVehicleMdm
from app.vehicle.services.vin_resolution import (
    find_vehicle_mdm_by_chassis_number as _find_vehicle_mdm_by_chassis_number,
)
from app.vehicle.services.vin_resolution import (
    resolve_vehicle_mdm_by_chassis_number as _resolve_vehicle_mdm_by_chassis_number,
)
from app.vehicle.services.vin_resolution import resolve_vehicle_mdm_by_vin as _resolve_vehicle_mdm_by_vin
from app.vehicle.services.workshop_plate import PlateAnswer

logger = logging.getLogger(__name__)


# WP-7 PR-1: inventory's StockItem.vehicle_id references VehicleMdm (WP-5's
# three-layer model) — the first consumer of
# this half of the surface.
#
# get_vehicle_mdm_or_404 is wrapped, not re-exported directly from
# app.vehicle.services.vehicle_mdm: that module imports app.vehicle.schemas.
# vehicle_mdm (for update_vehicle_mdm's parameter type), which imported
# app.contact.public — and app.contact's services import THIS module, so a
# module-level import here was a real import cycle, not just a slow
# one. Deferred to call time, well after both modules have finished
# loading at process startup. (Since KAN-634 the schemas no longer import
# contact, so the cycle is gone; the deferral is kept, harmless.)
# KAN-123 step 6 (ADR-162): it answers the record's id and VIN, never the row.
def get_vehicle_mdm_or_404(db: Session, vehicle_id: uuid.UUID) -> ResolvedVehicleMdm:
    from app.vehicle.services.vehicle_mdm import get_vehicle_mdm_or_404 as _get_vehicle_mdm_or_404

    record = _get_vehicle_mdm_or_404(db, vehicle_id)
    return ResolvedVehicleMdm(id=record.id, vin=record.vin)


@dataclasses.dataclass(frozen=True)
class OdometerReading:
    """KAN-1653: one reading of a car as plain data: the day it was taken, when it was recorded, and
    the workshop stay (Aftersales' id) whose arrival or departure it is, if one."""

    value: int
    reading_date: dt.date
    recorded_at: dt.datetime
    service_stay_id: uuid.UUID | None


def latest_odometer_reading(db: Session, vehicle_id: uuid.UUID) -> OdometerReading | None:
    """The car's current reading (FR-V-07: the latest by reading date, ties by the one recorded
    last), or None without one. Read-only; Aftersales compares its own stay's reading with it."""

    from app.vehicle.services.vehicle_history import current_mileage as _current_mileage

    reading = _current_mileage(db, vehicle_id=vehicle_id)
    if reading is None:
        return None
    return OdometerReading(
        value=reading.value, reading_date=reading.reading_date, recorded_at=reading.created_at,
        service_stay_id=reading.service_stay_id,
    )


def current_mileage(db: Session, vehicle_id: uuid.UUID) -> int | None:
    """KAN-813 — the value of `latest_odometer_reading`; Aftersales keeps it with an arrival."""

    reading = latest_odometer_reading(db, vehicle_id)
    return reading.value if reading is not None else None


def resolve_merged_vehicle_id(db: Session, vehicle_id: uuid.UUID) -> uuid.UUID:
    """KAN-634 (FR-V-12) — the record a merged vehicle-mdm id now lives on:
    follows `merged_into_vehicle_id` to the end of the chain (A merged into
    B, B later into C gives C). An id that was never merged, or names no
    record, comes back unchanged. Read-only. Contact's consumer of
    `vehicle.vehicle_mdm.merged` asks it, so a merge delivered after a later
    one moves the party rows onto the live record, never onto a merged one."""

    return _resolve_merged_id(db, vehicle_id)


@dataclasses.dataclass(frozen=True)
class VehicleSummary:
    """The display fields another context denormalises about a vehicle_mdm
    row (CLAUDE.md rule 2's label, KAN-84) — plain data, never the ORM row.
    make/model/trim come from the OPTIONAL catalogue match and model_year
    from first registration, so all four may be None."""

    id: uuid.UUID
    vin: str
    vehicle_number: str
    make: str | None
    model: str | None
    model_year: int | None
    trim: str | None


_SUMMARY_BATCH = 500


def _vehicles_with_catalogue(db: Session, vehicle_ids: Iterable[uuid.UUID]):
    """The vehicle_mdm rows named, the catalogue chain (`catalogue_variant ->
    model_group -> brand`) eager-loaded so make/model/trim/kind never
    lazy-load per row; one query per 500 ids. An id naming no row is absent."""

    from sqlalchemy import select
    from sqlalchemy.orm import joinedload

    from app.vehicle.models.catalogue import ModelGroup, ModelVariant
    from app.vehicle.models.vehicle_mdm import VehicleMdm

    ids = list(dict.fromkeys(vehicle_ids))
    for start in range(0, len(ids), _SUMMARY_BATCH):
        yield from db.scalars(
            select(VehicleMdm)
            .options(
                joinedload(VehicleMdm.catalogue_variant).options(
                    joinedload(ModelVariant.model_group).options(joinedload(ModelGroup.brand))
                )
            )
            .where(VehicleMdm.id.in_(ids[start : start + _SUMMARY_BATCH]))
        ).all()


def get_vehicle_summaries(db: Session, vehicle_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, VehicleSummary]:
    """KAN-84 — the label source for contact's VehicleParty (and any other
    context that keeps a vehicle label), replacing the cross-context ORM
    relationship it used to join through. One query per 500 ids, with the
    catalogue chain (`catalogue_variant -> model_group -> brand`) eager-
    loaded so make/model/trim never lazy-load per row. An id with no
    vehicle_mdm row is simply absent from the result — dangling references
    are the nightly reconciliation's to report, not this read's to raise on.
    """

    return {
        v.id: VehicleSummary(
            id=v.id,
            vin=v.vin,
            vehicle_number=v.vehicle_number,
            make=v.make,
            model=v.model,
            model_year=v.model_year,
            trim=v.trim,
        )
        for v in _vehicles_with_catalogue(db, vehicle_ids)
    }


@dataclasses.dataclass(frozen=True)
class VehicleListingFacts:
    """KAN-925 — what a marketplace listing names about a vehicle record
    when its stock item has no configuration naming the car: the catalogue
    match's make, model and variant, and the variant's canonical
    `vehicle_kind`. All None without a catalogue match. Not
    `VehicleSummary`, whose shape is an event payload (ADR-119)."""

    make: str | None
    model: str | None
    trim: str | None
    vehicle_kind: str | None


def get_vehicle_listing_facts(
    db: Session, vehicle_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, VehicleListingFacts]:
    """KAN-925 — make, model, variant and vehicle kind of each vehicle record
    named, for Stock's marketplace feed; batched as `get_vehicle_summaries`,
    an id naming nothing absent. A read."""

    return {
        v.id: VehicleListingFacts(
            make=v.make,
            model=v.model,
            trim=v.trim,
            vehicle_kind=v.catalogue_variant.vehicle_kind if v.catalogue_variant else None,
        )
        for v in _vehicles_with_catalogue(db, vehicle_ids)
    }


def stammnummern(db: Session, *, vehicle_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    """KAN-950 — the Stammnummer (nine digits, as stored) of each vehicle record named, shown beside
    the VIN; a record without one and an id naming nothing are absent. Master data, the same for
    every dealer (ADR-013). One query per 500 ids. A read. Not a field of `VehicleSummary`, whose
    shape is an event payload (ADR-119)."""

    from sqlalchemy import select

    from app.vehicle.models.vehicle_mdm import VehicleMdm

    ids = list(dict.fromkeys(vehicle_ids))
    found: dict[uuid.UUID, str] = {}
    for start in range(0, len(ids), _SUMMARY_BATCH):
        rows = db.execute(
            select(VehicleMdm.id, VehicleMdm.stammnummer).where(
                VehicleMdm.id.in_(ids[start : start + _SUMMARY_BATCH]), VehicleMdm.stammnummer.is_not(None)
            )
        )
        found.update({vehicle_id: stammnummer for vehicle_id, stammnummer in rows})
    return found


def create_or_get_vehicle_mdm(
    db: Session, *, vin: str, catalogue_variant_id: uuid.UUID | None = None, actor_id: uuid.UUID | None = None
) -> tuple[ResolvedVehicleMdm, bool]:
    """Found or created on the session it is handed, committing it — for
    Vehicle's own callers and test set-up only. Another context resolves a
    VIN through `resolve_vehicle_mdm_by_vin` below, which runs this on a
    session of its own (KAN-337; `test_vin_resolution_is_vehicles.py`
    refuses a call from any other context). Same deferred-import reasoning
    as get_vehicle_mdm_or_404 above.
    """

    from app.vehicle.services.vehicle_mdm import create_or_get_vehicle_mdm as _create_or_get_vehicle_mdm

    record, created = _create_or_get_vehicle_mdm(
        db, vin=vin, catalogue_variant_id=catalogue_variant_id, actor_id=actor_id
    )
    # KAN-123 step 6 (ADR-162): plain data, never the row.
    return ResolvedVehicleMdm(id=record.id, vin=record.vin), created


def assign_vin_to_record_configuration(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    configuration_id: uuid.UUID,
    vin: str,
    actor_id: uuid.UUID | None,
    plate_answer: PlateAnswer | None = None,
) -> ConfigurationVinAssigned:
    """KAN-862 (ADR-242 (4)): a car before its VIN gets its VIN — the `record` configuration a
    workshop order names takes the VIN (normalised; an ISO 3779 VIN, or a pre-1981 car's chassis
    number under KAN-353's rule against the configuration's first registration) and is linked to
    the car's record, found or created through `resolve_vehicle_mdm_by_vin` — a chassis number's
    through `resolve_vehicle_mdm_by_chassis_number` with the configuration's make (KAN-535;
    ADR-242 T17). On Vehicle's own sessions, committed before this returns; idempotent for the
    same number. 404 another Betrieb's configuration; 422 `vin_invalid`,
    `chassis_number_requires_pre_1981_registration`, `chassis_number_requires_make`,
    `configuration_mode_not_allowed` (another mode), `configuration_vin_differs` (it carries
    another VIN); 409 `vin_names_merged_vehicle`.

    KAN-942 (ADR-441): the plate the desk typed on the configuration enters the register of
    `group_id` (from the token) on that record, source «Werkstatt, vor der VIN»; one that is no
    Swiss plate is left out. On another car of the group: 409 `plate_current_on_other_vehicle`
    (`details.holders`) before anything is written, until `plate_answer` moves it from exactly
    those cars or forms the Wechselschild."""

    return _assign_vin_to_record_configuration(
        db,
        tenant_id=tenant_id,
        group_id=group_id,
        configuration_id=configuration_id,
        vin=vin,
        actor_id=actor_id,
        plate_answer=plate_answer,
    )


def find_record_for_configuration_vin(
    db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID, vin: str
) -> uuid.UUID | None:
    """KAN-862 PR-3b (ADR-242 T20): the record `assign_vin_to_record_configuration` would link
    this `record` configuration to for `vin`, if it exists already, else None — a SELECT that writes
    nothing, with the assignment's own refusals (404, 422 `vin_invalid`,
    `chassis_number_requires_pre_1981_registration`, `chassis_number_requires_make`,
    `configuration_mode_not_allowed`, `configuration_vin_differs`, 409 `vin_names_merged_vehicle`).
    Only a configuration an earlier assignment linked follows its record to a merge's survivor, as
    the assignment's retry does. «Fahrzeug ist da» asks it before anything is written. It reads the
    configuration afresh (the assignment writes on Vehicle's own sessions), so a copy of that row on
    `db` is refreshed — a caller never holds unflushed changes to it (rule 1: Vehicle's row)."""

    return _find_record_for_configuration_vin(db, tenant_id=tenant_id, configuration_id=configuration_id, vin=vin)


def resolve_vehicle_mdm_by_vin(
    db: Session, *, vin: str, actor_id: uuid.UUID | None, catalogue_variant_id: uuid.UUID | None = None
) -> ResolvedVehicleMdm:
    """FR-V-04/FR-V-15: the vehicle-mdm record for `vin`, created if
    vehicle-mdm has never seen it — committed before this returns, on a
    session of Vehicle's own bound to `db`'s database, so the caller's
    pending work is neither committed nor rolled back, and a lost insert
    race resolves to the winner's record (KAN-257). Stock's promotion at
    purchase booking (ADR-045, ADR-103) is the caller today; KAN-337 moved
    the resolution here from `inventory/services/vehicle_resolution.py` so
    no context keeps a copy. Returns plain data. `actor_id` is the user
    whose request created the record — required, so no caller leaves out who
    acted; `None` only for a system write (KAN-243).
    """

    return _resolve_vehicle_mdm_by_vin(db, vin=vin, catalogue_variant_id=catalogue_variant_id, actor_id=actor_id)


def find_vehicle_mdm_by_chassis_number(
    db: Session, *, chassis_number: str, make: str | None
) -> ResolvedVehicleMdm | None:
    """KAN-535: the pre-1981 car's chassis-number record for this number and
    make (case, spaces, hyphens and accents ignored), or None — a read that
    creates nothing. Stock asks it before it touches vehicle-mdm, so a car
    already in its stock is refused without a write."""

    return _find_vehicle_mdm_by_chassis_number(db, chassis_number=chassis_number, make=make)


def resolve_vehicle_mdm_by_chassis_number(
    db: Session,
    *,
    chassis_number: str,
    make: str | None,
    first_registration_date: dt.date | None,
    actor_id: uuid.UUID | None,
) -> ResolvedVehicleMdm:
    """KAN-535 (ADR-103 as amended; Anto, 2026-11-13, option A): what
    `resolve_vehicle_mdm_by_vin` is for a car first registered before 1981
    that carries a chassis number instead of a VIN. Its record is the number
    together with its make, compared tolerantly; found, or created with the
    first registration — on Vehicle's own session, committed before this
    returns. 422 `invalid_vin` for a VIN (that is a VIN record),
    `chassis_number_requires_pre_1981_registration` without a first
    registration before 1981, `chassis_number_requires_make` without a make.
    Stock's purchase booking is the caller."""

    return _resolve_vehicle_mdm_by_chassis_number(
        db,
        chassis_number=chassis_number,
        make=make,
        first_registration_date=first_registration_date,
        actor_id=actor_id,
    )


def get_vehicle_equipment(db: Session, vehicle_id: uuid.UUID) -> dict:
    """WP-7 PR-8 (ADR-062) — same deferred-import reasoning as the two
    functions above."""

    from app.vehicle.services.vehicle_mdm import get_vehicle_equipment as _get_vehicle_equipment

    return _get_vehicle_equipment(db, vehicle_id)


def has_current_energy_rating(db: Session, vehicle_id: uuid.UUID) -> bool:
    """WP-7 PR-8's Energieetikette blocking-condition check."""

    from app.vehicle.services.vehicle_mdm import has_current_energy_rating as _has_current_energy_rating

    return _has_current_energy_rating(db, vehicle_id)


@dataclasses.dataclass(frozen=True)
class VehicleMatch:
    """KAN-754 (ADR-162) — what the matching waterfall answers another
    context: the rung that matched and the record as plain data
    (`ResolvedVehicleMdm`, its id and VIN), never the live `VehicleMdm` row
    that `app.vehicle.services.matching.MatchResult` carries for Vehicle's
    own callers."""

    rung: str  # "vin" | "stammnummer" | "plate" | "type_approval" | "no_match"
    vehicle: ResolvedVehicleMdm | None
    decisive: bool
    requires_confirmation: bool
    match_code: int | None = None  # only set on the type_approval rung


def match_vehicle(
    db: Session,
    *,
    vin: str | None = None,
    stammnummer: str | None = None,
    plate: str | None = None,
    canton: str | None = None,
    vehicle_kind: str | None = None,
    type_approval_number: str | None = None,
    first_registration_date: dt.date | None = None,
    group_id: uuid.UUID,
) -> VehicleMatch:
    """WP-8 PR-5 — FR-S-08's trade-in plate/VIN search, the first consumer
    outside vehicle itself. `app.vehicle.services.matching` has no import
    of app.contact at all, so this one doesn't strictly need the deferred
    idiom the three above do.

    `group_id` is required (KAN-467): a plate is matched in the caller's dealer
    group's register only — the caller passes the token's group.

    KAN-754: the answer is a frozen `VehicleMatch` — the matched record's id
    and VIN, never the row (ADR-162).
    """

    from app.vehicle.services.matching import match_vehicle as _match_vehicle

    found = _match_vehicle(
        db,
        vin=vin,
        stammnummer=stammnummer,
        plate=plate,
        canton=canton,
        vehicle_kind=vehicle_kind,
        type_approval_number=type_approval_number,
        first_registration_date=first_registration_date,
        group_id=group_id,
    )
    record = found.vehicle
    return VehicleMatch(
        rung=found.rung,
        vehicle=ResolvedVehicleMdm(id=record.id, vin=record.vin) if record is not None else None,
        decisive=found.decisive,
        requires_confirmation=found.requires_confirmation,
        match_code=found.match_code,
    )


@dataclasses.dataclass(frozen=True)
class SearchTargets:
    """KAN-922 (ADR-255) — the cars a search string names by a Stammnummer or a
    Kontrollschild: plain ids, never a plate or any other value (ADR-162)."""

    vehicle_ids: frozenset[uuid.UUID]
    configuration_ids: frozenset[uuid.UUID]


def search_targets(db: Session, query: str, *, tenant_id: uuid.UUID, group_id: uuid.UUID) -> SearchTargets:
    """KAN-922 — for another context's search box: the vehicle-mdm records and
    the caller's configurations a Stammnummer names (as stored or printed with
    dots) or (KAN-1263) a whole VIN, or the cars a Kontrollschild is current on
    in the caller's group's register. Empty for any other string. `tenant_id` and `group_id` come from
    the token. Reads only, on the caller's session (KAN-1129: a plate read is
    neither limited nor audited)."""

    from app.vehicle.services.search import identifier_targets

    found = identifier_targets(db, query, tenant_id=tenant_id, group_id=group_id)
    return SearchTargets(vehicle_ids=found.vehicle_ids, configuration_ids=found.configuration_ids)


def vin_targets(db: Session, vin: str, *, tenant_id: uuid.UUID) -> SearchTargets:
    """KAN-1263 — the cars a whole ISO VIN names, in the one spelling
    (`normalise_vin`): the vehicle-mdm record carrying it with its merge
    survivor, and the caller's Betrieb's configurations carrying it
    (`tenant_id`, from the token; never another Betrieb's). Empty for anything
    that is no ISO VIN. What `search_targets` answers for a typed VIN, for a
    caller that holds the VIN and no group (Stock's create). Reads only, on
    the caller's session."""

    from app.vehicle.services.search import vin_targets as _vin_targets

    found = _vin_targets(db, vin, tenant_id=tenant_id)
    return SearchTargets(vehicle_ids=found.vehicle_ids, configuration_ids=found.configuration_ids)


def current_plates(db: Session, *, group_id: uuid.UUID, vehicle_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    """The current plate («VD 498605», canton included) of each car the caller names, in the
    caller's group's register (`group_id`, from the token): the plate current on the Swiss day,
    the newest of two; a car without one is absent (ADR-361). Read today by the workshop's phone
    (every order's car, in the house or not; KAN-1129 PR-4c) and by the Stock
    grid and the group stock row (KAN-1129 PR-4b, ADR-384). Plain values; reads only, on the
    caller's session — neither limited nor audited."""

    from app.vehicle.services.plate import current_plates as _current_plates

    return _current_plates(db, group_id=group_id, vehicle_ids=vehicle_ids)


def stock_list_facts(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    configuration_ids: Iterable[uuid.UUID],
    vehicle_ids: Iterable[uuid.UUID],
) -> StockListFacts:
    """KAN-1321: «Treibstoff», «Getriebe» and «PS» of the cars on Stock's list — from each
    configuration named (the caller's Betrieb's only), and from each vehicle record's catalogue
    variant for an item without one. Plain values (rule 3); a read."""

    return _stock_list_facts(db, tenant_id=tenant_id, configuration_ids=configuration_ids, vehicle_ids=vehicle_ids)


def document_car_facts(
    db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID | None, vehicle_id: uuid.UUID | None
) -> DocumentCarFacts:
    """KAN-1329: VIN, Stammnummer, first registration, mileage, colour and chosen options of one car,
    for a sales document: from its vehicle record and its configuration (the caller's Betrieb's
    only). Plain values (rule 3); a read."""

    return _document_car_facts(db, tenant_id=tenant_id, configuration_id=configuration_id, vehicle_id=vehicle_id)


def current_plate_for_billing_package(db: Session, *, group_id: uuid.UUID, vehicle_id: uuid.UUID) -> str | None:
    """KAN-964 (ADR-278 (4), ADR-327): the current plate of the one car a workshop order of the
    caller's Betrieb names, read when «Rechnungsbereit» makes the order's package — also after
    the car left. None when the car has no current plate. Reads only, on the caller's session
    (KAN-1129: neither limited nor audited)."""

    from app.vehicle.services.plate import current_plates

    return current_plates(db, group_id=group_id, vehicle_ids=[vehicle_id]).get(vehicle_id)


def check_plate_handover(
    db: Session,
    *,
    group_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    plate: str,
    canton: str,
    valid_from: dt.date,
    move_from: Sequence[PlateVersionRef] = (),
    replaces_from: dt.date | None = None,
) -> PlateRecordingCheck:
    """KAN-523, KAN-1379 — Sales asks whether the plate typed on a contract can be
    recorded on the sold car in the group's register, before it publishes
    `sales.contract.plate_recorded` (whose vehicle consumer records it). Raises the
    register's refusals — 409 `plate_current_on_other_vehicle` names the group's
    other car(s). `replaces_from`: the first day of the plate the contract gave
    this car before, when it is corrected. Reads only and commits nothing."""

    from app.vehicle.services.plate_handover import check_plate_handover as _check_plate_handover

    return _check_plate_handover(
        db,
        group_id=group_id,
        vehicle_id=vehicle_id,
        plate=plate,
        canton=canton,
        valid_from=valid_from,
        move_from=move_from,
        replaces_from=replaces_from,
    )


def known_cars_by_plate(
    db: Session, *, tenant_id: uuid.UUID, group_id: uuid.UUID, typed: str, configuration_id: uuid.UUID | None = None
) -> list[KnownCar]:
    """KAN-942 (ADR-441) — the one or two cars of the caller's group (from the token) that carry
    exactly the typed plate today, for «Neuer Auftrag» to ask which car it is; none for a text that is
    no Swiss plate, and none for a car before its VIN (`configuration_id`, the caller's Betrieb's, else
    404) whose Wechselschild was answered before. Plain values; reads only."""

    return _known_cars_by_plate(
        db, tenant_id=tenant_id, group_id=group_id, typed=typed, configuration_id=configuration_id
    )


def check_order_plate(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    answer: PlateAnswer,
    vehicle_id: uuid.UUID | None = None,
    configuration_id: uuid.UUID | None = None,
) -> OrderPlate:
    """KAN-942 (ADR-441) — the register's refusals for a workshop order's car before the order is
    saved: 409 `plate_current_on_other_vehicle` while a car before its VIN (`configuration_id`) carries
    a plate another car of the group has and `answer` does not settle it; for a car with its record
    (`vehicle_id`) the answer names the plate it takes over. What comes back is what the order states in
    `aftersales.service_order.plate_answered`, whose consumer here writes the register. Reads only."""

    return _check_order_plate(
        db,
        tenant_id=tenant_id,
        group_id=group_id,
        answer=answer,
        vehicle_id=vehicle_id,
        configuration_id=configuration_id,
    )


def catalogue_variants_across_brands(
    db: Session, *, vehicle_kind: str, built_from: dt.date, built_until: dt.date
) -> list[CatalogueVariantPick]:
    """KAN-962 (ADR-310 as amended) — a spread of the stored catalogue variants of one vehicle kind
    built in every month from `built_from` to `built_until`, one per model group (one with a list
    price first), the brands in turn, as the ids of the variant, its model group and its brand only:
    the staging test Betrieb's seed names its sample cars by them, from master data every Betrieb may
    read (ADR-013, ADR-075), without a lookup of its own. A read; no provider is asked."""

    return _catalogue_variants_across_brands(
        db, vehicle_kind=vehicle_kind, built_from=built_from, built_until=built_until
    )


def has_vehicle_data_connection(db: Session, *, tenant_id: uuid.UUID) -> bool:
    """KAN-862 (Anto, 2026-12-03) — whether the Betrieb has an enabled vehicle-data (auto-i-dat)
    connection, through which «find the car» identifies a car. A read; deferred import as above."""

    from app.vehicle.services.catalogue_sync import find_enabled_vehicle_data_connection

    return find_enabled_vehicle_data_connection(db, tenant_id=tenant_id) is not None


def get_configuration_for_host(db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID) -> HostConfiguration:
    """C-F (KAN-10) — what an offer, a stock item or a valuation reads from
    the configuration it stores. 404 for another tenant's configuration.
    Deferred import: `configuration_host` reaches `services.vehicle_mdm`,
    the cycle described above `get_vehicle_mdm_or_404`."""

    from app.vehicle.services.configuration_host import get_configuration_for_host as _get

    return _get(db, tenant_id=tenant_id, configuration_id=configuration_id)


def get_provider_valuation_input(
    db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID
) -> ProviderValuationInput | None:
    """KAN-552 — what the identAPI's valuation needs about a configured car:
    the Betrieb's vehicle-data connection, the FzKey at that provider, the
    variant's model-year range, the first registration, the mileage and the
    selected options' OptKeys. `None` without a connection; 404 for another
    Betrieb's configuration; 422 `no_catalogue_variant` (`NoCatalogueVariantError`)
    when the car has no FzKey there. A read; deferred import as above."""

    from app.vehicle.services.provider_valuation_input import provider_valuation_input as _read

    return _read(db, tenant_id=tenant_id, configuration_id=configuration_id)


def get_configuration_labels(
    db: Session, tenant_by_configuration: dict[uuid.UUID, uuid.UUID]
) -> dict[uuid.UUID, ConfigurationLabel]:
    """KAN-534 — each configuration's current label (KAN-1310: with its
    exterior colour and body code), for Stock's copies of them on
    `stock_item` (rule 2), read only in the
    Betrieb each host row names (configuration id -> tenant id). A read;
    deferred import as above."""

    from app.vehicle.services.configuration_host import get_configuration_labels as _labels

    return _labels(db, tenant_by_configuration)


def get_configuration_listing_facts(
    db: Session, tenant_by_configuration: dict[uuid.UUID, uuid.UUID]
) -> dict[uuid.UUID, ConfigurationListingFacts]:
    """KAN-925 — make, model, variant, vehicle kind, model year and the
    selected options' equipment features of each configuration, for Stock's
    marketplace feed; read only in the Betrieb each host row names
    (configuration id -> tenant id). A read; deferred import as above."""

    from app.vehicle.services.configuration_host import get_configuration_listing_facts as _facts

    return _facts(db, tenant_by_configuration)


def copy_configuration_for_host(
    db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID, actor_id: uuid.UUID | None
) -> HostConfiguration:
    """FR-C-11 (KAN-188) — a host that copies itself (Sales' Save-and-copy)
    gets its own copy of the configuration it stores, never a second
    reference to the same one. Commits its own transaction (ADR-047): the
    caller hands it a session of its own and, if its own write then fails,
    calls `discard_configuration_copy`. Deferred import as above."""

    from app.vehicle.services.configuration_host import copy_configuration_for_host as _copy

    return _copy(db, tenant_id=tenant_id, configuration_id=configuration_id, actor_id=actor_id)


def discard_configuration_copy(
    db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID, actor_id: uuid.UUID | None
) -> None:
    """KAN-188 — the compensating action of `copy_configuration_for_host`,
    for a copy no host stored. Commits its own transaction (ADR-047)."""

    from app.vehicle.services.configuration_host import discard_host_configuration_copy as _discard

    _discard(db, tenant_id=tenant_id, configuration_id=configuration_id, actor_id=actor_id)


def correct_vehicle_vin(
    db: Session,
    *,
    vehicle_id: uuid.UUID,
    old_vin: str,
    new_vin: str,
    reason: str,
    actor_id: uuid.UUID | None,
    tenant_id: uuid.UUID,
    configuration_id: uuid.UUID | None = None,
    compensation: bool = False,
    include_record: bool = True,
    relink_configuration_only: bool = False,
    restore_chassis_make_key: str | None = None,
) -> CorrectedVehicleVin:
    """KAN-557 (ADR-116 (2)-(3)): Stock's «VIN korrigieren» asks Vehicle,
    which owns the VIN, to rewrite the record's VIN from `old_vin` to
    `new_vin` — and, when `configuration_id` names the stock car's
    configuration in `tenant_id`, to have that configuration follow. On a
    session of Vehicle's own, committed before this returns, so the caller's
    pending work is neither committed nor rolled back (ADR-047). Compare and
    set: a record already carrying `new_vin` writes nothing again (a retry).
    The answer says what changed (`record_changed`, `configuration_vin_changed`,
    `configuration_relinked`); a re-linked configuration is compensated with
    `relink_configuration_only=True`;
    the compensation is the same call with the VINs swapped,
    `compensation=True`, and only what changed — `include_record=False` and
    no `configuration_id` leave either alone. Refusals: 404, 409 `vehicle_merged`,
    `vehicle_vin_changed`, `vin_belongs_to_other_vehicle`,
    `vin_names_merged_vehicle` (only another car's merged duplicate carries
    the VIN; the survivor is named, KAN-729 — the car's own merged duplicate
    gives it up and takes the old VIN, KAN-730), 422
    `configuration_vin_differs`, `invalid_vin` (a chassis number on a VIN
    record), `chassis_number_requires_pre_1981_registration` — each with
    nothing written.

    KAN-535 (Anto, 2026-11-14, option B): a pre-1981 car's chassis-number
    record is corrected the same way — it keeps its make and first
    registration, and collides only with a record of the same make; a real
    VIN makes it a VIN record, and the answer's `previous_chassis_make_key`
    is what that conversion's compensation passes back as
    `restore_chassis_make_key`."""

    return _correct_vehicle_vin(
        db,
        vehicle_id=vehicle_id,
        old_vin=old_vin,
        new_vin=new_vin,
        reason=reason,
        actor_id=actor_id,
        tenant_id=tenant_id,
        configuration_id=configuration_id,
        compensation=compensation,
        include_record=include_record,
        relink_configuration_only=relink_configuration_only,
        restore_chassis_make_key=restore_chassis_make_key,
    )


def find_vehicle_mdm_carrying_corrected_vin(
    db: Session, *, vehicle_id: uuid.UUID, new_vin: str
) -> ResolvedVehicleMdm | None:
    """KAN-535: another vehicle-mdm record that already carries `new_vin`
    the way this record would carry it once corrected — a VIN by itself, a
    pre-1981 car's chassis number together with this record's make (the
    number alone may be another make's car). A read that writes nothing;
    Stock asks it before «VIN korrigieren» touches anything, so a car its
    stock already holds is refused naming that stock item."""

    other = _find_other_record_carrying(db, vehicle_id=vehicle_id, new_vin=new_vin)
    return ResolvedVehicleMdm(id=other.id, vin=other.vin) if other is not None else None


def run_daily_plate_lookup_purge(db: Session) -> None:
    """KAN-42 (C-D) — the daily job that deletes plate-lookup cache rows past
    their TTL (`app.vehicle.services.plate_lookup_cache`). Registered in
    `app/daily_job_registry.py`."""

    deleted = purge_expired_plate_lookups(db)
    if deleted:
        logger.info("plate-lookup cache purge", extra={"deleted": deleted})


__all__ = [
    "CONFIGURATION_MODE_BUILD",
    "CONFIGURATION_MODE_RECORD",
    "PLATE_ENDED_EVENT",
    "PLATE_RECORDED_EVENT",
    "SPEC_BLOCK_ALL_FIELDS",
    "STOCK_HOLDING_CONSUMERS",
    "VEHICLE_MERGED_EVENT",
    "VIN_CORRECTED_EVENT",
    "CarEquipment",
    "CarListFacts",
    "ConfigurationLabel",
    "ConfigurationListingFacts",
    "ConfigurationModeNotAllowedError",
    "ConfigurationPriceLine",
    "ConfigurationVinAssigned",
    "ConfigurationVinCorrected",
    "CorrectedVehicleVin",
    "DocumentCarFacts",
    "HostConfiguration",
    "KnownCar",
    "NoCatalogueVariantError",
    "OrderPlate",
    "PlateAnswer",
    "PlateRecordingCheck",
    "PlateVersionRef",
    "ProviderValuationInput",
    "ResolvedVehicleMdm",
    "SearchTargets",
    "StockListFacts",
    "StockPurchaseLearned",
    "VehicleExporter",
    "VehicleListingFacts",
    "VehicleMatch",
    "VehicleSummary",
    "apply_backfilled_holding",
    "assign_vin_to_record_configuration",
    "backfill_from_stock_purchase",
    "catalogue_variant_grid_schema",
    "check_order_plate",
    "check_plate_handover",
    "configuration_exists",
    "configuration_has_record",
    "configuration_held_by_another_host",
    "configuration_names_another_record",
    "configuration_reference_check",
    "configuration_untaken",
    "configuration_vin_distinct_from",
    "configuration_vin_of",
    "copy_configuration_for_host",
    "correct_record_configuration_vin",
    "correct_vehicle_vin",
    "count_unapplied_stock_purchase_facts",
    "create_or_get_vehicle_mdm",
    "current_plate_for_billing_package",
    "current_plates",
    "discard_configuration_copy",
    "document_car_facts",
    "find_merged_vehicle_ids",
    "find_vehicle_mdm_by_chassis_number",
    "find_vehicle_mdm_carrying_corrected_vin",
    "follow_vehicle_merge_on_configuration",
    "get_configuration_for_host",
    "get_configuration_labels",
    "get_configuration_listing_facts",
    "get_provider_valuation_input",
    "get_vehicle_equipment",
    "get_vehicle_listing_facts",
    "get_vehicle_mdm_or_404",
    "get_vehicle_summaries",
    "group_vehicle_fill_recorded",
    "has_current_energy_rating",
    "has_vehicle_data_connection",
    "known_cars_by_plate",
    "match_vehicle",
    "merged_vehicle_chain",
    "normalise_kontrollschild",
    "note_vehicles_known_to_betriebe",
    "note_vehicles_known_to_groups",
    "note_vehicles_vehicle_holds",
    "record_group_vehicle_fill",
    "refresh_stale_list_rows",
    "register_hosts_fencing_record_writers",
    "register_hosts_judging_a_typed_vin",
    "register_hosts_keeping_car_identity",
    "register_hosts_naming_stock_cars",
    "resolve_merged_vehicle_id",
    "resolve_vehicle_mdm_by_chassis_number",
    "resolve_vehicle_mdm_by_vin",
    "revert_record_configuration_vin_correction",
    "run_daily_plate_lookup_purge",
    "sale_plate_applied",
    "search_targets",
    "spec_block_as_dict",
    "spec_block_field_names",
    "stammnummern",
    "stock_list_facts",
    "vehicle_grid_schema",
    "vehicle_is_merged",
    "vehicle_reference_check",
    "vehicle_vin_differs",
    "vehicle_vin_distinct_from",
    "vehicle_vin_of",
    "vin_targets",
]
