"""The vehicle list's ONE search box (WP-5 PR-9, FR-V-06/FR-V-16). The
string's own shape decides whether it resolves as an identifier or
filters the grid — never a second field, never a mode the user picks.
"""

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload, undefer

from app.core.config import get_settings
from app.core.list_query import ListQuery, run_list_query
from app.core.own_session import own_session
from app.core.validators import is_valid_vin, normalise_vin
from app.vehicle.models.catalogue import ModelGroup, ModelVariant
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.models.vehicle_mdm import VehicleIdentifierKind, VehicleMdm
from app.vehicle.schemas.vehicle_mdm import VehiclePickerCandidate
from app.vehicle.services.merge import resolve_merged_id
from app.vehicle.services.plate import resolve_plate
from app.vehicle.services.plate_read_guard import may_name_plate_holders

_VEHICLE_NUMBER_RE = re.compile(r"^F-\d{6}$", re.IGNORECASE)
_STAMMNUMMER_RE = re.compile(r"^\d{9}$")
# KAN-922: the Fahrzeugausweis prints the Stammnummer as «683.535.588»; the
# stored spelling is the nine digits alone.
_STAMMNUMMER_SEPARATORS_RE = re.compile(r"[.\s]")
# Swiss plate shape: 1-2 letters (canton) + space + digits. Deliberately
# loose — a false-positive here (`F-0001`, a VIN prefix like `VF1`) just
# means a plate-shaped filter string also gets tried as an identifier and
# comes back empty, and the caller falls through to the filter path
# (app.vehicle.api.vehicle_mdm.search_vehicles, KAN-82); a false negative
# would wrongly treat a real plate as a filter, which is the worse failure.
_PLATE_RE = re.compile(r"^([A-Z]{1,2})[\s-]?(\d{1,6})$", re.IGNORECASE)


@dataclass(frozen=True)
class SearchResolution:
    resolved: VehicleMdm | None
    picker_candidates: list[VehiclePickerCandidate]


@dataclass(frozen=True)
class IdentifierTargets:
    """KAN-922 — which of Vehicle's cars a search string names by an
    identifier another context does not hold itself: the records and the
    caller's configurations. Ids only — never a plate or any other value."""

    vehicle_ids: frozenset[uuid.UUID]
    configuration_ids: frozenset[uuid.UUID]


NO_TARGETS = IdentifierTargets(vehicle_ids=frozenset(), configuration_ids=frozenset())


def normalise_stammnummer(query: str) -> str | None:
    """The nine digits of a Stammnummer typed as stored (`683535588`) or as
    the Fahrzeugausweis prints it (`683.535.588`); None for anything else."""

    compact = _STAMMNUMMER_SEPARATORS_RE.sub("", query.strip())
    return compact if _STAMMNUMMER_RE.fullmatch(compact) else None


def identifier_targets(
    db: Session, query: str, *, actor_id: uuid.UUID, tenant_id: uuid.UUID, group_id: uuid.UUID
) -> IdentifierTargets:
    """KAN-922 — the cars a Stammnummer or a Kontrollschild names, for a
    search box of another context (Stock's grid and ⌘K's stock cars).

    - A Stammnummer: the vehicle-mdm record carrying it (vehicle identity is
      global) and the caller's Betrieb's configurations carrying it — a
      pipeline car has a configuration but no record yet (ADR-045).
    - A Kontrollschild: the cars it is current on in the caller's group's
      register (`resolve_plate`, ADR-039 as amended) — one, or a Wechselschild
      pair; the caller filters by them and so shows both, never guessing.
      Naming the car a plate is on is a plate read (ADR-085): each car is
      authorised, audited and counted against the actor's limit through the
      plate-read guard, on Vehicle's own session (its audit rows commit there,
      the caller's session is neither committed nor read from — ADR-047).
      Past the limit the plate names no car here.

    Anything else names no car here: an empty answer, so the caller's own
    text match decides alone.
    """

    q = query.strip()
    stammnummer = normalise_stammnummer(q)
    if stammnummer is not None:
        found = db.scalars(select(VehicleMdm.id).where(VehicleMdm.stammnummer == stammnummer)).all()
        # A merged duplicate may keep its Stammnummer; its stock cars moved to the survivor
        # (FR-V-12), so the survivor is named too.
        named = {*found, *(resolve_merged_id(db, vehicle_id) for vehicle_id in found)}
        configuration_ids = db.scalars(
            select(VehicleConfiguration.id).where(
                VehicleConfiguration.tenant_id == tenant_id, VehicleConfiguration.stammnummer == stammnummer
            )
        ).all()
        return IdentifierTargets(vehicle_ids=frozenset(named), configuration_ids=frozenset(configuration_ids))

    plate_match = _PLATE_RE.fullmatch(q)
    if plate_match:
        canton, number = plate_match.group(1).upper(), plate_match.group(2)
        rows = resolve_plate(db, group_id=group_id, plate=f"{canton} {number}", canton=canton)
        vehicle_ids = list(dict.fromkeys(r.vehicle_id for r in rows))
        if not vehicle_ids:
            return NO_TARGETS
        with own_session(db) as own:
            allowed = may_name_plate_holders(
                own, actor_id=actor_id, tenant_id=tenant_id, vehicle_ids=vehicle_ids, purpose="stock_search"
            )
        if not allowed:
            return NO_TARGETS
        return IdentifierTargets(vehicle_ids=frozenset(vehicle_ids), configuration_ids=frozenset())

    return NO_TARGETS


def resolve_identifier(db: Session, query: str, *, group_id: uuid.UUID) -> SearchResolution | None:
    """Returns None if `query` doesn't look like any identifier at all —
    the caller then falls through to an ordinary grid filter. Returns a
    SearchResolution (possibly with no hit at all, i.e. resolved=None and
    an empty picker) if it DOES look like one. A resolution with neither a
    hit nor a picker sends the caller down the filter path too (KAN-82):
    the shapes are loose, so "no identifier hit" is not "no vehicle".

    A plate resolves in the caller's group's register only (`group_id`,
    from the token; KAN-467, ADR-039 as amended).
    """

    q = query.strip()

    # KAN-360: the spelling every write stores (`NormalisedVin`, KAN-244) —
    # a VIN typed in lower case or pasted in groups is the same car.
    typed_vin = normalise_vin(q)
    if is_valid_vin(typed_vin):
        vehicle = db.scalar(
            select(VehicleMdm).where(VehicleMdm.vin == typed_vin, VehicleMdm.identifier_kind == VehicleIdentifierKind.VIN)
        )
        return SearchResolution(resolved=vehicle, picker_candidates=[])

    if _VEHICLE_NUMBER_RE.fullmatch(q):
        vehicle = db.scalar(select(VehicleMdm).where(VehicleMdm.vehicle_number == q.upper()))
        return SearchResolution(resolved=vehicle, picker_candidates=[])

    stammnummer = normalise_stammnummer(q)
    if stammnummer is not None:
        vehicle = db.scalar(select(VehicleMdm).where(VehicleMdm.stammnummer == stammnummer))
        return SearchResolution(resolved=vehicle, picker_candidates=[])

    plate_match = _PLATE_RE.fullmatch(q)
    if plate_match:
        canton, number = plate_match.group(1).upper(), plate_match.group(2)
        plate_str = f"{canton} {number}"
        rows = resolve_plate(db, group_id=group_id, plate=plate_str, canton=canton)
        if len(rows) == 1:
            vehicle = db.get(VehicleMdm, rows[0].vehicle_id)
            return SearchResolution(resolved=vehicle, picker_candidates=[])
        if len(rows) > 1:
            # Inside one group's register two current rows of a plate are a
            # Wechselschild pair (shared plate_group_id) — `record_plate`
            # refuses anything else (KAN-467). `is_conflict` stays on the
            # picker's shape and is true only for a pair that shares no
            # plate group, which the register can no longer hold.
            group_ids = {r.plate_group_id for r in rows if r.plate_group_id is not None}
            is_wechselschild = len(group_ids) == 1 and len(rows) == 2
            candidates = [_candidate(db, r, is_conflict=not is_wechselschild) for r in rows]
            return SearchResolution(resolved=None, picker_candidates=candidates)
        return SearchResolution(resolved=None, picker_candidates=[])

    return None


def _candidate(db: Session, row: VehiclePlate, *, is_conflict: bool) -> VehiclePickerCandidate:
    """A picker row: the plate's car by number and VIN, and — KAN-950 — its make and model."""

    vehicle = db.get(VehicleMdm, row.vehicle_id)
    return VehiclePickerCandidate(
        id=row.vehicle_id,
        vehicle_number=vehicle.vehicle_number if vehicle else "",
        vin=vehicle.vin if vehicle else "",
        plate=row.plate,
        plate_group_id=row.plate_group_id,
        is_conflict=is_conflict,
        make=vehicle.make if vehicle else None,
        model=vehicle.model if vehicle else None,
    )


def filter_vehicles(
    db: Session, *, text: str | None, query: ListQuery
) -> tuple[list[VehicleMdm], str | None, int, bool]:
    """The ordinary grid filter path — anything that didn't resolve as an
    identifier. `text` matches the vehicle's own VIN and vehicle number;
    filtering by brand/model/variant name is FR-V-01's catalogue search, a
    distinct surface from this list per the PRD's own module split, not
    folded in here.

    KAN-461 PR-3: `query` carries the grid's predicates and sort over the
    column registry (`services/vehicle_grid.py`), ANDed with `text`.

    Returns (page, next_cursor, total, total_is_estimate): sorted by the
    query's sort fields and counted before the page is cut.
    """

    stmt = select(VehicleMdm)
    if text:
        like = f"%{text}%"
        stmt = stmt.where(or_(VehicleMdm.vin.ilike(like), VehicleMdm.vehicle_number.ilike(like)))
    # KAN-949: each row names its make, model and variant — the catalogue chain is loaded with
    # the page, never lazily per row; so is the mileage cell (KAN-461 PR-3) and every worked-out
    # column the page sorts on, which the next page's cursor reads from the last row.
    worked_out = {VehicleMdm.grid_mileage} | {  # type: ignore[attr-defined]
        field.column for field in query.sort_fields if field.column.key.startswith("grid_")
    }
    stmt = stmt.options(
        joinedload(VehicleMdm.catalogue_variant).options(
            joinedload(ModelVariant.model_group).options(joinedload(ModelGroup.brand))
        ),
        *(undefer(getattr(VehicleMdm, column.key)) for column in worked_out),
    )
    # vehicle-mdm is global (a VIN is decoded manufacturer data, ADR-043): no tenant or
    # group owns a record, so the list's scope is the live records — a merged-away
    # duplicate is a tombstone, never a row (FR-V-12).
    return run_list_query(
        db,
        stmt,
        model=VehicleMdm,
        scope=[VehicleMdm.merged_into_vehicle_id.is_(None)],
        query=query,
        count_threshold=get_settings().count_exact_threshold,
    )
