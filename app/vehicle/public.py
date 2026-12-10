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
from app.vehicle.services.configuration_vin_arrival import ConfigurationVinAssigned
from app.vehicle.services.configuration_vin_arrival import (
    assign_vin_to_record_configuration as _assign_vin_to_record_configuration,
)
from app.vehicle.services.configuration_vin_arrival import (
    find_record_for_configuration_vin as _find_record_for_configuration_vin,
)
from app.vehicle.services.data_export import VehicleExporter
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
from app.vehicle.services.plate import PlateRecordingCheck, PlateVersionRef
from app.vehicle.services.plate_lookup_cache import purge_expired_plate_lookups
from app.vehicle.services.reconciliation_targets import (
    configuration_exists,
    configuration_has_record,
    configuration_reference_check,
    configuration_untaken,
    configuration_vin_distinct_from,
    vehicle_is_merged,
    vehicle_reference_check,
    vehicle_vin_differs,
    vehicle_vin_distinct_from,
)
from app.vehicle.services.record_writer_fence import held_by_another_host as configuration_held_by_another_host
from app.vehicle.services.record_writer_fence import (
    register_hosts_fencing_record_writers,
    register_hosts_keeping_car_identity,
)
from app.vehicle.services.stock_holding import CONSUMERS as STOCK_HOLDING_CONSUMERS
from app.vehicle.services.stock_holding import apply_backfilled_holding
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


def current_mileage(db: Session, vehicle_id: uuid.UUID) -> int | None:
    """KAN-813 — the car's current mileage (FR-V-07: the latest reading by reading date),
    or None without a reading. Read-only; Aftersales shows it beside «Fahrzeug ist da»."""

    from app.vehicle.services.vehicle_history import current_mileage as _current_mileage

    reading = _current_mileage(db, vehicle_id=vehicle_id)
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
    db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID, vin: str, actor_id: uuid.UUID | None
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
    another VIN); 409 `vin_names_merged_vehicle`."""

    return _assign_vin_to_record_configuration(
        db, tenant_id=tenant_id, configuration_id=configuration_id, vin=vin, actor_id=actor_id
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


def search_targets(
    db: Session, query: str, *, actor_id: uuid.UUID, tenant_id: uuid.UUID, group_id: uuid.UUID
) -> SearchTargets:
    """KAN-922 — for another context's search box: the vehicle-mdm records and
    the caller's configurations a Stammnummer names (as stored or printed with
    dots), or the cars a Kontrollschild is current on in the caller's group's
    register. Empty for any other string. `actor_id`, `tenant_id` and
    `group_id` come from the token. A plate that names cars is a plate read
    (ADR-085): authorised, audited and counted for `actor_id`, its audit rows
    committed on Vehicle's own session; past the limit it names none."""

    from app.vehicle.services.search import identifier_targets

    found = identifier_targets(db, query, actor_id=actor_id, tenant_id=tenant_id, group_id=group_id)
    return SearchTargets(vehicle_ids=found.vehicle_ids, configuration_ids=found.configuration_ids)


def current_plates_in_house(
    db: Session,
    *,
    actor_id: uuid.UUID,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    vehicle_ids: Iterable[uuid.UUID],
    matching: str | None = None,
    searched: bool = False,
) -> dict[uuid.UUID, str]:
    """KAN-814 part 4 (ADR-085 amended, Anto, 2026-11-30): the current plate («VD 498605») of
    each car the caller names as in the house at its Betrieb (a running stay with an open
    workshop order — the caller's to know), for the technician's phone; with `matching`, only
    the cars whose plate contains it; `searched` (or `matching`) records the purpose as the
    phone's search. Every car returned is a plate read, audited but not counted toward the
    per-user limit. Commits its audit rows on Vehicle's own session, never the caller's. Its
    callers are a closed list (`test_plate_in_house_read_callers.py`): the limit holds only
    while nobody else names cars to it."""

    from app.vehicle.services.plate_read_guard import read_current_plates_in_house

    return read_current_plates_in_house(
        db,
        actor_id=actor_id,
        tenant_id=tenant_id,
        group_id=group_id,
        vehicle_ids=list(vehicle_ids),
        matching=matching,
        purpose="workshop_search" if searched or matching is not None else "workshop_in_house",
    )


def current_plate_for_billing_package(
    db: Session,
    *,
    actor_id: uuid.UUID,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    vehicle_id: uuid.UUID,
) -> str | None:
    """KAN-964 (ADR-278 (4); ADR-085 amended, Anto, 2026-12-09, D4 = A; ADR-327): the current
    plate of the one car a workshop order of the caller's Betrieb names, read once when
    «Rechnungsbereit» makes the order's package — also after the car left (a release taken back
    and made again). Audited like the phone's read (`plate_read_in_house`, reason
    `billing_package`), never counted toward the per-user limit: the caller names one car of its
    own order, nobody browses. None when the car has no current plate. Commits its audit row on
    Vehicle's own session, never the caller's (ADR-047). A caller of the closed list in
    `test_plate_in_house_read_callers.py`."""

    from app.vehicle.services.plate_read_guard import read_current_plates_in_house

    return read_current_plates_in_house(
        db,
        actor_id=actor_id,
        tenant_id=tenant_id,
        group_id=group_id,
        vehicle_ids=[vehicle_id],
        purpose="billing_package",
    ).get(vehicle_id)


def check_plate_handover(
    db: Session,
    *,
    actor_id: uuid.UUID,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    plate: str,
    canton: str,
    valid_from: dt.date,
    move_from: Sequence[PlateVersionRef] = (),
) -> PlateRecordingCheck:
    """KAN-523 — Sales' «Rechnung anfordern» asks whether the plate the sold
    car leaves with can be recorded on it in the group's register, before it
    publishes `sales.contract.invoice_requested` (whose vehicle consumer
    records it). Raises the register's refusals — 409
    `plate_current_on_other_vehicle` names the group's other car(s) through
    the plate-read guard, which commits its audit rows: hand it a session of
    your own (ADR-047)."""

    from app.vehicle.services.plate_handover import check_plate_handover as _check_plate_handover

    return _check_plate_handover(
        db,
        actor_id=actor_id,
        tenant_id=tenant_id,
        group_id=group_id,
        vehicle_id=vehicle_id,
        plate=plate,
        canton=canton,
        valid_from=valid_from,
        move_from=move_from,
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
    """KAN-534 — each configuration's current label, for Stock's nightly
    refresh of `stock_item.configuration_label` (rule 2), read only in the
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
    "SPEC_BLOCK_ALL_FIELDS",
    "STOCK_HOLDING_CONSUMERS",
    "VEHICLE_MERGED_EVENT",
    "VIN_CORRECTED_EVENT",
    "ConfigurationLabel",
    "ConfigurationListingFacts",
    "ConfigurationModeNotAllowedError",
    "ConfigurationPriceLine",
    "ConfigurationVinAssigned",
    "CorrectedVehicleVin",
    "HostConfiguration",
    "NoCatalogueVariantError",
    "PlateRecordingCheck",
    "PlateVersionRef",
    "ProviderValuationInput",
    "ResolvedVehicleMdm",
    "SearchTargets",
    "StockPurchaseLearned",
    "VehicleExporter",
    "VehicleListingFacts",
    "VehicleMatch",
    "VehicleSummary",
    "apply_backfilled_holding",
    "assign_vin_to_record_configuration",
    "backfill_from_stock_purchase",
    "check_plate_handover",
    "configuration_exists",
    "configuration_has_record",
    "configuration_held_by_another_host",
    "configuration_reference_check",
    "configuration_untaken",
    "configuration_vin_distinct_from",
    "copy_configuration_for_host",
    "correct_vehicle_vin",
    "count_unapplied_stock_purchase_facts",
    "create_or_get_vehicle_mdm",
    "current_plate_for_billing_package",
    "current_plates_in_house",
    "discard_configuration_copy",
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
    "has_current_energy_rating",
    "has_vehicle_data_connection",
    "match_vehicle",
    "merged_vehicle_chain",
    "register_hosts_fencing_record_writers",
    "register_hosts_keeping_car_identity",
    "resolve_merged_vehicle_id",
    "resolve_vehicle_mdm_by_chassis_number",
    "resolve_vehicle_mdm_by_vin",
    "run_daily_plate_lookup_purge",
    "search_targets",
    "spec_block_as_dict",
    "spec_block_field_names",
    "vehicle_grid_schema",
    "vehicle_is_merged",
    "vehicle_reference_check",
    "vehicle_vin_differs",
    "vehicle_vin_distinct_from",
]
