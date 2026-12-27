"""The vehicle list's ONE search box (WP-5 PR-9, FR-V-06/FR-V-16). The
string's own shape decides whether it resolves as an identifier or
filters the grid — never a second field, never a mode the user picks.
"""

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload, with_expression

from app.core.config import get_settings
from app.core.list_query import ListQuery, run_list_query
from app.core.validators import is_valid_vin, normalise_vin
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.models.vehicle_mdm import VehicleIdentifierKind, VehicleMdm
from app.vehicle.schemas.vehicle_mdm import VehiclePickerCandidate
from app.vehicle.services.group_vehicle import KnownRows, known_vehicle_by_number
from app.vehicle.services.merge import resolve_merged_id
from app.vehicle.services.plate import resolve_plate

_VEHICLE_NUMBER_RE = re.compile(r"^F-\d{6}$", re.IGNORECASE)
_STAMMNUMMER_RE = re.compile(r"^\d{9}$")
# KAN-922: the Fahrzeugausweis prints the Stammnummer as «683.535.588»; the
# stored spelling is the nine digits alone.
_STAMMNUMMER_SEPARATORS_RE = re.compile(r"[.\s]")
# Swiss plate shape: 1-2 letters (canton) + digits, read after the
# separators are dropped (`_plate_parts`). Deliberately
# loose — a false-positive here (`F-0001`, a VIN prefix like `VF1`) just
# means a plate-shaped filter string also gets tried as an identifier and
# comes back empty, and the caller falls through to the filter path
# (app.vehicle.api.vehicle_mdm.search_vehicles, KAN-82); a false negative
# would wrongly treat a real plate as a filter, which is the worse failure.
_PLATE_RE = re.compile(r"^([A-Z]{1,2})(\d{1,6})$", re.IGNORECASE)
# KAN-1631: the separators the register's own spelling drops anywhere in a
# plate (`plate.normalise_kontrollschild`): «ZH 942 001», «zh-942.001» and
# «ZH942001» are one plate, as the desk types it or reads it out.
_PLATE_SEPARATORS_RE = re.compile(r"[\s.\-]")


def _plate_parts(q: str) -> tuple[str, str] | None:
    """(canton, number) of a plate-shaped query, whatever its separators;
    None for anything else."""

    match = _PLATE_RE.fullmatch(_PLATE_SEPARATORS_RE.sub("", q))
    return (match.group(1).upper(), match.group(2)) if match else None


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


def vin_targets(db: Session, vin: str, *, tenant_id: uuid.UUID) -> IdentifierTargets:
    """KAN-1263 — the cars a whole ISO VIN (already in the one spelling) names:
    the vehicle-mdm record carrying it (vehicle identity is global) with its
    merge survivor, and the caller's Betrieb's configurations carrying it — a
    pipeline car may hold its VIN on its configuration alone (ADR-045,
    ADR-116). Another Betrieb's configurations are never named. A chassis
    number that is no ISO VIN names nothing here: it is not unique across makes
    (KAN-535)."""

    if not is_valid_vin(vin):
        return NO_TARGETS
    found = db.scalars(
        select(VehicleMdm.id).where(VehicleMdm.vin == vin, VehicleMdm.identifier_kind == VehicleIdentifierKind.VIN)
    ).all()
    named = {*found, *(resolve_merged_id(db, vehicle_id) for vehicle_id in found)}
    configuration_ids = db.scalars(
        select(VehicleConfiguration.id).where(
            VehicleConfiguration.tenant_id == tenant_id, VehicleConfiguration.vin == vin
        )
    ).all()
    return IdentifierTargets(vehicle_ids=frozenset(named), configuration_ids=frozenset(configuration_ids))


def identifier_targets(db: Session, query: str, *, tenant_id: uuid.UUID, group_id: uuid.UUID) -> IdentifierTargets:
    """KAN-922 — the cars a whole VIN, a Stammnummer or a Kontrollschild names, for a
    search box of another context (Stock's grid and ⌘K's stock cars).

    - A whole VIN (KAN-1263), in any spelling `normalise_vin` reads: `vin_targets`.
    - A Stammnummer: the vehicle-mdm record carrying it (vehicle identity is
      global) and the caller's Betrieb's configurations carrying it — a
      pipeline car has a configuration but no record yet (ADR-045).
    - A Kontrollschild: the cars it is current on in the caller's group's
      register (`resolve_plate`, ADR-039 as amended) — one, or a Wechselschild
      pair; the caller filters by them and so shows both, never guessing.
      A plain read on the caller's session, neither limited nor audited
      (KAN-1129, superseding ADR-085).

    Anything else names no car here: an empty answer, so the caller's own
    text match decides alone.
    """

    q = query.strip()
    typed_vin = normalise_vin(q)
    if is_valid_vin(typed_vin):
        return vin_targets(db, typed_vin, tenant_id=tenant_id)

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

    plate_parts = _plate_parts(q)
    if plate_parts:
        canton, number = plate_parts
        rows = resolve_plate(db, group_id=group_id, plate=f"{canton} {number}", canton=canton)
        return IdentifierTargets(vehicle_ids=frozenset(r.vehicle_id for r in rows), configuration_ids=frozenset())

    return NO_TARGETS


def resolve_identifier(db: Session, query: str, *, group_id: uuid.UUID) -> SearchResolution | None:
    """Returns None if `query` doesn't look like any identifier at all —
    the caller then falls through to an ordinary grid filter. Returns a
    SearchResolution (possibly with no hit at all, i.e. resolved=None and
    an empty picker) if it DOES look like one. A resolution with neither a
    hit nor a picker sends the caller down the filter path too (KAN-82):
    the shapes are loose, so "no identifier hit" is not "no vehicle".

    A plate resolves in the caller's group's register only (`group_id`,
    from the token; KAN-467, ADR-039 as amended), and a whole vehicle number
    only for a car that group knows (KAN-1672): another car's answers like a
    number that does not exist. A whole VIN and a Stammnummer name any car.
    `/vehicle-mdm/lookup` holds the same rules (ADR-043 as amended, FR-V-14).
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
        vehicle = known_vehicle_by_number(db, q.upper(), group_id=group_id)
        return SearchResolution(resolved=vehicle, picker_candidates=[])

    stammnummer = normalise_stammnummer(q)
    if stammnummer is not None:
        vehicle = db.scalar(select(VehicleMdm).where(VehicleMdm.stammnummer == stammnummer))
        return SearchResolution(resolved=vehicle, picker_candidates=[])

    plate_parts = _plate_parts(q)
    if plate_parts:
        canton, number = plate_parts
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


def _variants_named(like: str):
    """KAN-950: the catalogue variants whose make or model matches `like` — the names
    `VehicleMdm.make`/`.model` show. Uncorrelated, so Postgres reads the catalogue once per
    search (a hashed subplan), never once per car."""

    return (
        select(ModelVariant.id)
        .join(ModelGroup, ModelGroup.id == ModelVariant.model_group_id)
        .join(Brand, Brand.id == ModelGroup.brand_id)
        .where(or_(Brand.display_name.ilike(like), ModelGroup.name.ilike(like)))
    )


def filter_vehicles(
    db: Session, *, text: str | None, query: ListQuery, known: KnownRows
) -> tuple[list[VehicleMdm], str | None, int, bool]:
    """The ordinary grid filter path — anything that didn't resolve as an
    identifier. `text` matches the vehicle's own VIN and vehicle number,
    and — since every row names its car (KAN-949) — the make and model of
    its catalogue match (KAN-950: «Kia», «golf» find the car in «Neuer
    Auftrag» and on the Vehicles screen). Browsing the catalogue itself
    stays FR-V-01's surface; this matches only records the catalogue named.

    KAN-461 PR-3: `query` carries the grid's predicates and sort over the
    column registry (`services/vehicle_grid.py`), ANDed with `text`.

    KAN-1339: only the cars the caller's dealer group knows, whatever `text`
    and the predicates say. KAN-1112: `known` (`group_vehicle.known_rows`)
    is that group's list rows, which the query sorts and filters on; the
    registry was bound to the same ones (`vehicle_grid.vehicle_columns`).

    Returns (page, next_cursor, total, total_is_estimate): sorted by the
    query's sort fields and counted before the page is cut.
    """

    rows = known.rows
    stmt = select(VehicleMdm).join(rows, rows.vehicle_id == VehicleMdm.id)
    # The same cars by their id alone (`run_list_query`), on the group's rows without the join.
    is_merged_away = exists().where(
        VehicleMdm.id == rows.vehicle_id, VehicleMdm.merged_into_vehicle_id.is_not(None)
    )
    keys = select(rows.vehicle_id).where(*known.scope, ~is_merged_away)
    if text:
        like = f"%{text}%"
        # `lower() LIKE`, which reads a row in half the time of ILIKE (KAN-1112).
        matches = [func.lower(value).like(func.lower(like)) for value in (rows.vin, rows.vehicle_number)]
        # Asked only when a name has the text: Postgres expects half the cars to match a set of variants
        # it cannot see, and reads the list for part of a number accordingly.
        named = _variants_named(like)
        if db.scalar(select(named.exists())):
            matches.append(rows.catalogue_variant_id.in_(named))
        stmt, keys = stmt.where(or_(*matches)), keys.where(or_(*matches))
    # The mileage and plate cells, and every worked-out value the page sorts on, which the next
    # page's cursor reads from the last row (KAN-461 PR-3), come from the row the car was ordered by.
    carried = {"grid_mileage", "grid_plate"} | {
        field.column.key for field in query.sort_fields if field.column.key.startswith("grid_")
    }
    stmt = stmt.options(
        # KAN-949: each row names its make, model and variant. A second read for the page's cars, never
        # a join the whole list goes through before it is cut (KAN-1112), nor one read per row.
        selectinload(VehicleMdm.catalogue_variant).options(
            joinedload(ModelVariant.model_group).options(joinedload(ModelGroup.brand))
        ),
        *(with_expression(getattr(VehicleMdm, key), getattr(rows, key)) for key in sorted(carried)),
    )
    # No tenant or group owns a vehicle-mdm record, and any dealer may look one up by its VIN (ADR-043);
    # listing them is another matter (KAN-1339, ADR-043 as amended): the list holds the cars the
    # caller's group has dealt with, never the platform's. And only live records — a
    # merged-away duplicate is a tombstone, never a row (FR-V-12).
    return run_list_query(
        db,
        stmt,
        model=VehicleMdm,
        scope=[*known.scope, VehicleMdm.merged_into_vehicle_id.is_(None)],
        query=query,
        count_threshold=get_settings().count_exact_threshold,
        keys=keys,
        searched=bool(text),
    )
