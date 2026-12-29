"""KAN-523 — the plate a sold car leaves with (Anto, 2026-11-01: "Once a car
is invoiced it should automatically store the plate on the VIN on Vehicle
360").

Sales asks when the plate is typed (`check_plate_handover`, through
`vehicle.public`), before it publishes `sales.contract.plate_recorded`,
which `sale_plate.py` records (KAN-1379). An `invoice_requested` published
before that carries the plate itself: `record_plate_on_invoice_requested`
(`app/vehicle/consumers.py`) records it by the rule it was asked under. The
register's rules stay `services/plate.py`'s: one spelling, one car of the
group at a time, a move only once the user confirmed it at the versions the
refusal showed (Anto, 2026-11-01: ask before moving, as Vehicle 360 does).
"""

import datetime as dt
import logging
import uuid
from collections.abc import Sequence

from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services.merge import resolve_merged_id
from app.vehicle.services.plate import (
    PlateRecordingCheck,
    PlateVersionRef,
    check_plate_recording,
    record_plate,
)
from app.vehicle.services.sale_plate import remember_first_plate

logger = logging.getLogger(__name__)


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
    """Would recording this plate on the sold car be refused? Raises what
    `record_plate` would (422 spelling; 409 `plate_current_on_other_vehicle`
    naming the group's other car(s) until `move_from` answers for them; a
    stale version), else returns the plate in its stored spelling. Reads
    only: naming the cars is no limited or audited plate read (KAN-1129,
    superseding ADR-085). `replaces_from`: the first day of the assignment on
    this car the recording corrects (KAN-1379). A record merged away is its
    survivor, as for the consumer that records the plate."""

    vehicle_id = resolve_merged_id(db, vehicle_id)
    if db.get(VehicleMdm, vehicle_id) is None:
        raise NotFoundError(f"Vehicle {vehicle_id} was not found.")
    return check_plate_recording(
        db,
        vehicle_id=vehicle_id,
        group_id=group_id,
        plate=plate,
        canton=canton,
        valid_from=valid_from,
        move_from=move_from,
        replaces_from=replaces_from,
    )


def record_plate_on_invoice_requested(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    vin: str | None,
    plate: str,
    canton: str,
    valid_from: dt.date,
    move_from: Sequence[PlateVersionRef],
    actor_id: uuid.UUID | None,
    contract_id: uuid.UUID,
    contract_number: str | None,
    occurred_at: dt.datetime,
) -> None:
    """Records the plate the contract's car was handed over with, in the
    delivering Betrieb's group register, from the day it is valid
    (the delivery date, or the day invoicing was requested).

    Only facts published before KAN-1379 carry a plate. The contract remembers
    the assignment (`vehicle_sale_plate`), so a later correction takes it back;
    a contract whose newer `plate_recorded` was applied first is left as it is.

    Flushes only: `consume_once` commits it with the processed-event row. A
    plate this car already carries from that day is no new recording (a
    second invoice request for the same car with the same plate). Any other
    refusal is raised: the event is retried and, still refused, dead-lettered
    — the dead-letter alarm is how a plate moved by someone else between the
    user's answer and this recording reaches a person (rule 10)."""

    remembered = remember_first_plate(
        db, tenant_id=tenant_id, contract_id=contract_id, contract_number=contract_number, occurred_at=occurred_at
    )
    if remembered is None:
        logger.info("invoice_plate_superseded", extra={"contractId": str(contract_id)})
        return
    vehicle = db.get(VehicleMdm, vehicle_id)
    if vehicle is None:
        raise ValueError(f"sales.contract.invoice_requested names vehicle {vehicle_id}, which does not exist.")
    if vin is not None and vehicle.vin != vin:
        raise ValueError(
            f"sales.contract.invoice_requested names vehicle {vehicle_id} with VIN {vin}, "
            f"but that vehicle's VIN is {vehicle.vin}."
        )
    try:
        recorded = record_plate(
            db,
            vehicle_id=vehicle_id,
            group_id=group_id,
            recording_tenant_id=tenant_id,
            actor_id=actor_id,
            plate=plate,
            canton=canton,
            valid_from=valid_from,
            move_from=move_from,
        )
    except ConflictError as exc:
        if (exc.details or {}).get("reason") == "plate_already_on_vehicle":
            logger.info("invoice_plate_already_recorded", extra={"vehicleId": str(vehicle_id)})
            return
        raise
    remembered.plate_id = recorded.id
    db.flush()
