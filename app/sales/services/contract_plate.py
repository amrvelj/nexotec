"""The plate a sold car leaves with (KAN-1379, HO-05; slice H-8; FR-S-16, FR-S-29; ADR-408 (2)).

Typed on the contract's registration, at «Kontrollschilder», or in «Rechnung anfordern» while it is
empty there: one value, one editor. Which plate a car carries stays Vehicle's fact (ADR-039). Sales
keeps what was typed for this sale and states it.

**What the car carries because of this contract** (`carried_plate`) is worked out from the registration:
the typed plate, while «Kontrollschilder» is on the list, from the day «eingelöst am» names. Without that
day (the buyer registers the car, or nobody entered it) the car carries it from the day invoicing was
requested, and before that not at all: the plate waits.

`state_plate` compares it with what the contract stated last (`sent_plate`, `sent_plate_from`). When the
two differ it states the new one, in the caller's transaction: `sales.contract.plate_recorded`, numbered
(`revision`), whole, with the plate it replaces. So a corrected plate, another day, «entfällt», a tick
taken back and another choice of who registers need no rule of their own.

The register is asked before a plate is kept or stated (`vehicle.public.check_plate_handover`, on a
session of its own, reads only): a plate on another car of the group is refused until the user agrees to
move it. Agreed before the day is known, the answer waits with the plate (`plate_move_from`) and is put to
the register again when the plate is stated; when it no longer fits, the user is asked anew.

The log says that a plate was stated, corrected or withdrawn, never which one.
"""

import datetime as dt
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.errors import ConflictError, NotFoundError
from app.core.outbox import OutboxEvent, publish
from app.inventory.public import get_stock_item_vehicle
from app.sales.models.contract import SalesContract
from app.sales.models.contract_registration import (
    RegistrationMode,
    RegistrationPointCode,
    RegistrationPointState,
    SalesContractRegistrationPoint,
)
from app.sales.services.contract_events import contract_envelope, stock_item_named
from app.sales.services.contract_registration import Points, listed_codes
from app.sales.services.invoice_handover import now, swiss_day, swiss_today
from app.vehicle.public import PlateVersionRef, check_plate_handover

PLATE_RECORDED_EVENT = "sales.contract.plate_recorded"

Moves = Sequence[tuple[uuid.UUID, int]]


@dataclass(frozen=True)
class CarriedPlate:
    """A plate in the register's spelling («ZH 123456») and its first day on the car."""

    plate: str
    valid_from: dt.date

    @property
    def canton(self) -> str:
        return canton_of(self.plate)

    def as_payload(self) -> dict[str, str]:
        return {"plate": self.plate, "canton": self.canton, "validFrom": self.valid_from.isoformat()}


def canton_of(plate: str) -> str:
    return plate.split(" ")[0]


def sold_vehicle_id(db: Session, contract: SalesContract) -> uuid.UUID | None:
    """The sold car's vehicle record; None while it has none (H-10)."""

    if contract.stock_item_id is None:
        return None
    try:
        vehicle = get_stock_item_vehicle(db, tenant_id=contract.tenant_id, stock_item_id=contract.stock_item_id)
    except NotFoundError:
        return None
    return vehicle["vehicleId"]


def vehicle_unknown(contract: SalesContract) -> ConflictError:
    return ConflictError(
        f"The vehicle of contract {contract.contract_number} has no vehicle record yet; its registration waits.",
        details={"reason": "registration_vehicle_unknown"},
    )


def stated_plate(points: Points) -> CarriedPlate | None:
    """What the contract stated last; None when that was no plate, or nothing yet."""

    row = points.get(RegistrationPointCode.PLATES)
    if row is None or row.sent_plate is None or row.sent_plate_from is None:
        return None
    return CarriedPlate(row.sent_plate, row.sent_plate_from)


def carried_plate(
    contract: SalesContract, *, mode: RegistrationMode, points: Points, requested_on: dt.date | None
) -> CarriedPlate | None:
    listed = listed_codes(contract, mode=mode, points=points)
    row = points.get(RegistrationPointCode.PLATES)
    if row is None or row.plate is None or RegistrationPointCode.PLATES not in listed:
        return None
    registered = points.get(RegistrationPointCode.NEW_REGISTRATION_DOC)
    if (
        RegistrationPointCode.NEW_REGISTRATION_DOC in listed
        and registered is not None
        and registered.state is RegistrationPointState.DONE
        and registered.point_date is not None
    ):
        return CarriedPlate(row.plate, registered.point_date)
    if requested_on is None:
        return None
    # The day is taken back after the invoice request: the plate stays from the day the car had it.
    stated = stated_plate(points)
    return stated if stated is not None and stated.plate == row.plate else CarriedPlate(row.plate, requested_on)


def state_plate(
    db: Session,
    *,
    contract: SalesContract,
    mode: RegistrationMode,
    points: Points,
    group_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    move_from: Moves = (),
    typed: bool = False,
    requested_at: dt.datetime | None = None,
    session_factory: Callable[[], Session],
) -> CarriedPlate | None:
    """States the plate the car carries now when it is another than the one stated last, and returns it.
    `typed`: the plate was changed by this very write, so the register is asked even while it waits.
    `requested_at`: the invoice request this call belongs to; else the contract's own.
    `contract` is locked and `points` are its rows; the caller commits, and a refusal leaves nothing."""

    row = points.get(RegistrationPointCode.PLATES)
    if row is None:
        return None
    requested_at = requested_at or contract.invoice_requested_at
    requested_on = swiss_day(requested_at) if requested_at is not None else None
    carried = carried_plate(contract, mode=mode, points=points, requested_on=requested_on)
    stated = stated_plate(points)
    moves: list[dict[str, Any]] = []
    if carried is not None and carried != stated:
        moves = _ask_the_register(db, contract, row, carried, stated, move_from, group_id, session_factory)
    elif carried is None and typed and row.plate is not None:
        waiting = CarriedPlate(row.plate, swiss_today())
        row.plate_move_from = _ask_the_register(
            db, contract, row, waiting, stated, move_from, group_id, session_factory
        ) or None
    if carried == stated:
        return carried

    vehicle_id = sold_vehicle_id(db, contract)
    if vehicle_id is None:
        raise vehicle_unknown(contract)
    row.plate_revision += 1
    row.sent_plate_at = now()
    row.sent_plate = carried.plate if carried is not None else None
    row.sent_plate_from = carried.valid_from if carried is not None else None
    if carried is not None:
        row.plate_move_from = None
    db.flush()
    publish(
        db,
        OutboxEvent(
            event_type=PLATE_RECORDED_EVENT,
            tenant_id=contract.tenant_id,
            producer="sales",
            aggregate_type="sales_contract",
            aggregate_id=contract.id,
            payload={
                **contract_envelope(contract),
                **stock_item_named(contract),
                "vehicleId": str(vehicle_id),
                "groupId": str(group_id),
                "revision": row.plate_revision,
                **(carried.as_payload() if carried is not None else {"plate": None, "canton": None, "validFrom": None}),
                "replaces": stated.as_payload() if stated is not None else None,
                "moveFrom": moves,
                "recordedBy": str(actor_id) if actor_id else None,
                # Tells an older sale's assignment from an entry made in Vehicles before it (ADR-529).
                "invoiceRequestedAt": requested_at.isoformat() if requested_at is not None else None,
            },
        ),
    )
    record_audit_event(
        db,
        entity_type="sales_contract",
        entity_id=contract.id,
        tenant_id=contract.tenant_id,
        action="plate_recorded",
        actor_id=actor_id,
        before={"validFrom": stated.valid_from.isoformat() if stated is not None else None},
        after={
            "validFrom": carried.valid_from.isoformat() if carried is not None else None,
            "corrected": carried is not None and stated is not None,
            "withdrawn": carried is None,
            "movedFromOtherVehicle": bool(moves),
        },
    )
    return carried


def _ask_the_register(
    db: Session,
    contract: SalesContract,
    row: SalesContractRegistrationPoint,
    wanted: CarriedPlate,
    stated: CarriedPlate | None,
    move_from: Moves,
    group_id: uuid.UUID,
    session_factory: Callable[[], Session],
) -> list[dict[str, Any]]:
    """The moves this plate goes with, once the register lets it be recorded; raises its refusals. None
    when no other car has the plate (any more), whatever was answered. Else the answer given now counts,
    or the one kept with the plate; a kept one that no longer fits (the other car's entry changed) is
    asked again, naming the cars as they are. The contract's own assignment of the same plate is not in
    the way: the statement replaces it."""

    vehicle_id = sold_vehicle_id(db, contract)
    if vehicle_id is None:
        raise vehicle_unknown(contract)
    kept = [(uuid.UUID(move["plateId"]), move["version"]) for move in row.plate_move_from or []]
    short_lived = session_factory()

    def ask(moves: Moves) -> None:
        check_plate_handover(
            short_lived,
            group_id=group_id,
            vehicle_id=vehicle_id,
            plate=wanted.plate,
            canton=wanted.canton,
            valid_from=wanted.valid_from,
            move_from=[PlateVersionRef(plate_id, version) for plate_id, version in moves],
            replaces_from=stated.valid_from if stated is not None and stated.plate == wanted.plate else None,
        )

    try:
        try:
            ask([])
            return []
        except ConflictError as question:
            moves = list(move_from) or kept
            if not moves:
                raise
            try:
                ask(moves)
            except ConflictError:
                if move_from:
                    raise
                raise question from None
    finally:
        short_lived.close()
    return [{"plateId": str(plate_id), "version": version} for plate_id, version in moves]
