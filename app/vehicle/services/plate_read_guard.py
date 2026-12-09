"""KAN-231 — log and limit every read of a vehicle's plate history.

ADR-039 / PRD Vehicles (Halterauskunftssperre, requirement 2): a plate
already held may be resolved to a vehicle, but the plate table must never be
listable, browsable, pageable or exportable. Each plate read here is targeted
(one known vehicle id), yet the vehicle list pages through every vehicle with
no identifier, so the two composed would export the table in N+1 calls.
Anto's ruling (2026-10-07, defaults 2026-10-10): any user may still see any
one vehicle's plate history, but

- every read is written to the append-only audit log (who, which dealership,
  which vehicle, when — never the plate values), and
- a user who has read the plates of `plate_read_limit` DISTINCT vehicles
  inside the rolling `plate_read_window_seconds` is refused a new vehicle; a
  vehicle they already read in the window stays readable and does not count
  again. The refusal is audited too.

The count is taken from those same audit rows, so the log is the one record
of what was read. Concurrent reads by one user are serialised on a
transaction-scoped advisory lock keyed by the user, so two parallel requests
at the limit cannot both slip through.

**Cars in the house** (ADR-085 amended, Anto, 2026-11-30, KAN-814 part 4):
the technician's phone shows and searches the current plates of the cars in
the house at his Betrieb (`read_current_plates_in_house`). Each such read is
audited like every other — its own action, `plate_read_in_house` — but not
counted toward the limit: the caller names cars of a running stay with an open
workshop order, a set bounded by the workshop; with `matching`, only the cars
whose plate matches are read out. Which cars a search names is the workshop's
(the matching plates, and those of the orders whose number matches); the
callers are a closed list (`test_plate_in_house_read_callers.py`). Runs on
Vehicle's own session.

**The billing package's car** (ADR-085 amended, Anto, 2026-12-09, KAN-964 D4 = A): the
same read names the one car of a workshop order when «Rechnungsbereit» makes its package,
also after the car has left (reason `billing_package`, through
`vehicle.public.current_plate_for_billing_package`). The action keeps its name
`plate_read_in_house` (historical: the phone's read came first); the reason tells the two
apart.

This is the only module that may call `plate.list_plates_for_vehicle`
(`tests/architecture/test_plate_lookup_is_not_enumerable.py`).
"""

import datetime as dt
import hashlib
import uuid

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.audit_model import AuditEvent
from app.core.base import utcnow
from app.core.config import get_settings
from app.core.own_session import own_session
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.services.plate import list_plates_for_vehicle, swiss_today

PLATE_READ_ENTITY_TYPE = "vehicle_plate_history"
ACTION_PLATE_READ = "plate_read"
ACTION_PLATE_READ_REFUSED = "plate_read_refused"
# ADR-085 amended (KAN-814 part 4; KAN-964 D4 = A): a car in the house read for the technician's
# phone, or the one car of a billing package (reason `billing_package`, also after it left) —
# audited, never counted toward the limit (the count reads `ACTION_PLATE_READ` only).
ACTION_PLATE_READ_IN_HOUSE = "plate_read_in_house"
REFUSAL_REASON = "plate_read_limit_reached"


def read_plate_history(
    db: Session,
    *,
    actor_id: uuid.UUID,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    purpose: str,
) -> list[VehiclePlate] | None:
    """This vehicle's plate history in the caller's group's register
    (`group_id`, from the token — KAN-467), or `None` when the actor is over
    the limit. Either way the attempt is audited and committed before
    returning. `purpose` names the caller (`plates_tab`, `search_hit`) in the
    audit row's reason.
    """

    if not _authorize(db, actor_id=actor_id, tenant_id=tenant_id, vehicle_id=vehicle_id, purpose=purpose):
        return None
    return list_plates_for_vehicle(db, vehicle_id=vehicle_id, group_id=group_id)


def _compact(value: str) -> str:
    return "".join(value.split()).upper()


def read_current_plates_in_house(
    db: Session,
    *,
    actor_id: uuid.UUID,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    vehicle_ids: list[uuid.UUID],
    matching: str | None = None,
    purpose: str,
) -> dict[uuid.UUID, str]:
    """The current plate («VD 498605») of each car the caller names as its own — in the house at
    its Betrieb (the phone), or the car of its order (the billing package, KAN-964) — in the
    caller's group's register; a car without a current plate is absent.
    With `matching`, only the cars whose current plate contains it (spaces and case
    ignored) are returned. Each car returned is audited (`plate_read_in_house`, `purpose`
    as the reason), never counted toward the limit (ADR-085 amended).

    Runs on Vehicle's own session (as `vin_resolution.py`): its audit rows commit there and
    the caller's session is neither committed nor read from — the caller's pending work stays
    the caller's (ADR-047)."""

    wanted = _compact(matching) if matching else None
    ids = list(dict.fromkeys(vehicle_ids))
    if not ids:
        return {}
    today = swiss_today()
    out: dict[uuid.UUID, str] = {}
    with own_session(db) as own:
        for vehicle_id in ids:
            # The car's newest current plate (the Plates tab's order, newest first); an older
            # one still current is never shown nor matched. Stored as «VD 498605», canton included.
            current = next(
                (
                    row for row in list_plates_for_vehicle(own, vehicle_id=vehicle_id, group_id=group_id)
                    if row.valid_from <= today and (row.valid_to is None or row.valid_to >= today)
                ),
                None,
            )
            if current is None or (wanted is not None and wanted not in _compact(current.plate)):
                continue
            record_audit_event(
                own,
                entity_type=PLATE_READ_ENTITY_TYPE,
                entity_id=vehicle_id,
                tenant_id=tenant_id,
                action=ACTION_PLATE_READ_IN_HOUSE,
                actor_id=actor_id,
                reason=purpose,
            )
            out[vehicle_id] = current.plate
        own.commit()
    return out


def may_name_plate_holders(
    db: Session, *, actor_id: uuid.UUID, tenant_id: uuid.UUID, vehicle_ids: list[uuid.UUID], purpose: str
) -> bool:
    """KAN-467 — a refusal of «Kontrollschild erfassen» names the group's
    car(s) the plate is on: a plate-to-car read like the Plates tab's. Each
    such car is authorised, audited and counted against the actor's limit
    exactly as a Plates-tab read of it; past the limit the refusal names
    none. Commits its audit rows, so the caller must have rolled back its own
    work first."""

    allowed = True
    for vehicle_id in vehicle_ids:
        allowed = _authorize(db, actor_id=actor_id, tenant_id=tenant_id, vehicle_id=vehicle_id, purpose=purpose) and allowed
    return allowed


def _authorize(
    db: Session, *, actor_id: uuid.UUID, tenant_id: uuid.UUID, vehicle_id: uuid.UUID, purpose: str
) -> bool:
    settings = get_settings()
    _lock_actor(db, actor_id)
    since = utcnow() - dt.timedelta(seconds=settings.plate_read_window_seconds)
    already_read = set(
        db.scalars(
            select(AuditEvent.entity_id)
            .where(
                AuditEvent.entity_type == PLATE_READ_ENTITY_TYPE,
                AuditEvent.action == ACTION_PLATE_READ,
                AuditEvent.actor_id == actor_id,
                AuditEvent.created_at >= since,
            )
            .distinct()
        ).all()
    )
    allowed = vehicle_id in already_read or len(already_read) < settings.plate_read_limit
    record_audit_event(
        db,
        entity_type=PLATE_READ_ENTITY_TYPE,
        entity_id=vehicle_id,
        tenant_id=tenant_id,
        action=ACTION_PLATE_READ if allowed else ACTION_PLATE_READ_REFUSED,
        actor_id=actor_id,
        reason=purpose if allowed else f"{purpose}: {REFUSAL_REASON}",
    )
    # Commit here: the audit row must survive whatever the caller does next,
    # and the commit releases the advisory lock.
    db.commit()
    return allowed


def _lock_actor(db: Session, actor_id: uuid.UUID) -> None:
    """pg_advisory_xact_lock on a key derived from the actor; released by
    the commit above. SQLite (the fast local lane, ADR-011) has no advisory
    locks and serialises writers on its own, so this is a no-op there.
    """

    if db.get_bind().dialect.name != "postgresql":
        return
    digest = hashlib.sha256(f"plate_read:{actor_id}".encode()).digest()
    key = int.from_bytes(digest[:8], "big", signed=True)
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})
