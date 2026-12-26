"""«VIN korrigieren» and the plate the workshop typed before the VIN (KAN-1630; ADR-441, ADR-447).

The VIN that was typed wrong also put the typed plate into the group's register, on the wrong car
(`workshop_plate.py`, source `workshop_before_vin`). The correction takes that one assignment along:

- **which one**: the configuration's own history names it (`plateId` on `vin_assigned`), never a look
  for the plate on the wrong car. So an assignment somebody recorded on purpose (`register`), one from
  another entry, and one of another Betrieb stay where they are;
- **how**: the row moves to the corrected car with its days, as a mileage of the visit does (ADR-448).
  It was never true of the wrong car, so nothing is ended there and no day is lost: the register counts
  in days, and an assignment ended and recorded anew would leave the plate on the wrong car until
  midnight. Audited on the assignment, with the reason;
- a car that carries the plate over those days by itself keeps its own assignment, and the wrong car's
  ends: one plate is not recorded twice on one car.

Nothing is asked and nothing is refused: the plate never holds a VIN back (ADR-242 (5)). A plate that
was not recorded at the entry (the wrong car carried it already, or it is no Swiss Kontrollschild) is
not recorded by the correction either.

`take_back_plate` is the compensation's half: compare-and-set on the assignment's version.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import uuid

from sqlalchemy.orm import Session

from app.core.audit import list_audit_events
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.services.plate import correct_assignment, locked_assignment, overlaps, resolve_plate, swiss_today

# The key of the configuration's audit rows that names the assignment its VIN recorded.
PLATE_ID = "plateId"


@dataclasses.dataclass(frozen=True)
class CorrectedPlate:
    """What the correction did to the assignment, for its compensation: plain values (ADR-162)."""

    plate_id: uuid.UUID
    version: int
    previous_vehicle_id: uuid.UUID
    previous_valid_to: dt.date | None


def recorded_with_the_vin(
    db: Session, *, entity_type: str, configuration_id: uuid.UUID, tenant_id: uuid.UUID, vehicle_id: uuid.UUID
) -> VehiclePlate | None:
    """The assignment this configuration's VIN put on `vehicle_id`, locked as every writer of the plate
    locks it; None when it recorded none, or when the assignment is on another car by now."""

    events = list_audit_events(db, entity_type=entity_type, entity_id=configuration_id, tenant_id=tenant_id)
    named = [(event.created_at, event.id, plate_id) for event in events if (plate_id := (event.after or {}).get(PLATE_ID))]
    plate_id = max(named)[2] if named else None
    row = locked_assignment(db, uuid.UUID(plate_id)) if plate_id else None
    return row if row is not None and row.vehicle_id == vehicle_id else None


def move_plate(
    db: Session, row: VehiclePlate, *, vehicle_id: uuid.UUID, tenant_id: uuid.UUID, actor_id: uuid.UUID | None, reason: str
) -> CorrectedPlate | None:
    """The assignment is the corrected car's. Flushes only: it commits with the configuration's VIN.
    None when the corrected car carries the plate by itself and the wrong one's had ended already."""

    was = CorrectedPlate(
        plate_id=row.id, version=row.version + 1, previous_vehicle_id=row.vehicle_id, previous_valid_to=row.valid_to
    )
    held = resolve_plate(
        db, group_id=row.group_id, plate=row.plate, canton=row.canton, include_historical=True
    )
    own = [other for other in held if other.vehicle_id == vehicle_id]
    if any(overlaps(other, valid_from=row.valid_from, valid_to=row.valid_to) for other in own):
        # The day before, as a move; an assignment that began today ends with today.
        ends_on = max(swiss_today() - dt.timedelta(days=1), row.valid_from)
        if row.valid_to is not None and row.valid_to <= ends_on:
            return None
        correct_assignment(
            db, row, vehicle_id=row.vehicle_id, valid_to=ends_on,
            tenant_id=tenant_id, actor_id=actor_id, reason=reason,
        )
    else:
        correct_assignment(
            db, row, vehicle_id=vehicle_id, valid_to=row.valid_to, tenant_id=tenant_id, actor_id=actor_id, reason=reason
        )
    return was


def take_back_plate(
    db: Session, was: CorrectedPlate, *, tenant_id: uuid.UUID, actor_id: uuid.UUID | None, reason: str
) -> None:
    """The compensation: the assignment is as the correction found it, unless it was changed since."""

    row = locked_assignment(db, was.plate_id)
    if row is not None and row.version == was.version:
        correct_assignment(
            db, row, vehicle_id=was.previous_vehicle_id, valid_to=was.previous_valid_to,
            tenant_id=tenant_id, actor_id=actor_id, reason=reason,
        )
