"""«Neuer Auftrag» asks whose plate it is (KAN-942; Anto, 2026-12-24; ADR-441).

The desk types a plate and the group's register knows a car carrying it. Before the order is saved the
desk says which car it is: «Ja, dieses Fahrzeug» (the order names that car, nothing here to do), «Nein,
neues Fahrzeug» or «Wechselschild». The last two change the register, which is Vehicle's:

- `known_cars_by_plate` is what the screen asks about: exactly the typed plate, in the caller's group;
- `check_order_plate` is what the order asks before it is saved: an unanswered plate is the register's
  409 `plate_current_on_other_vehicle`, and an answer names exactly the assignments it carries now;
- `apply_order_plate_answer` is what the order's fact `aftersales.service_order.plate_answered` does,
  in Vehicle's own transaction (rules 4 and 12; as KAN-523's plate of a sold car):

| The new car | «Nein, neues Fahrzeug» | «Wechselschild» |
| --- | --- | --- |
| has its record | the plate moves to it, source `register` | the pair is formed |
| before its VIN | the other car's assignment ends; the VIN records the plate here | kept on the configuration (`plate_shared_with_id`) until the VIN |

An answer whose other car lost the plate meanwhile still says that the new car carries it: a car with its
record takes the plate alone, one before its VIN gets it with the VIN.

`register` on purpose: «Werkstatt, vor der VIN» marks a plate typed for a car nobody had identified yet;
here the car has its record and the desk answered about both cars. The assignment names its Betrieb, and
its audit row who answered.

No plate value travels in the fact (ADR-039): the assignments name it.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.errors import NotFoundError
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.plate import PlateSource, VehiclePlate
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services.plate import (
    PlateVersionRef,
    assignments_named,
    end_plate,
    lock_plate,
    resolve_plate,
    swiss_today,
)
from app.vehicle.services.workshop_plate import (
    PlateAnswer,
    check_workshop_plate,
    leaves_on,
    record_workshop_plate,
    typed_kontrollschild,
)

CONFIGURATION_ENTITY_TYPE = "vehicle_configuration"


@dataclass(frozen=True)
class KnownCar:
    """A car of the group the plate is current on, with the assignment an answer names."""

    plate_id: uuid.UUID
    version: int
    plate: str
    valid_from: dt.date
    vehicle_id: uuid.UUID
    vehicle_number: str
    vin: str
    make: str | None
    model: str | None


@dataclass(frozen=True)
class OrderPlate:
    """What the order states: the answer as far as the register still needs it, and the plate its car
    is named by from today (None: the register's own)."""

    answer: PlateAnswer
    plate: str | None = None


def _asked_about(
    db: Session, *, group_id: uuid.UUID, typed: str | None, day: dt.date | None = None
) -> list[VehiclePlate]:
    spelled = typed_kontrollschild(typed)
    if spelled is None:
        return []
    canton, plate = spelled
    today = day or swiss_today()
    rows = resolve_plate(db, group_id=group_id, plate=plate, canton=canton, as_of=today)
    return sorted((row for row in rows if not leaves_on(row, today)), key=lambda row: (row.valid_from, row.id))


def _configuration_or_404(db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID) -> VehicleConfiguration:
    config = db.scalar(
        select(VehicleConfiguration).where(
            VehicleConfiguration.id == configuration_id, VehicleConfiguration.tenant_id == tenant_id
        )
    )
    if config is None:
        raise NotFoundError(f"Configuration {configuration_id} was not found.")
    return config


def known_cars_by_plate(
    db: Session, *, tenant_id: uuid.UUID, group_id: uuid.UUID, typed: str, configuration_id: uuid.UUID | None = None
) -> list[KnownCar]:
    """The one or two cars of the group that carry exactly this plate today, however it is spaced; a
    text that is no Swiss Kontrollschild names none. With the car before its VIN that is meant
    (`configuration_id`), none when its Wechselschild was answered before. A plain read (ADR-361)."""

    rows = _asked_about(db, group_id=group_id, typed=typed)
    if configuration_id is not None:
        shared_with_id = _configuration_or_404(
            db, tenant_id=tenant_id, configuration_id=configuration_id
        ).plate_shared_with_id
        if [row.id for row in rows] == [shared_with_id]:
            return []
    cars: list[KnownCar] = []
    for row in rows:
        vehicle = db.get(VehicleMdm, row.vehicle_id)
        assert vehicle is not None, "vehicle_plate.vehicle_id is a foreign key"
        cars.append(
            KnownCar(
                plate_id=row.id,
                version=row.version,
                plate=row.plate,
                valid_from=row.valid_from,
                vehicle_id=vehicle.id,
                vehicle_number=vehicle.vehicle_number,
                vin=vehicle.vin,
                make=vehicle.make,
                model=vehicle.model,
            )
        )
    return cars


def _answered_ids(answer: PlateAnswer) -> list[uuid.UUID]:
    joined = [answer.wechselschild_with] if answer.wechselschild_with is not None else []
    return [ref.plate_id for ref in (*answer.move_from, *joined)]


def _alone_when_free(answer: PlateAnswer, *, carried: bool) -> PlateAnswer:
    """A pair needs the other car: when its assignment ended meanwhile, the plate is this car's alone."""

    if carried or answer.move_from or answer.wechselschild_with is None:
        return answer
    return PlateAnswer(move_from=(answer.wechselschild_with,))


def _at_its_version(answer: PlateAnswer, rows: Sequence[VehiclePlate]) -> PlateAnswer:
    """The same answer about the same assignments, each at the version it has now."""

    now = {row.id: PlateVersionRef(row.id, row.version) for row in rows}
    joined = answer.wechselschild_with
    return PlateAnswer(
        move_from=tuple(now.get(ref.plate_id, ref) for ref in answer.move_from),
        wechselschild_with=now.get(joined.plate_id, joined) if joined is not None else None,
    )


def check_order_plate(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    answer: PlateAnswer,
    vehicle_id: uuid.UUID | None = None,
    configuration_id: uuid.UUID | None = None,
) -> OrderPlate:
    """The register's refusals before the order is saved; writes nothing.

    A car before its VIN (`configuration_id`) is asked about by its own typed plate: 409
    `plate_current_on_other_vehicle` while another car carries it and no answer is given. A car with its
    record (`vehicle_id`) takes the plate of the assignments the answer names (404 outside the group),
    also when they ended between the answer and here: the plate that names the order is always one the
    order's fact records. Without an answer there is nothing to ask, its plate is the register's."""

    shared_with_id = None
    if configuration_id is not None:
        config = _configuration_or_404(db, tenant_id=tenant_id, configuration_id=configuration_id)
        typed, shared_with_id = config.licence_plate, config.plate_shared_with_id
    elif answer.given:
        typed = assignments_named(db, group_id=group_id, plate_ids=_answered_ids(answer))[0].plate
    else:
        return OrderPlate(answer=answer)
    carried = bool(_asked_about(db, group_id=group_id, typed=typed))
    answer = _alone_when_free(answer, carried=carried)
    starts = check_workshop_plate(
        db, vehicle_id=vehicle_id, group_id=group_id, typed=typed, answer=answer, shared_with_id=shared_with_id
    )
    # Nothing to state when the car carries the plate already; nor, before its VIN, when no car carries
    # the typed plate: the ids were compared with nothing, and the VIN records the plate anyway.
    if starts is None or (vehicle_id is None and not carried):
        answer = PlateAnswer()
    if vehicle_id is None or starts is None or starts > swiss_today():
        return OrderPlate(answer=answer)
    spelled = typed_kontrollschild(typed)
    return OrderPlate(answer=answer, plate=spelled[1] if spelled else None)


def apply_order_plate_answer(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    answer: PlateAnswer,
    day: dt.date,
    vehicle_id: uuid.UUID | None = None,
    configuration_id: uuid.UUID | None = None,
) -> None:
    """The answer of a saved order enters the register, for the order's day. Flushes only: the consumer
    commits it with the processed-event row. A car with its record: a refusal (the plate went to a third
    car between the answer and here) is raised, retried and then dead-lettered, so a person sees it
    (rule 10), as a sold car's plate is."""

    rows = assignments_named(db, group_id=group_id, plate_ids=_answered_ids(answer))
    if not rows:
        return
    if vehicle_id is not None:
        # Read again under the plate's lock: the other car's assignment may have changed or ended since the
        # order was saved, which was when the version the desk saw was checked.
        lock_plate(db, group_id=group_id, plate=rows[0].plate, canton=rows[0].canton)
        for row in rows:
            db.refresh(row)
        answer = _alone_when_free(
            _at_its_version(answer, rows),
            carried=bool(_asked_about(db, group_id=group_id, typed=rows[0].plate, day=day)),
        )
        record_workshop_plate(
            db,
            vehicle_id=vehicle_id,
            group_id=group_id,
            recording_tenant_id=tenant_id,
            actor_id=actor_id,
            typed=rows[0].plate,
            answer=answer,
            source=PlateSource.REGISTER,
            day=day,
        )
        return
    config = db.scalar(
        select(VehicleConfiguration)
        .where(VehicleConfiguration.id == configuration_id, VehicleConfiguration.tenant_id == tenant_id)
        .with_for_update(key_share=True)
    )
    if config is None:
        raise ValueError(f"The answered plate names configuration {configuration_id}, which does not exist.")
    if config.vehicle_id is not None:
        # The VIN came first: with it the plate was asked about again and settled.
        return
    if answer.wechselschild_with is not None:
        before = {"plateSharedWithId": str(config.plate_shared_with_id) if config.plate_shared_with_id else None}
        config.plate_shared_with_id = rows[0].id
        record_audit_event(
            db,
            entity_type=CONFIGURATION_ENTITY_TYPE,
            entity_id=config.id,
            tenant_id=tenant_id,
            action="plate_wechselschild_answered",
            actor_id=actor_id,
            before=before,
            after={"plateSharedWithId": str(rows[0].id)},
        )
        return
    for row in rows:
        lock_plate(db, group_id=group_id, plate=row.plate, canton=row.canton)
        db.refresh(row)
        # The day before, as a move; an assignment that began that day ends with it.
        ends_on = max(day - dt.timedelta(days=1), row.valid_from)
        if row.valid_to is not None and row.valid_to <= ends_on:
            continue  # it ended meanwhile
        # No version: the found car loses the plate whatever else its assignment went through since.
        end_plate(
            db, row=row, valid_to=ends_on, expected_version=row.version, actor_id=actor_id, tenant_id=tenant_id,
            reason="the workshop took in a new car on this plate",
        )


__all__ = [
    "KnownCar",
    "OrderPlate",
    "PlateAnswer",
    "PlateVersionRef",
    "apply_order_plate_answer",
    "check_order_plate",
    "known_cars_by_plate",
]
