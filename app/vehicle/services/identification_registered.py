"""The registered-vehicle rungs of the identification waterfall, split from
`identification.py` (KAN-670, a pure move): Kontrollschild and Stammnummer —
the provider's Vehicle Build answer, the plate-lookup cache, the picker and
the `vehicle.plate_lookup.conflicted` event. `_built_vehicles_result` also
serves the VIN rung in `identification.py`.

Imports `identification_common.py` and `identification_types.py`. Nothing
here writes `vehicle-mdm` (ADR-070).
"""

import dataclasses
import datetime as dt
import logging
import uuid

from sqlalchemy.orm import Session

from app.core.outbox import OutboxEvent, publish
from app.integration.public import (
    BuiltVehicleData,
    PlateInfoData,
)
from app.vehicle.models.catalogue import ModelVariant
from app.vehicle.models.configuration import ConfigurationMatchMethod
from app.vehicle.services import plate_lookup_cache
from app.vehicle.services.identification_common import (
    _ask_provider,
    _existing_vehicle_result,
    _named_candidate,
    _store_variants,
    _typenschein_result,
)
from app.vehicle.services.identification_types import (
    _PLATE_CALL_LABEL,
    _STAMMNUMMER_CALL_LABEL,
    IdentificationNote,
    IdentificationOutcome,
    IdentificationResult,
    IdentifierKind,
    ObservedIdentity,
    PlateRecord,
    VariantCandidate,
)
from app.vehicle.services.matching import match_vehicle
from app.vehicle.services.plate_lookup_cache import CachedPlateRecord

logger = logging.getLogger(__name__)


# -- registered vehicles (plate, Stammnummer) ----------------------------------------


@dataclasses.dataclass(frozen=True)
class _Row:
    """One row of a Vehicle Build answer, live or cached (KAN-919): a
    registered car's identity and the stored variant the row named. The
    provider may answer one car with several rows — one per candidate
    variant — so rows are grouped by car (`_car_key`) before they are shown."""

    vehicle_kind_code: str
    brand_name: str
    model_description: str
    production_from: int | None
    production_to: int | None
    type_approval_number: str | None
    first_registration_date: dt.date | None
    stammnummer: str | None
    vin: str | None
    model_variant_id: uuid.UUID | None


def _live_row(vehicle: BuiltVehicleData, *, model_variant_id: uuid.UUID | None) -> _Row:
    return _Row(
        vehicle_kind_code=vehicle.vehicle_kind_code,
        brand_name=vehicle.brand_name,
        model_description=vehicle.model_description,
        production_from=vehicle.production_from,
        production_to=vehicle.production_to,
        type_approval_number=vehicle.type_approval_number,
        first_registration_date=vehicle.first_registration_date,
        stammnummer=vehicle.stammnummer,
        vin=vehicle.vin,
        model_variant_id=model_variant_id,
    )


def _cached_row(cached: CachedPlateRecord) -> _Row:
    info = cached.info
    return _Row(
        vehicle_kind_code=info.vehicle_kind_code,
        brand_name=info.brand_name,
        model_description=info.model_description,
        production_from=info.production_from,
        production_to=info.production_to,
        type_approval_number=info.type_approval_number,
        first_registration_date=info.first_registration_date,
        stammnummer=info.stammnummer,
        vin=cached.vin,
        model_variant_id=cached.model_variant_id,
    )


def _car_key(row: _Row) -> tuple[object, ...]:
    """Which registered car a row describes (KAN-919, ADR-252): its
    Stammnummer when shown, else its VIN, else its Typenschein and first
    registration — always with the Typenschein, since one car has one. One
    key, never a union: a row showing only the VIN and one showing only the
    Stammnummer stay two picker rows, which fails toward the advisor's pick,
    never toward a guess. Rows hiding both that share a Typenschein and a
    first registration are one car: everything carried from them is shared."""

    if row.stammnummer is not None:
        return ("stammnummer", row.stammnummer, row.type_approval_number)
    if row.vin is not None:
        return ("vin", row.vin, row.type_approval_number)
    return ("typenschein", row.type_approval_number, row.first_registration_date)


def _group_by_car(rows: list[_Row]) -> list[list[_Row]]:
    """The answer's rows grouped by car, cars and rows in the answer's order."""

    cars: dict[tuple[object, ...], list[_Row]] = {}
    for row in rows:
        cars.setdefault(_car_key(row), []).append(row)
    return list(cars.values())


def _one_vin(car: list[_Row]) -> str | None:
    """The car's VIN when its rows carry one and agree on it; rows that
    disagree carry none rather than a guess."""

    vins = {row.vin for row in car if row.vin is not None}
    return next(iter(vins)) if len(vins) == 1 else None


def _named_candidates(db: Session, car: list[_Row], *, first_registration_date: dt.date | None) -> list[VariantCandidate]:
    """Every stored variant the car's rows named, once each, in their order."""

    ids = list(dict.fromkeys(row.model_variant_id for row in car if row.model_variant_id is not None))
    named = (_named_candidate(db, variant_id, first_registration_date=first_registration_date) for variant_id in ids)
    return [candidate for candidate in named if candidate is not None]


def _record(db: Session, car: list[_Row]) -> PlateRecord:
    """A car the picker offers, with every variant the provider named for it
    (KAN-592, KAN-919) and its VIN. Needs a Typenschein to continue at; the
    Stammnummer may be withheld from this account."""

    first = car[0]
    assert first.type_approval_number is not None
    variants = _named_candidates(db, car, first_registration_date=first.first_registration_date)
    return PlateRecord(
        vehicle_kind_code=first.vehicle_kind_code,
        brand_name=first.brand_name,
        model_description=first.model_description,
        production_from=first.production_from,
        production_to=first.production_to,
        type_approval_number=first.type_approval_number,
        first_registration_date=first.first_registration_date,
        stammnummer=first.stammnummer,
        variant=variants[0] if len(variants) == 1 else None,
        variants=variants,
        vin=_one_vin(car),
    )


def _cacheable(vehicle: BuiltVehicleData, *, model_variant_id: uuid.UUID | None) -> CachedPlateRecord | None:
    """What the plate-lookup cache stores of a Vehicle Build row: plate →
    Typenschein + Stammnummer (+ first registration), the stored variant the
    row named (KAN-592) and the car's VIN when the row carried one (KAN-919,
    Anto 2026-12-03). A record the account may not see whole (the spec: `vrn`
    "depends on user group definition") cannot be cached and is left out."""

    if vehicle.type_approval_number is None or vehicle.stammnummer is None:
        return None
    info = PlateInfoData(
        vehicle_kind_code=vehicle.vehicle_kind_code,
        brand_name=vehicle.brand_name,
        model_description=vehicle.model_description,
        production_from=vehicle.production_from,
        production_to=vehicle.production_to,
        type_approval_number=vehicle.type_approval_number,
        first_registration_date=vehicle.first_registration_date,
        stammnummer=vehicle.stammnummer,
    )
    return CachedPlateRecord(info=info, model_variant_id=model_variant_id, vin=_storable_vin(vehicle.vin))


_VIN_MAX_LENGTH = 17  # `vehicle_plate_lookup_cache.vin`: no VIN is longer (ISO 3779)


def _storable_vin(vin: str | None) -> str | None:
    """The VIN the cache may keep. The provider's value arrives unchecked; one
    longer than any VIN is not one, and storing it would fail the whole
    answer's caching on every lookup — so the cache keeps the car without it."""

    if vin is not None and len(vin) > _VIN_MAX_LENGTH:
        logger.info("a Vehicle Build VIN of %d characters is not cached", len(vin))
        return None
    return vin


def _named_variant_id(vehicle: BuiltVehicleData, by_fz_key: dict[str, ModelVariant]) -> uuid.UUID | None:
    """The stored variant a Vehicle Build record named, if it named one."""

    if vehicle.variant is None:
        return None
    variant = by_fz_key.get(vehicle.variant.fz_key)
    return variant.id if variant is not None else None


def _is_conflict(records: list[PlateRecord]) -> bool:
    """One Stammnummer reported with two different Typenscheine. Distinct
    Stammnummern are distinct cars legitimately sharing a plate; a record
    without a Stammnummer can contradict nothing."""

    by_stammnummer: dict[str, set[str]] = {}
    for record in records:
        if record.stammnummer is not None:
            by_stammnummer.setdefault(record.stammnummer, set()).add(record.type_approval_number)
    return any(len(types) > 1 for types in by_stammnummer.values())


def _publish_plate_conflict(db: Session, *, tenant_id: uuid.UUID, plate: str, records: list[PlateRecord]) -> None:
    """`vehicle.plate_lookup.conflicted` — one Stammnummer reported under two
    Typenscheine (ADR-039, a data-quality fact). Payload: `plate` (normalised)
    and `records[]`, each `{stammnummer, typeApprovalNumber}`, **both always
    set** (KAN-593): a record the account may not see the Stammnummer of can
    contradict nothing (`_is_conflict`), so it is left out rather than sent as
    a null. The aggregate id is derived from (tenant, plate), so a consumer
    groups repeats of one plate by it.

    Published once per provider answer, never from the cache. An answer the
    cache cannot hold (a record without its Stammnummer or Typenschein, whole
    or not at all) is asked again on the next lookup and publishes again: each
    is a fact of its own — the provider said it at that moment — and a
    consumer is idempotent by `eventId` and groups by plate; no per-day
    dedupe is kept here (KAN-593, decided: it would need a read of the outbox
    or state of its own for a rare, consumer-less signal)."""

    publish(
        db,
        OutboxEvent(
            event_type="vehicle.plate_lookup.conflicted",
            tenant_id=tenant_id,
            producer="vehicle",
            aggregate_type="plate_lookup",
            aggregate_id=uuid.uuid5(uuid.NAMESPACE_URL, f"plate-lookup:{tenant_id}:{plate}"),
            payload={
                "plate": plate,
                "records": [
                    {"stammnummer": r.stammnummer, "typeApprovalNumber": r.type_approval_number}
                    for r in records
                    if r.stammnummer is not None
                ],
            },
        ),
    )
    db.commit()


def _picker_result(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    kind: IdentifierKind,
    match_method: ConfigurationMatchMethod,
    observed: ObservedIdentity,
    rows: list[PlateRecord],
    notes: list[IdentificationNote],
    conflict_plate: str | None,
) -> IdentificationResult:
    """Several registered cars are the picker, never a choice: a Wechselschild
    is legitimate, a conflict is said and reported once per provider answer
    (never again from the cache). `rows` are cars (KAN-919); in a conflict,
    the two sides of the contradiction are two of them, since every car key
    carries the Typenschein — nothing contradictory is merged."""

    conflict = _is_conflict(rows)
    if conflict and conflict_plate is not None and IdentificationNote.PLATE_CACHE_HIT not in notes:
        _publish_plate_conflict(db, tenant_id=tenant_id, plate=conflict_plate, records=rows)
    return IdentificationResult(
        kind=kind,
        match_method=match_method,
        outcome=IdentificationOutcome.PLATE_RECORDS,
        observed=observed,
        plate_records=rows,
        plate_records_interchangeable=not conflict,
        plate_records_conflict=conflict,
        notes=notes,
    )


def _registered_result(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    kind: IdentifierKind,
    match_method: ConfigurationMatchMethod,
    observed: ObservedIdentity,
    rows: list[_Row],
    notes: list[IdentificationNote],
    conflict_plate: str | None,
    prefer_stored: bool,
) -> IdentificationResult:
    """A Vehicle Build answer, live or cached, grouped by car (KAN-919):

    - a **conflict** (one Stammnummer under two Typenscheine) is the picker of
      each Stammnummer–Typenschein pair, each with the variants its rows named,
      reported once per provider answer: every car key carries the
      Typenschein, so grouping never merges the two sides of a contradiction;
    - **one car** carries its identity (the VIN included) into the observed
      facts; the variants its rows named are its candidates — one is decisive,
      several are the choice of its trim, never a Wechselschild; none
      continues at its Typenschein;
    - **several cars** are the picker (a Wechselschild), each car with its
      named variants and VIN — every car the answer names a Typenschein for,
      whether or not its Stammnummer is shown, and never one chosen."""

    cars = _group_by_car(rows)
    if len(cars) == 1:
        (car,) = cars
        first = car[0]
        observed = dataclasses.replace(
            observed,
            stammnummer=first.stammnummer or observed.stammnummer,
            type_approval_number=first.type_approval_number or observed.type_approval_number,
            first_registration_date=first.first_registration_date or observed.first_registration_date,
            vin=observed.vin or _one_vin(car),
        )
        variants = _named_candidates(db, car, first_registration_date=observed.first_registration_date)
        if variants:
            return IdentificationResult(
                kind=kind, match_method=match_method, outcome=IdentificationOutcome.VARIANTS, observed=observed,
                variants=variants, best_match_available=False, notes=notes,
            )
        if first.type_approval_number is not None:
            return _typenschein_result(
                db, tenant_id=tenant_id, actor_id=actor_id, kind=kind, match_method=match_method,
                type_approval_number=first.type_approval_number, observed=observed, notes=notes,
                prefer_stored=prefer_stored,
            )
        return IdentificationResult(
            kind=kind, match_method=match_method, outcome=IdentificationOutcome.NONE, observed=observed, notes=notes
        )

    offered = [_record(db, car) for car in cars if car[0].type_approval_number is not None]
    if len(offered) < len(cars):
        logger.info("%d of %d registered cars carry no Typenschein and cannot be offered", len(cars) - len(offered), len(cars))
    if not offered:
        return IdentificationResult(
            kind=kind, match_method=match_method, outcome=IdentificationOutcome.NONE, observed=observed, notes=notes
        )
    return _picker_result(
        db, tenant_id=tenant_id, kind=kind, match_method=match_method, observed=observed,
        rows=offered, notes=notes, conflict_plate=conflict_plate,
    )


def _records_result(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    kind: IdentifierKind,
    match_method: ConfigurationMatchMethod,
    observed: ObservedIdentity,
    records: list[CachedPlateRecord],
    notes: list[IdentificationNote],
    conflict_plate: str | None,
) -> IdentificationResult:
    """A cached answer, read as the live one was (KAN-592, KAN-919): the
    variants a car's rows named are its candidates with no call; a car whose
    rows named none still stored continues at its Typenschein from the stored
    variants (`prefer_stored`), where several are the advisor's choice (best
    match offered), never the cache's guess."""

    return _registered_result(
        db, tenant_id=tenant_id, actor_id=actor_id, kind=kind, match_method=match_method, observed=observed,
        rows=[_cached_row(r) for r in records], notes=notes, conflict_plate=conflict_plate,
        prefer_stored=IdentificationNote.PLATE_CACHE_HIT in notes,
    )


def _cache_plate_answer(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    plate: str | None,
    vehicles: list[BuiltVehicleData],
    by_fz_key: dict[str, ModelVariant],
) -> None:
    """A plate answer fills the 30-day cache — whole or not at all: a record
    the account may not see whole cannot be stored (`_cacheable`), and an
    answer stored in part would later read as the complete truth about the
    plate (one car where there were two). A Stammnummer answer never fills
    it: it proves nothing about what else is registered on that plate, and
    would store a plate the advisor never typed (R-2)."""

    if plate is None:
        return
    records = [_cacheable(v, model_variant_id=_named_variant_id(v, by_fz_key)) for v in vehicles]
    if not records or any(r is None for r in records):
        logger.info("plate %s: answer not cached — %d of %d records incomplete", plate, sum(r is None for r in records), len(records))
        return
    plate_lookup_cache.store_records_for_plate(db, tenant_id=tenant_id, plate=plate, records=[r for r in records if r is not None])
    db.commit()


def _built_vehicles_result(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    kind: IdentifierKind,
    match_method: ConfigurationMatchMethod,
    observed: ObservedIdentity,
    vehicles: list[BuiltVehicleData],
    provider_code: str,
    plate: str | None,
) -> IdentificationResult:
    """A live Vehicle Build answer: the variants it carries are stored, a plate
    answer is cached, and the rows are read by car (`_registered_result`).
    `plate` is the plate the advisor typed (a plate lookup), None otherwise."""

    masters = [v.variant for v in vehicles if v.variant is not None]
    variants = _store_variants(  # in `masters` order
        db, tenant_id=tenant_id, actor_id=actor_id, provider_code=provider_code, masters=masters
    )
    by_fz_key = {master.fz_key: variant for master, variant in zip(masters, variants, strict=True)}
    _cache_plate_answer(db, tenant_id=tenant_id, plate=plate, vehicles=vehicles, by_fz_key=by_fz_key)
    return _registered_result(
        db, tenant_id=tenant_id, actor_id=actor_id, kind=kind, match_method=match_method, observed=observed,
        rows=[_live_row(v, model_variant_id=_named_variant_id(v, by_fz_key)) for v in vehicles],
        notes=[], conflict_plate=plate, prefer_stored=False,
    )


def _identify_plate(
    db: Session, *, tenant_id: uuid.UUID, actor_id: uuid.UUID | None, plate: str
) -> IdentificationResult:
    """Step 2 (ADR-114): the provider first, behind the 30-day cache; a cached
    answer makes no call and continues at its Typenschein (live)."""

    kind, method = IdentifierKind.KONTROLLSCHILD, ConfigurationMatchMethod.KONTROLLSCHILD
    observed = ObservedIdentity(licence_plate=plate)
    cached = plate_lookup_cache.cached_records_for_plate(db, tenant_id=tenant_id, plate=plate)
    if cached is not None:
        return _records_result(
            db, tenant_id=tenant_id, actor_id=actor_id, kind=kind, match_method=method, observed=observed,
            records=cached, notes=[IdentificationNote.PLATE_CACHE_HIT], conflict_plate=plate,
        )

    answer = _ask_provider(
        db, tenant_id=tenant_id, actor_id=actor_id, label=_PLATE_CALL_LABEL, purpose="identify_plate",
        call=lambda adapter: adapter.identify_by_plate(plate),
        not_entitled_note=IdentificationNote.PLATE_LOOKUP_NOT_ENTITLED,
        refused_note=IdentificationNote.PLATE_LOOKUP_REFUSED, failed_note=IdentificationNote.PLATE_LOOKUP_FAILED,
    )
    vehicles: list[BuiltVehicleData] = list(answer.value) if answer.answered else []
    if not vehicles:
        return IdentificationResult(
            kind=kind, match_method=method, outcome=IdentificationOutcome.NONE, observed=observed,
            notes=answer.notes or [IdentificationNote.PLATE_NOT_FOUND],
        )
    assert answer.provider_code is not None
    return _built_vehicles_result(
        db, tenant_id=tenant_id, actor_id=actor_id, kind=kind, match_method=method, observed=observed,
        vehicles=vehicles, provider_code=answer.provider_code, plate=plate,
    )


def _identify_stammnummer(
    db: Session, *, tenant_id: uuid.UUID, actor_id: uuid.UUID | None, stammnummer: str
) -> IdentificationResult:
    """Step 3: vehicle-mdm, then the live `vrn` lookup, then the plate-lookup
    cache as the fallback."""

    kind, method = IdentifierKind.STAMMNUMMER, ConfigurationMatchMethod.STAMMNUMMER
    observed = ObservedIdentity(stammnummer=stammnummer)
    found = match_vehicle(db, stammnummer=stammnummer)
    if found.vehicle is not None:
        return _existing_vehicle_result(
            db, tenant_id=tenant_id, vehicle=found.vehicle, kind=kind, match_method=method, observed=observed,
        )

    answer = _ask_provider(
        db, tenant_id=tenant_id, actor_id=actor_id, label=_STAMMNUMMER_CALL_LABEL, purpose="identify_stammnummer",
        call=lambda adapter: adapter.identify_by_vrn(stammnummer),
    )
    vehicles: list[BuiltVehicleData] = list(answer.value) if answer.answered else []
    if vehicles:
        assert answer.provider_code is not None
        # `plate=None`: a `vrn` answer proves nothing about what else is
        # registered on the car's plate, so it never fills the plate cache.
        return _built_vehicles_result(
            db, tenant_id=tenant_id, actor_id=actor_id, kind=kind, match_method=method, observed=observed,
            vehicles=vehicles, provider_code=answer.provider_code, plate=None,
        )

    cached = plate_lookup_cache.cached_records_for_stammnummer(db, tenant_id=tenant_id, stammnummer=stammnummer)
    if not cached:
        return IdentificationResult(
            kind=kind, match_method=method, outcome=IdentificationOutcome.NONE, observed=observed, notes=answer.notes
        )
    return _records_result(
        db, tenant_id=tenant_id, actor_id=actor_id, kind=kind, match_method=method, observed=observed,
        records=cached, notes=[*answer.notes, IdentificationNote.PLATE_CACHE_HIT], conflict_plate=None,
    )
