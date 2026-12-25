"""«Werkstatt, vor der VIN» (KAN-942; ADR-NEW-942, amending ADR-242): the plate the workshop typed for a
car before its VIN enters the group's register when the VIN gives the car its record.

Until then the plate is the configuration's own free text (`licence_plate`, the host's data). With the
VIN it becomes an assignment of the register with its own source (`PlateSource.WORKSHOP_BEFORE_VIN`;
Anto, 2026-12-15: unverified and typed, and taken all the same), under the register's own rules
(`services/plate.py::record_plate`): one car of the group at a time, or a Wechselschild pair. A plate
current on another car is asked about (409 `plate_current_on_other_vehicle`; Anto, 2026-12-24): the
answer moves it here (`move_from`) or forms the Wechselschild (`wechselschild_with`).

**The plate never holds the VIN back**: the car cannot be worked on without its VIN (ADR-242 (5)).
- Text that is no Swiss Kontrollschild (a foreign plate, a dealer plate, a number without its canton)
  is not recorded; the register takes only canton and number.
- The register moves a plate by the day: one recorded on the other car today ends there today, and
  starts here tomorrow.
- A plate that goes to another car on a later day (a sold car's delivery) is recorded up to the day
  before; only a car that carries it today is asked about.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.errors import UnprocessableEntityError
from app.vehicle.models.plate import PlateSource
from app.vehicle.services.plate import (
    PlateVersionRef,
    check_plate_recording,
    lock_plate,
    normalise_kontrollschild,
    record_plate,
    resolve_plate,
    swiss_today,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PlateAnswer:
    """What the desk answered about the car(s) the plate is on: exactly the assignments the refusal
    showed, at their versions. Neither: not asked yet."""

    move_from: Sequence[PlateVersionRef] = ()
    wechselschild_with: PlateVersionRef | None = None


@dataclass(frozen=True)
class _Recording:
    canton: str
    plate: str
    valid_from: dt.date
    valid_to: dt.date | None


def typed_kontrollschild(typed: str | None) -> tuple[str, str] | None:
    """(canton, plate) of a typed plate in the register's one spelling («zh 862.900» is «ZH 862900»),
    or None when the text is no Swiss Kontrollschild with its canton."""

    compact = re.sub(r"[^0-9A-Z]", "", (typed or "").upper())
    try:
        return normalise_kontrollschild(canton=compact[:2], plate=compact)
    except UnprocessableEntityError:
        return None


def _planned(
    db: Session, *, vehicle_id: uuid.UUID | None, group_id: uuid.UUID, canton: str, plate: str, answer: PlateAnswer
) -> _Recording | None:
    """From when to when the plate is recorded here, or None when there is nothing to record: the car
    carries it already, or it leaves for another car before it could start here."""

    today = swiss_today()
    live = [
        row
        for row in resolve_plate(db, group_id=group_id, plate=plate, canton=canton, include_historical=True)
        if row.valid_to is None or row.valid_to >= today
    ]
    if any(row.vehicle_id == vehicle_id for row in live):
        return None
    valid_from = today
    if answer.move_from:
        # `record_plate` ends the other car's assignment the day before this one starts.
        starts = [row.valid_from for row in live if row.valid_from <= today]
        valid_from = max([today, *(start + dt.timedelta(days=1) for start in starts)])
    later = [row.valid_from for row in live if row.valid_from > today]
    valid_to = min(later) - dt.timedelta(days=1) if later else None
    if valid_to is not None and valid_to < valid_from:
        return None
    return _Recording(canton=canton, plate=plate, valid_from=valid_from, valid_to=valid_to)


def check_workshop_plate(
    db: Session, *, vehicle_id: uuid.UUID | None, group_id: uuid.UUID, typed: str | None, answer: PlateAnswer
) -> None:
    """`record_workshop_plate`'s refusals, asked before the VIN is written or its record is made
    (`vehicle_id` None: the VIN has no record yet), so an unanswered question leaves nothing behind.
    Reads only."""

    spelled = typed_kontrollschild(typed)
    if spelled is None:
        return
    planned = _planned(db, vehicle_id=vehicle_id, group_id=group_id, canton=spelled[0], plate=spelled[1], answer=answer)
    if planned is None:
        return
    check_plate_recording(
        db,
        vehicle_id=vehicle_id,
        group_id=group_id,
        plate=planned.plate,
        canton=planned.canton,
        valid_from=planned.valid_from,
        valid_to=planned.valid_to,
        move_from=answer.move_from,
        wechselschild_with=answer.wechselschild_with,
    )


def record_workshop_plate(
    db: Session,
    *,
    vehicle_id: uuid.UUID,
    group_id: uuid.UUID,
    recording_tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    typed: str | None,
    answer: PlateAnswer,
) -> None:
    """Records the typed plate on the car's record, in the caller's transaction (flushes only), or
    nothing when it is no Kontrollschild or the car carries it already. Audited as every plate write:
    without the plate value."""

    spelled = typed_kontrollschild(typed)
    if spelled is None:
        logger.info("workshop_plate_not_registered", extra={"vehicleId": str(vehicle_id)})
        return
    canton, plate = spelled
    lock_plate(db, group_id=group_id, plate=plate, canton=canton)
    planned = _planned(db, vehicle_id=vehicle_id, group_id=group_id, canton=canton, plate=plate, answer=answer)
    if planned is None:
        return
    record_plate(
        db,
        vehicle_id=vehicle_id,
        group_id=group_id,
        recording_tenant_id=recording_tenant_id,
        actor_id=actor_id,
        plate=planned.plate,
        canton=planned.canton,
        valid_from=planned.valid_from,
        valid_to=planned.valid_to,
        move_from=answer.move_from,
        wechselschild_with=answer.wechselschild_with,
        source=PlateSource.WORKSHOP_BEFORE_VIN,
    )
