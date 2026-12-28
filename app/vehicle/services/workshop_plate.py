"""«Werkstatt, vor der VIN» (KAN-942; ADR-441, amending ADR-242): the plate the workshop typed for a
car before its VIN enters the group's register when the VIN gives the car its record.

Until then the plate is the configuration's own free text (`licence_plate`, the host's data). With the
VIN it becomes an assignment of the register with its own source (`PlateSource.WORKSHOP_BEFORE_VIN`;
Anto, 2026-12-15: unverified and typed, and taken all the same), under the register's own rules
(`services/plate.py::record_plate`): one car of the group at a time, or a Wechselschild pair. A plate
current on another car is asked about (409 `plate_current_on_other_vehicle`; Anto, 2026-12-24): the
answer moves it here (`move_from`) or forms the Wechselschild (`wechselschild_with`). An answer given
when the plate was typed, with the order (`services/order_plate.py`), is not asked for again: «neues
Fahrzeug» has ended the other car's assignment, and «Wechselschild» waits on the configuration
(`plate_shared_with_id`, here `shared_with_id`) for as long as that car alone carries the plate.

**The plate never holds the VIN back**: the car cannot be worked on without its VIN (ADR-242 (5)).
- Text that is no Swiss Kontrollschild (a foreign plate, a dealer plate, a number without its canton)
  is not recorded; the register takes only canton and number.
- The register moves a plate by the day: one recorded on the other car today ends there today, and
  starts here tomorrow. One that began and ended there today is leaving: it is not asked about.
- The same holds for the car itself (KAN-1664): typed twice in a day and once answered «neues Fahrzeug»,
  its assignment began and ends today. The VIN says that it is this car, so it carries the plate again
  from tomorrow, in an assignment of its own. One that ends today after an earlier start was ended by
  somebody who knew the car, and stays so.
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
from app.vehicle.models.plate import PlateSource, VehiclePlate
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

    @property
    def given(self) -> bool:
        return bool(self.move_from) or self.wechselschild_with is not None


@dataclass(frozen=True)
class _Recording:
    canton: str
    plate: str
    valid_from: dt.date
    valid_to: dt.date | None
    answer: PlateAnswer


def typed_kontrollschild(typed: str | None) -> tuple[str, str] | None:
    """(canton, plate) of a typed plate in the register's one spelling («zh 862.900» is «ZH 862900»),
    or None when the text is no Swiss Kontrollschild with its canton."""

    compact = re.sub(r"[^0-9A-Z]", "", (typed or "").upper())
    try:
        return normalise_kontrollschild(canton=compact[:2], plate=compact)
    except UnprocessableEntityError:
        return None


def leaves_on(row: VehiclePlate, day: dt.date) -> bool:
    """The assignment began and ends that very day: the register cannot end it the day before."""

    return row.valid_from == row.valid_to == day


def _planned(
    db: Session,
    *,
    vehicle_id: uuid.UUID | None,
    group_id: uuid.UUID,
    canton: str,
    plate: str,
    answer: PlateAnswer,
    shared_with_id: uuid.UUID | None = None,
    day: dt.date | None = None,
) -> _Recording | None:
    """From when to when the plate is recorded here, and with which answer; or None when there is
    nothing to record: the car carries it already, or it leaves for another car before it could start
    here. `day`: the Swiss day it is recorded for, today unless a fact names an earlier one."""

    today = day or swiss_today()
    live = [
        row
        for row in resolve_plate(db, group_id=group_id, plate=plate, canton=canton, include_historical=True)
        if row.valid_to is None or row.valid_to >= today
    ]
    own = [row for row in live if row.vehicle_id == vehicle_id]
    if any(not leaves_on(row, today) for row in own):
        return None
    # KAN-1664: an assignment of its own that leaves today is followed by the next one tomorrow.
    earliest = today + dt.timedelta(days=1) if own else today
    live = [row for row in live if row.vehicle_id != vehicle_id]
    valid_from = earliest
    current = [row for row in live if row.valid_from <= today]
    if not answer.given:
        if shared_with_id is not None and [row.id for row in current] == [shared_with_id]:
            answer = PlateAnswer(wechselschild_with=PlateVersionRef(current[0].id, current[0].version))
        elif current and all(leaves_on(row, today) for row in current):
            valid_from = today + dt.timedelta(days=1)
    if answer.move_from:
        # `record_plate` ends the other car's assignment the day before this one starts.
        valid_from = max([earliest, *(row.valid_from + dt.timedelta(days=1) for row in current)])
    later = [row.valid_from for row in live if row.valid_from > today]
    valid_to = min(later) - dt.timedelta(days=1) if later else None
    if valid_to is not None and valid_to < valid_from:
        return None
    return _Recording(canton=canton, plate=plate, valid_from=valid_from, valid_to=valid_to, answer=answer)


def check_workshop_plate(
    db: Session,
    *,
    vehicle_id: uuid.UUID | None,
    group_id: uuid.UUID,
    typed: str | None,
    answer: PlateAnswer,
    shared_with_id: uuid.UUID | None = None,
) -> dt.date | None:
    """`record_workshop_plate`'s refusals, asked before the VIN is written, its record is made or the
    order is saved (`vehicle_id` None: the car has no record yet), so an unanswered question leaves
    nothing behind. Answers the day the car would carry the plate from, None when nothing would be
    recorded. Reads only."""

    spelled = typed_kontrollschild(typed)
    if spelled is None:
        return None
    planned = _planned(
        db,
        vehicle_id=vehicle_id,
        group_id=group_id,
        canton=spelled[0],
        plate=spelled[1],
        answer=answer,
        shared_with_id=shared_with_id,
    )
    if planned is None:
        return None
    check_plate_recording(
        db,
        vehicle_id=vehicle_id,
        group_id=group_id,
        plate=planned.plate,
        canton=planned.canton,
        valid_from=planned.valid_from,
        valid_to=planned.valid_to,
        move_from=planned.answer.move_from,
        wechselschild_with=planned.answer.wechselschild_with,
    )
    return planned.valid_from


def record_workshop_plate(
    db: Session,
    *,
    vehicle_id: uuid.UUID,
    group_id: uuid.UUID,
    recording_tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    typed: str | None,
    answer: PlateAnswer,
    shared_with_id: uuid.UUID | None = None,
    source: PlateSource = PlateSource.WORKSHOP_BEFORE_VIN,
    day: dt.date | None = None,
) -> VehiclePlate | None:
    """Records the typed plate on the car's record, in the caller's transaction (flushes only), or
    nothing (None) when it is no Kontrollschild or the car carries it already. Audited as every plate write
    (`plate.py::_audit_after`)."""

    spelled = typed_kontrollschild(typed)
    if spelled is None:
        logger.info("workshop_plate_not_registered", extra={"vehicleId": str(vehicle_id)})
        return None
    canton, plate = spelled
    lock_plate(db, group_id=group_id, plate=plate, canton=canton)
    planned = _planned(
        db,
        vehicle_id=vehicle_id,
        group_id=group_id,
        canton=canton,
        plate=plate,
        answer=answer,
        shared_with_id=shared_with_id,
        day=day,
    )
    if planned is None:
        return None
    return record_plate(
        db,
        vehicle_id=vehicle_id,
        group_id=group_id,
        recording_tenant_id=recording_tenant_id,
        actor_id=actor_id,
        plate=planned.plate,
        canton=planned.canton,
        valid_from=planned.valid_from,
        valid_to=planned.valid_to,
        move_from=planned.answer.move_from,
        wechselschild_with=planned.answer.wechselschild_with,
        source=source,
    )
