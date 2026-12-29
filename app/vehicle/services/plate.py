"""Plate service layer (WP-5 PR-4; the write paths since KAN-467).

Every lookup here is TARGETED — takes an exact plate + canton and returns
at most the rows that match — never a list/browse/paginate-all-plates
function. That is not a convention to remember; it is the only shape this
module offers (see tests/architecture/test_plate_lookup_is_not_enumerable.py).

KAN-467 (ADR-039 as amended, Anto 2026-10-31): the register is the DEALER
GROUP's. Every read and write names the caller's `group_id` (from the
token) — another group's plate-to-car link is
never read, matched or moved. Inside the group a Kontrollschild is current on
one car at a time, or on the two cars of a Wechselschild: `record_plate`
refuses a plate that is current on another car of the group and names that
car (409 `plate_current_on_other_vehicle`), and records it once the caller
confirms the move (`move_from`, each other assignment at the version the
refusal showed — it ends the day before the new one starts; rows are never
deleted) or forms the Wechselschild (`wechselschild_with`, likewise).

Audit rows of a write carry the plate with its canton, beside the validity and
the plate group (Anto, 2026-12-24, KAN-1169): a plate is no restricted
information (ADR-361), and the row says by itself which plate was changed, on
which car, by whom. The log is append-only, so a plate written there stays as
long as the log is kept; rows written before the ruling carry none and stay as
they are.

Every write states its fact in the same transaction (KAN-942, ADR-441):
`vehicle.vehicle_plate.recorded` and `vehicle.vehicle_plate.ended`, naming the car and the
group, never the plate value — a consumer (the workshop names its cars by their plate) reads
the plate through `vehicle.public.current_plates`.

Nothing here commits: the route does, so a refusal leaves nothing behind.
"""

import datetime as dt
import hashlib
import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, Date, case, func, or_, select, text
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.sql.visitors import InternalTraversal

from app.core.audit import record_audit_event
from app.core.concurrency import check_version
from app.core.config import get_settings
from app.core.constants import CANTON_CODES
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.export import ExportedTable, ExportScope, table_of
from app.core.outbox import OutboxEvent, publish
from app.core.uuid7 import uuid7
from app.vehicle.models.plate import PlateSource, VehiclePlate
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services import group_vehicle, list_values  # the modules: both need this one's plate rules

PLATE_ENTITY_TYPE = "vehicle_plate"
ACTION_PLATE_RECORDED = "plate_recorded"
ACTION_PLATE_ENDED = "plate_ended"
ACTION_PLATE_VEHICLE_CORRECTED = "plate_vehicle_corrected"
ACTION_PLATE_GROUPED = "plate_wechselschild_formed"
ACTION_PLATE_VOIDED = "plate_voided"
PLATE_RECORDED_EVENT = "vehicle.vehicle_plate.recorded"
PLATE_ENDED_EVENT = "vehicle.vehicle_plate.ended"


def _clock() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def swiss_today() -> dt.date:
    """The calendar day in Switzerland (`session_timezone`) — the day a plate
    is "current" on. Never the UTC day, which is still yesterday between
    midnight and 01:00/02:00 Swiss time: a plate recorded from today would
    not be found until then."""

    return _clock().astimezone(ZoneInfo(get_settings().session_timezone)).date()


@dataclass(frozen=True)
class PlateVersionRef:
    """One other car's assignment the user answered about, at the version the
    refusal showed — the move's and the Wechselschild's If-Match."""

    plate_id: uuid.UUID
    version: int


# A Kontrollschild's number: one to six digits, no leading zero.
_PLATE_NUMBER_RE = re.compile(r"^[1-9]\d{0,5}$")


def normalise_kontrollschild(*, canton: str, plate: str) -> tuple[str, str]:
    """(canton, plate) in the one spelling the register stores: the canton
    code upper-cased, the plate as «ZH 123456» — what the search box's
    plate rung resolves (`services/search.py`). The plate may be typed with
    or without its canton prefix, with spaces, dots or dashes. 422
    `plate_canton_invalid` / `plate_invalid` otherwise."""

    code = canton.strip().upper()
    if code not in CANTON_CODES:
        raise UnprocessableEntityError(
            f"'{canton}' is not a Swiss canton code.", details={"reason": "plate_canton_invalid"}
        )
    compact = re.sub(r"[\s.\-]", "", plate.upper())
    compact = compact.removeprefix(code)
    if not _PLATE_NUMBER_RE.fullmatch(compact):
        raise UnprocessableEntityError(
            "A Kontrollschild is the canton and one to six digits.", details={"reason": "plate_invalid"}
        )
    return code, f"{code} {compact}"


def _try_normalise(*, canton: str, plate: str) -> tuple[str, str] | None:
    try:
        return normalise_kontrollschild(canton=canton, plate=plate)
    except UnprocessableEntityError:
        return None


def was_valid(row: VehiclePlate) -> bool:
    """False for a voided assignment (`void_assignment`): it was never true and covers no day. Every reader
    of the register leaves those out; `WAS_VALID` is the same in SQL."""

    return row.valid_to is None or row.valid_to >= row.valid_from


WAS_VALID = or_(VehiclePlate.valid_to.is_(None), VehiclePlate.valid_to >= VehiclePlate.valid_from)


def overlaps(row: VehiclePlate, *, valid_from: dt.date, valid_to: dt.date | None) -> bool:
    if not was_valid(row):
        return False
    starts_before_new_ends = valid_to is None or row.valid_from <= valid_to
    ends_after_new_starts = row.valid_to is None or row.valid_to >= valid_from
    return starts_before_new_ends and ends_after_new_starts


def lock_plate(db: Session, *, group_id: uuid.UUID, plate: str, canton: str) -> None:
    """Serialises writers of one plate in one group (pg_advisory_xact_lock,
    released at commit), so two concurrent recordings cannot both see the
    plate free. SQLite (the fast lane, ADR-011) serialises writers itself."""

    if db.get_bind().dialect.name != "postgresql":
        return
    digest = hashlib.sha256(f"vehicle_plate:{group_id}:{canton}:{plate}".encode()).digest()
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": int.from_bytes(digest[:8], "big", signed=True)})


def lock_for_merge(db: Session, *, duplicate_id: uuid.UUID, survivor_id: uuid.UUID) -> None:
    """The locks of a merge (FR-V-12), in the order every writer of a plate takes them (KAN-1664): the
    lock of each plate the duplicate has an assignment of, in every group's register and ended ones too,
    since the merge moves them all; then the two cars. The cars first would end in a deadlock with a
    recording that holds the plate and wants the car. Nobody else takes several plates, and a merge takes
    them in one order, so two merges do not cross either.

    A plate recorded on the duplicate while this waited has a lock this does not hold. Once the cars are
    held nobody can add one, so the plates are read again there; if one is new, everything taken is given
    back (the savepoint's locks go with it) and taken again."""

    of_the_duplicate = (
        select(VehiclePlate.group_id, VehiclePlate.canton, VehiclePlate.plate)
        .where(VehiclePlate.vehicle_id == duplicate_id)
        .distinct()
    )
    while True:
        attempt = db.begin_nested()
        locked = {tuple(row) for row in db.execute(of_the_duplicate)}
        for group_id, canton, plate in sorted(locked):
            lock_plate(db, group_id=group_id, plate=plate, canton=canton)
        list_values.lock_cars(db, [duplicate_id, survivor_id])
        if {tuple(row) for row in db.execute(of_the_duplicate)} <= locked:
            attempt.commit()
            return
        attempt.rollback()


def lock_for_replacement(
    db: Session,
    *,
    group_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    replaced: VehiclePlate | None,
    plate: tuple[str, str] | None,
) -> None:
    """The locks of a correction (KAN-1379), which holds two plates: the one it takes back and the one it
    records, `plate` as (canton, plate). Both plates' locks in the order a merge takes them, then every car
    either is on, in one go. Taking the first plate back and then calling `record_plate` would take a car
    before a plate and could wait for a merge that waits for it. `replaced` is read again under its lock."""

    plates: set[tuple[uuid.UUID, str, str]] = set()
    if replaced is not None:
        plates |= {(replaced.group_id, replaced.canton, replaced.plate)}
    if plate is not None:
        plates |= {(group_id, *normalise_kontrollschild(canton=plate[0], plate=plate[1]))}
    for register, canton, number in sorted(plates):
        lock_plate(db, group_id=register, plate=number, canton=canton)
    cars = {vehicle_id}
    for register, canton, number in plates:
        cars |= set(
            db.scalars(
                select(VehiclePlate.vehicle_id).where(
                    VehiclePlate.group_id == register, VehiclePlate.plate == number, VehiclePlate.canton == canton
                )
            )
        )
    list_values.lock_cars(db, cars)
    if replaced is not None:
        db.refresh(replaced)


def _audit_after(row: VehiclePlate) -> dict[str, object]:
    return {
        "plate": row.plate,
        "canton": row.canton,
        "vehicleId": str(row.vehicle_id),
        "validFrom": row.valid_from.isoformat(),
        "validTo": row.valid_to.isoformat() if row.valid_to else None,
        "isInterchangeable": row.is_interchangeable,
        "plateGroupId": str(row.plate_group_id) if row.plate_group_id else None,
    }


def _publish_fact(
    db: Session, row: VehiclePlate, event_type: str, *, tenant_id: uuid.UUID, vehicle_id: uuid.UUID | None = None
) -> None:
    """An assignment began or ended (KAN-942): which car of which group, and its validity — never
    the plate value (it is in the audit row, KAN-1169). `vehicle_id`: the car the assignment has just left
    (KAN-1630), else the one it names. In the caller's transaction (rule 4)."""

    publish(
        db,
        OutboxEvent(
            event_type=event_type,
            tenant_id=tenant_id,
            producer="vehicle",
            aggregate_type=PLATE_ENTITY_TYPE,
            aggregate_id=row.id,
            payload={
                "plateId": str(row.id),
                "vehicleId": str(vehicle_id or row.vehicle_id),
                "groupId": str(row.group_id),
                "validFrom": row.valid_from.isoformat(),
                "validTo": row.valid_to.isoformat() if row.valid_to else None,
                "source": row.source.value,
            },
        ),
    )


def _holder_details(db: Session, rows: Sequence[VehiclePlate]) -> list[dict[str, object]]:
    """The other cars of the group a plate is current on — the user's own
    group's register, so every one of them may be named (Anto, 2026-10-31)."""

    details: list[dict[str, object]] = []
    for row in rows:
        vehicle = db.get(VehicleMdm, row.vehicle_id)
        details.append(
            {
                "plateId": str(row.id),
                "vehicleId": str(row.vehicle_id),
                "vehicleNumber": vehicle.vehicle_number if vehicle else None,
                "vin": vehicle.vin if vehicle else None,
                "validFrom": row.valid_from.isoformat(),
                "isInterchangeable": row.is_interchangeable,
                "version": row.version,
            }
        )
    return details


def _refuse_unanswered_move(
    db: Session, *, holders: Sequence[VehiclePlate], move_from: Sequence[PlateVersionRef], valid_from: dt.date
) -> dt.date:
    """The move's rules, before anything is written: the caller answered
    exactly about the cars the plate is current on (409
    `plate_current_on_other_vehicle`, naming them), each at the version it
    was shown (a stale one is the If-Match 409), and none of their
    assignments starts on or after the new one (409
    `plate_move_before_start`). Returns the day the moved assignments end."""

    answered = {ref.plate_id: ref.version for ref in move_from}
    if {h.id for h in holders} != set(answered):
        raise ConflictError(
            "This plate is current on another vehicle; confirm the move or form a Wechselschild.",
            details={"reason": "plate_current_on_other_vehicle", "holders": _holder_details(db, holders)},
        )
    ends_on = valid_from - dt.timedelta(days=1)
    for holder in holders:
        check_version(holder.version, answered[holder.id], entity_name="Plate assignment")
        if ends_on < holder.valid_from:
            raise ConflictError(
                "The other vehicle's assignment starts on or after this one; it cannot be moved from.",
                details={"reason": "plate_move_before_start", "holders": _holder_details(db, [holder])},
            )
    return ends_on


def _wechselschild_partner(
    db: Session, *, holders: Sequence[VehiclePlate], wechselschild_with: PlateVersionRef
) -> VehiclePlate:
    """The one other car's assignment a Wechselschild is formed with, at the version it was shown."""

    partner = next((h for h in holders if h.id == wechselschild_with.plate_id), None)
    if partner is None:
        # Not the car the refusal named: say nothing about who holds the
        # plate (a guessed id must never become a plate lookup).
        raise ConflictError(
            "A Wechselschild joins this vehicle to the other vehicle the plate is current on.",
            details={"reason": "plate_wechselschild_not_possible"},
        )
    if len(holders) != 1:
        # A Wechselschild is one plate on two cars: the plate is already
        # on two.
        raise ConflictError(
            "A Wechselschild joins this vehicle to the one other vehicle the plate is current on.",
            details={"reason": "plate_wechselschild_not_possible", "holders": _holder_details(db, holders)},
        )
    check_version(partner.version, wechselschild_with.version, entity_name="Plate assignment")
    return partner


def _refuse_move_and_wechselschild(
    *, move_from: Sequence[PlateVersionRef], wechselschild_with: PlateVersionRef | None
) -> None:
    if move_from and wechselschild_with is not None:
        raise UnprocessableEntityError(
            "A plate either moves or forms a Wechselschild, not both.",
            details={"reason": "plate_move_and_wechselschild"},
        )


@dataclass(frozen=True)
class PlateRecordingCheck:
    """What `check_plate_recording` found: the plate in the register's one
    spelling, and whether this car already carries it over that validity
    (then a recording would add nothing)."""

    canton: str
    plate: str
    already_on_vehicle: bool


def check_plate_recording(
    db: Session,
    *,
    vehicle_id: uuid.UUID | None,
    group_id: uuid.UUID,
    plate: str,
    canton: str,
    valid_from: dt.date,
    valid_to: dt.date | None = None,
    move_from: Sequence[PlateVersionRef] = (),
    wechselschild_with: PlateVersionRef | None = None,
    replaces_from: dt.date | None = None,
) -> PlateRecordingCheck:
    """KAN-523 — `record_plate`'s refusals, asked before a caller commits to
    a recording it will only make later (Sales' «Rechnung anfordern»: the
    plate is recorded by the vehicle consumer of
    `sales.contract.invoice_requested`). Reads only: the same spelling (422),
    and for a plate current on another car of the group the same 409
    `plate_current_on_other_vehicle` naming it until `move_from` answers
    for exactly those cars at their versions. A plate this car already
    carries over the validity is no refusal here — the recording would be a
    no-op, as a second invoice request for the same car is. Sales names no
    Wechselschild (a car handed over leaves with its own plate); the workshop
    may, and asks before the car has a record (`vehicle_id` None, KAN-942).
    `replaces_from`: the first day of this car's own assignment the recording takes back (KAN-1379); it
    is not in the way, and another car the plate was on in the days gained is asked about."""

    _refuse_move_and_wechselschild(move_from=move_from, wechselschild_with=wechselschild_with)
    canton, plate = normalise_kontrollschild(canton=canton, plate=plate)
    rows = db.scalars(
        select(VehiclePlate).where(
            VehiclePlate.group_id == group_id, VehiclePlate.plate == plate, VehiclePlate.canton == canton
        )
    ).all()
    overlapping = [
        r for r in rows
        if overlaps(r, valid_from=valid_from, valid_to=valid_to)
        and not (r.vehicle_id == vehicle_id and r.valid_from == replaces_from)
    ]
    if any(r.vehicle_id == vehicle_id for r in overlapping):
        return PlateRecordingCheck(canton=canton, plate=plate, already_on_vehicle=True)
    holders = sorted((r for r in overlapping if r.vehicle_id != vehicle_id), key=lambda r: r.valid_from)
    if wechselschild_with is not None:
        _wechselschild_partner(db, holders=holders, wechselschild_with=wechselschild_with)
    elif holders:
        _refuse_unanswered_move(db, holders=holders, move_from=move_from, valid_from=valid_from)
    return PlateRecordingCheck(canton=canton, plate=plate, already_on_vehicle=False)


def record_plate(
    db: Session,
    *,
    vehicle_id: uuid.UUID,
    group_id: uuid.UUID,
    recording_tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    plate: str,
    canton: str,
    valid_from: dt.date,
    valid_to: dt.date | None = None,
    move_from: Sequence[PlateVersionRef] = (),
    wechselschild_with: PlateVersionRef | None = None,
    source: PlateSource = PlateSource.REGISTER,
) -> VehiclePlate:
    """Records a Kontrollschild on a vehicle in the group's register.

    The plate may not be current on another car of the group over the new
    assignment's validity, unless the caller confirms one of the two ways
    out the refusal offers:

    - `move_from` names exactly the assignments the 409 listed, each at the
      version it showed: each ends the day before `valid_from` (ADR-039's
      "the plate moves");
    - `wechselschild_with` names the one other car's assignment at its
      version: the two form a Wechselschild (one plate group, at most two).

    The refusals name the group's other cars (`details.holders`), plainly:
    a plate is no restricted information (KAN-1129, superseding ADR-085).
    """

    canton, plate = normalise_kontrollschild(canton=canton, plate=plate)
    if valid_to is not None and valid_to < valid_from:
        raise UnprocessableEntityError(
            "An assignment cannot end before it starts.", details={"reason": "plate_validity_invalid"}
        )
    _refuse_move_and_wechselschild(move_from=move_from, wechselschild_with=wechselschild_with)
    lock_plate(db, group_id=group_id, plate=plate, canton=canton)

    rows = db.scalars(
        select(VehiclePlate).where(
            VehiclePlate.group_id == group_id, VehiclePlate.plate == plate, VehiclePlate.canton == canton
        )
    ).all()
    overlapping = [r for r in rows if overlaps(r, valid_from=valid_from, valid_to=valid_to)]
    if any(r.vehicle_id == vehicle_id for r in overlapping):
        raise ConflictError(
            "This plate is already recorded on this vehicle for that period.",
            details={"reason": "plate_already_on_vehicle"},
        )
    holders = sorted((r for r in overlapping if r.vehicle_id != vehicle_id), key=lambda r: r.valid_from)
    cars = [vehicle_id, *(holder.vehicle_id for holder in holders)]
    list_values.lock_cars(db, cars)  # KAN-1112: before the assignments below are written, as a merge does

    row = VehiclePlate(
        vehicle_id=vehicle_id,
        group_id=group_id,
        plate=plate,
        canton=canton,
        valid_from=valid_from,
        valid_to=valid_to,
        is_interchangeable=False,
        plate_group_id=None,
        recording_tenant_id=recording_tenant_id,
        source=source,
    )

    if wechselschild_with is not None:
        partner = _wechselschild_partner(db, holders=holders, wechselschild_with=wechselschild_with)
        before = _audit_after(partner)
        partner.plate_group_id = partner.plate_group_id or uuid7()
        partner.is_interchangeable = True
        partner.version += 1
        record_audit_event(
            db, entity_type=PLATE_ENTITY_TYPE, entity_id=partner.id, tenant_id=recording_tenant_id,
            action=ACTION_PLATE_GROUPED, actor_id=actor_id, before=before, after=_audit_after(partner),
        )
        row.plate_group_id = partner.plate_group_id
        row.is_interchangeable = True
    elif holders:
        ends_on = _refuse_unanswered_move(db, holders=holders, move_from=move_from, valid_from=valid_from)
        for holder in holders:
            before = _audit_after(holder)
            holder.valid_to = ends_on
            holder.version += 1
            record_audit_event(
                db, entity_type=PLATE_ENTITY_TYPE, entity_id=holder.id, tenant_id=recording_tenant_id,
                action=ACTION_PLATE_ENDED, actor_id=actor_id, before=before, after=_audit_after(holder),
                reason=f"moved to vehicle {vehicle_id}",
            )
            _publish_fact(db, holder, PLATE_ENDED_EVENT, tenant_id=recording_tenant_id)

    db.add(row)
    db.flush()
    record_audit_event(
        db, entity_type=PLATE_ENTITY_TYPE, entity_id=row.id, tenant_id=recording_tenant_id,
        action=ACTION_PLATE_RECORDED, actor_id=actor_id, after=_audit_after(row),
    )
    group_vehicle.note_group_knows(db, group_id=group_id, vehicle_id=vehicle_id)  # KAN-1339: its own register names the car
    list_values.refresh_list_rows(db, cars)  # KAN-1112: the car's plate, and each one it was moved from
    _publish_fact(db, row, PLATE_RECORDED_EVENT, tenant_id=recording_tenant_id)
    return row


def get_vehicle_plate_or_404(
    db: Session, *, vehicle_id: uuid.UUID, plate_id: uuid.UUID, group_id: uuid.UUID
) -> VehiclePlate:
    """One assignment of a known vehicle in the caller's group's register —
    404 for another group's row, as for one that does not exist."""

    row = db.get(VehiclePlate, plate_id)
    if row is None or row.vehicle_id != vehicle_id or row.group_id != group_id:
        raise NotFoundError(f"Plate assignment {plate_id} was not found.")
    return row


def assignments_named(db: Session, *, group_id: uuid.UUID, plate_ids: Sequence[uuid.UUID]) -> list[VehiclePlate]:
    """The assignments a user answered about (KAN-942), by their own ids in the caller's group's
    register, each once; 404 for one of another group, as for one that does not exist."""

    rows = [db.get(VehiclePlate, plate_id) for plate_id in dict.fromkeys(plate_ids)]
    found = [row for row in rows if row is not None and row.group_id == group_id]
    if len(found) != len(rows):
        raise NotFoundError("The plate assignment was not found.")
    return found


def end_plate(
    db: Session,
    *,
    row: VehiclePlate,
    valid_to: dt.date,
    expected_version: int,
    actor_id: uuid.UUID | None,
    tenant_id: uuid.UUID,
    reason: str | None = None,
) -> VehiclePlate:
    """Ends an assignment on `valid_to` (FR-V-16 «beenden»); the row stays.
    A Wechselschild partner keeps its own assignment. Under the plate's lock,
    re-read: a move of the same plate committing meanwhile is seen here, and
    the version check below refuses the stale «beenden»."""

    lock_plate(db, group_id=row.group_id, plate=row.plate, canton=row.canton)
    db.refresh(row)
    check_version(row.version, expected_version, entity_name="Plate assignment")
    if valid_to < row.valid_from:
        raise UnprocessableEntityError(
            "An assignment cannot end before it starts.", details={"reason": "plate_validity_invalid"}
        )
    if row.valid_to is not None and row.valid_to <= valid_to:
        raise ConflictError("This assignment has already ended.", details={"reason": "plate_already_ended"})
    list_values.lock_cars(db, [row.vehicle_id])  # KAN-1112: before the assignment is written, as a merge does
    before = _audit_after(row)
    row.valid_to = valid_to
    row.version += 1
    record_audit_event(
        db, entity_type=PLATE_ENTITY_TYPE, entity_id=row.id, tenant_id=tenant_id,
        action=ACTION_PLATE_ENDED, actor_id=actor_id, before=before, after=_audit_after(row), reason=reason,
    )
    _publish_fact(db, row, PLATE_ENDED_EVENT, tenant_id=tenant_id)
    db.flush()
    list_values.refresh_list_rows(db, [row.vehicle_id])  # KAN-1112
    return row


def sale_assignment_from(
    db: Session,
    *,
    group_id: uuid.UUID,
    recording_tenant_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    plate: str,
    canton: str,
    valid_from: dt.date,
    recorded_since: dt.datetime,
) -> VehiclePlate | None:
    """The assignment of a known car a sale of this Betrieb recorded before contracts remembered theirs
    (KAN-1379): this plate, from this day, recorded at `recorded_since` or later; None when there is
    none, or when it was voided."""

    rows = db.scalars(
        select(VehiclePlate)
        .where(
            VehiclePlate.group_id == group_id,
            VehiclePlate.vehicle_id == vehicle_id,
            VehiclePlate.plate == plate,
            VehiclePlate.canton == canton,
            VehiclePlate.valid_from == valid_from,
            VehiclePlate.recording_tenant_id == recording_tenant_id,
            VehiclePlate.source == PlateSource.REGISTER,
            VehiclePlate.created_at >= recorded_since,
            WAS_VALID,
        )
        .order_by(VehiclePlate.id.desc())
        .limit(1)
    )
    return rows.one_or_none()


def locked_assignment(db: Session, plate_id: uuid.UUID) -> VehiclePlate | None:
    """One assignment by its own id, never by a plate, under its plate's lock and read again there."""

    row = db.get(VehiclePlate, plate_id)
    if row is not None:
        lock_plate(db, group_id=row.group_id, plate=row.plate, canton=row.canton)
        db.refresh(row)
    return row


def correct_assignment(
    db: Session,
    row: VehiclePlate,
    *,
    vehicle_id: uuid.UUID,
    valid_to: dt.date | None,
    actor_id: uuid.UUID | None,
    tenant_id: uuid.UUID,
    reason: str,
    action: str = ACTION_PLATE_VEHICLE_CORRECTED,
) -> None:
    """An assignment recorded with a wrong VIN (KAN-1630) is `vehicle_id`'s, or ends on `valid_to`.
    Under the plate's lock (`locked_assignment`); `corrected_plate.py` decides which and when."""

    before, left = _audit_after(row), row.vehicle_id
    list_values.lock_cars(db, [left, vehicle_id])  # KAN-1112: before the assignment is written, as a merge does
    row.vehicle_id, row.valid_to = vehicle_id, valid_to
    row.version += 1
    db.flush()
    list_values.refresh_list_rows(db, [left, vehicle_id])  # KAN-1112
    record_audit_event(
        db, entity_type=PLATE_ENTITY_TYPE, entity_id=row.id, tenant_id=tenant_id,
        action=action, actor_id=actor_id, before=before, after=_audit_after(row), reason=reason,
    )
    # A fact per car whose plate this changed: consumers read the car's plate again from here.
    if left != vehicle_id:
        _publish_fact(db, row, PLATE_ENDED_EVENT, tenant_id=tenant_id, vehicle_id=left)
        _publish_fact(db, row, PLATE_RECORDED_EVENT, tenant_id=tenant_id)
    else:
        _publish_fact(db, row, PLATE_RECORDED_EVENT if valid_to is None else PLATE_ENDED_EVENT, tenant_id=tenant_id)


def void_assignment(
    db: Session, row: VehiclePlate, *, actor_id: uuid.UUID | None, tenant_id: uuid.UUID, reason: str
) -> None:
    """The assignment was typed wrong and never true (KAN-1379): its last day is the one before its first,
    so it covers no day and no lookup finds it, while the row and its change log stay. Ending it instead
    would leave the wrong plate on the car until midnight. Under `lock_for_replacement`."""

    correct_assignment(
        db, row, vehicle_id=row.vehicle_id, valid_to=row.valid_from - dt.timedelta(days=1),
        actor_id=actor_id, tenant_id=tenant_id, reason=reason, action=ACTION_PLATE_VOIDED,
    )


def resolve_plate(
    db: Session,
    *,
    group_id: uuid.UUID,
    plate: str,
    canton: str,
    as_of: dt.date | None = None,
    include_historical: bool = False,
) -> list[VehiclePlate]:
    """Targeted resolve in one group's register — the ONLY way to reach
    vehicle_plate rows by plate. Default is "valid today"; include_historical
    is an explicit, separate opt-in, never the default (FR-V-06). Returns 0,
    1, or 2 rows (a Wechselschild pair); a value that is no Kontrollschild
    finds nothing. A voided assignment (KAN-1379) was never true and is no history either.
    """

    normalised = _try_normalise(canton=canton, plate=plate)
    if normalised is None:
        return []
    canton, plate = normalised
    as_of = as_of or swiss_today()
    stmt = select(VehiclePlate).where(
        VehiclePlate.group_id == group_id,
        VehiclePlate.plate == plate,
        VehiclePlate.canton == canton,
        WAS_VALID,
    )
    if not include_historical:
        stmt = stmt.where(
            VehiclePlate.valid_from <= as_of,
            or_(VehiclePlate.valid_to.is_(None), VehiclePlate.valid_to >= as_of),
        )
    return list(db.scalars(stmt).all())


def list_plates_for_vehicle(db: Session, *, vehicle_id: uuid.UUID, group_id: uuid.UUID) -> list[VehiclePlate]:
    """FR-V-16's Vehicle 360 Plates tab: this vehicle's OWN plate history in
    the caller's group's register (`group_id`, from the token — KAN-467),
    keyed by a known vehicle id, newest first. A plain read: a plate is no
    restricted information (Anto, 2026-12-11, KAN-1129, superseding ADR-085),
    so it is neither limited per user nor audited.
    """

    return list(
        db.scalars(
            select(VehiclePlate)
            .where(VehiclePlate.vehicle_id == vehicle_id, VehiclePlate.group_id == group_id)
            .order_by(VehiclePlate.valid_from.desc(), VehiclePlate.id.desc())
        ).all()
    )


def current_plates(db: Session, *, group_id: uuid.UUID, vehicle_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    """The current plate («VD 498605», canton included) of each of these known cars in the
    caller's group's register on the Swiss day; a car without one is absent. A car carrying
    two current plates shows its newest (the Plates tab's order), an older one is never shown
    nor matched. A plain read on the caller's session — neither limited nor audited
    (KAN-1129, superseding ADR-085); the tenant isolation is the caller's group."""

    ids = list(dict.fromkeys(vehicle_ids))
    if not ids:
        return {}
    today = swiss_today()
    # Two columns, not the rows: the Stock grid asks for a Betrieb's whole stock (5'000 cars at the
    # planning size, KAN-1129 PR-4b), and loading as many ORM rows costs more than the query.
    rows = db.execute(
        select(VehiclePlate.vehicle_id, VehiclePlate.plate)
        .where(
            VehiclePlate.group_id == group_id,
            VehiclePlate.vehicle_id.in_(ids),
            VehiclePlate.valid_from <= today,
            or_(VehiclePlate.valid_to.is_(None), VehiclePlate.valid_to >= today),
        )
        .order_by(VehiclePlate.valid_from.desc(), VehiclePlate.id.desc())
    ).all()
    newest: dict[uuid.UUID, str] = {}
    for vehicle_id, plate in rows:
        newest.setdefault(vehicle_id, plate)
    return newest


class _DayAfter(ColumnElement[dt.date]):
    """The calendar day after a date column, on Postgres and on the fast SQLite lane."""

    inherit_cache = True
    _traverse_internals = [("column", InternalTraversal.dp_clauseelement)]  # noqa: RUF012 - SQLAlchemy reads it per instance

    def __init__(self, column: Any) -> None:
        self.column = column.expression if hasattr(column, "expression") else column
        self.type = Date()


@compiles(_DayAfter)
def _compile_day_after(element: _DayAfter, compiler: Any, **kw: Any) -> str:
    return f"({compiler.process(element.column, **kw)} + 1)"


@compiles(_DayAfter, "sqlite")
def _compile_day_after_sqlite(element: _DayAfter, compiler: Any, **kw: Any) -> str:
    return f"date({compiler.process(element.column, **kw)}, '+1 day')"


def current_plate_of(vehicle_id: Any, *, group_id: Any, today: dt.date) -> ColumnElement[Any]:
    """KAN-1168 (Anto, 2026-12-15; ADR-039 as amended): `current_plates`' rule as one SQL expression over
    a car's id, for the group's own list row (`list_values.py`, KAN-1112), which the Vehicles grid
    shows, sorts and filters. The plate current on the Swiss day `today` in this group's register only -
    another group's plate-to-car link is never read (KAN-467) - the newest of two (the Plates tab's
    order). A Wechselschild's plate is on both of its cars, each row being its own car's assignment. A
    plain read (ADR-361). Targeted from the vehicle side like `current_plates`: it reads the plates of
    a car it is given, never the register on its own."""

    return (
        select(VehiclePlate.plate)
        .where(
            VehiclePlate.group_id == group_id,
            VehiclePlate.vehicle_id == vehicle_id,
            VehiclePlate.valid_from <= today,
            or_(VehiclePlate.valid_to.is_(None), VehiclePlate.valid_to >= today),
        )
        .order_by(VehiclePlate.valid_from.desc(), VehiclePlate.id.desc())
        .limit(1)
        .correlate_except(VehiclePlate)
        .scalar_subquery()
    )


def next_plate_change_of(vehicle_id: Any, *, group_id: Any, today: dt.date) -> ColumnElement[Any]:
    """KAN-1112: the next Swiss day after `today` on which an assignment of this car in this group's
    register starts or has ended, so `current_plate_of` may answer otherwise with nobody writing; NULL
    when none is ahead. A day, never a plate."""

    ahead = VehiclePlate.valid_from > today
    return (
        select(func.min(case((ahead, VehiclePlate.valid_from), else_=_DayAfter(VehiclePlate.valid_to))))
        .where(
            VehiclePlate.group_id == group_id,
            VehiclePlate.vehicle_id == vehicle_id,
            or_(ahead, VehiclePlate.valid_to >= today),
            WAS_VALID,
        )
        .correlate_except(VehiclePlate)
        .scalar_subquery()
    )


def register_export_table() -> ExportedTable:
    """KAN-218: the Kontrollschild register is the dealer group's (ADR-039,
    KAN-467), so the table stays out of one Betrieb's export; the plates that
    Betrieb recorded leave with its own audit rows (KAN-1169). Declared here,
    the one module that reads the table; it reads no row."""

    table = table_of(VehiclePlate)

    def recorded_by_the_betrieb(export_scope: ExportScope):
        return table.c.recording_tenant_id == export_scope.dealership_id

    return ExportedTable(
        table=table,
        scope=recorded_by_the_betrieb,
        in_archive=False,
        exclusion_reason=(
            "The dealer group's shared plate register, not one business's record; "
            "the plates this business recorded are in its audit log."
        ),
        marks_write=False,
    )
