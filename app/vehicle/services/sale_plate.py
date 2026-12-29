"""The plate a sold car leaves with, as its contract states it (KAN-1379; FR-S-16, FR-S-29, ADR-039).

Sales publishes `sales.contract.plate_recorded` in the transaction that stores «eingelöst am» or the
plate. Each fact states what the car should carry because of this contract, whole: `plate`, `canton`
and `validFrom`, all null when it should carry none any more, and `replaces`, what the fact before it
had stated. `revision` numbers them per contract; `moveFrom` are the other cars' assignments the user
agreed to move the plate from, at the versions they saw.

`apply_sale_plate` brings the register there. A correction says the plate before it was typed wrong,
so that assignment was never true: it is voided (its last day before its first), not ended as a plate
the car gave back. The wrong plate is then free the same day, and the car carries one plate, not two
until midnight. What is taken back is only the assignment this contract recorded (`vehicle_sale_plate`
remembers it), and only while it is still open: somebody who ended it in Vehicles knew better. A plate
somebody entered in Vehicles is never taken back, also when the contract states the same one.

The latest statement wins. A lower or equal revision changes nothing, so a redelivery and a late
older fact are the same no-op, and a skipped fact loses nothing.

Every other refusal of the register is raised: the event is retried and, still refused, dead-lettered,
and the alarm brings the plate to a person (rule 10). That is so when the plate went to another car
after the user agreed to the move.

`record_plate_on_invoice_requested` (`plate_handover.py`) keeps serving the facts published before
KAN-1379, which carried the plate; `remember_first_plate` is its half here. Such a contract's first
numbered statement (`revision` 1) already replaces one: its `invoiceRequestedAt`, a time with its
offset, tells the sale's assignment from an entry made in Vehicles, which was there before the request
(`_replaced_assignment`).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import ConflictError
from app.core.outbox_model import OutboxMessage
from app.core.uuid7 import uuid7
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.models.sale_plate import VehicleSalePlate
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services.merge import resolve_merged_id
from app.vehicle.services.plate import (
    PlateVersionRef,
    assignments_named,
    lock_for_replacement,
    record_plate,
    sale_assignment_from,
    void_assignment,
)

EVENT_TYPE = "sales.contract.plate_recorded"


@dataclass(frozen=True)
class StatedPlate:
    plate: str
    canton: str
    valid_from: dt.date


@dataclass(frozen=True)
class SalePlateFact:
    """What a contract says its car carries: `stated` None for no plate."""

    tenant_id: uuid.UUID
    contract_id: uuid.UUID
    contract_number: str | None
    group_id: uuid.UUID
    vehicle_id: uuid.UUID
    revision: int
    stated: StatedPlate | None
    replaces: StatedPlate | None
    move_from: Sequence[PlateVersionRef]
    actor_id: uuid.UUID | None
    occurred_at: dt.datetime
    invoice_requested_at: dt.datetime | None


def remember_first_plate(
    db: Session, *, tenant_id: uuid.UUID, contract_id: uuid.UUID, contract_number: str | None, occurred_at: dt.datetime
) -> VehicleSalePlate | None:
    """The contract's row, new and at revision 0, for the plate an old `invoice_requested` carried; None
    when the contract was seen before: a newer statement was applied first and stands."""

    row, created = _locked_row(
        db, tenant_id=tenant_id, contract_id=contract_id, contract_number=contract_number, occurred_at=occurred_at
    )
    return row if created else None


def _locked_row(
    db: Session, *, tenant_id: uuid.UUID, contract_id: uuid.UUID, contract_number: str | None, occurred_at: dt.datetime
) -> tuple[VehicleSalePlate, bool]:
    """The contract's row, locked, and whether this made it. Created with an `INSERT … ON CONFLICT DO
    NOTHING`, so two workers with two facts of one contract wait for each other here, before either
    takes a plate or a car."""

    insert = postgresql_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    now = utcnow()
    created = db.execute(
        insert(VehicleSalePlate)
        .values(
            id=uuid7(),
            tenant_id=tenant_id,
            contract_id=contract_id,
            contract_number=contract_number,
            contract_number_refreshed_at=occurred_at if contract_number is not None else None,
            revision=0,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=["tenant_id", "contract_id"])
        .returning(VehicleSalePlate.id)
    ).scalar_one_or_none()
    row = db.scalars(
        select(VehicleSalePlate)
        .where(VehicleSalePlate.tenant_id == tenant_id, VehicleSalePlate.contract_id == contract_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    if contract_number is not None and row.contract_number != contract_number:
        row.contract_number, row.contract_number_refreshed_at = contract_number, occurred_at
    return row, created is not None


def apply_sale_plate(db: Session, fact: SalePlateFact) -> None:
    """Brings the register to what the contract states. Flushes only: the harness commits it with the
    processed-event row."""

    row, first_seen = _locked_row(
        db, tenant_id=fact.tenant_id, contract_id=fact.contract_id, contract_number=fact.contract_number,
        occurred_at=fact.occurred_at,
    )
    if fact.revision <= row.revision:
        return
    vehicle_id = resolve_merged_id(db, fact.vehicle_id)
    if db.get(VehicleMdm, vehicle_id) is None:
        raise ValueError(f"{EVENT_TYPE} of contract {fact.contract_id} names vehicle {vehicle_id}, which does not exist.")
    replaced = _replaced_assignment(db, fact, row=row, first_seen=first_seen, vehicle_id=vehicle_id)
    stated = fact.stated
    lock_for_replacement(
        db, group_id=fact.group_id, vehicle_id=vehicle_id, replaced=replaced,
        plate=(stated.canton, stated.plate) if stated is not None else None,
    )
    if resolve_merged_id(db, vehicle_id) != vehicle_id:
        # Merged away while this waited for the locks: the next attempt names the survivor.
        raise ConflictError("The vehicle record was merged meanwhile.", details={"reason": "vehicle_merged"})

    if replaced is not None and stated is not None and _says(replaced, vehicle_id, stated):
        # Stated again as it stands: nothing was typed wrong.
        row.plate_id, row.revision, row.updated_at = replaced.id, fact.revision, utcnow()
        db.flush()
        return
    if replaced is not None and replaced.valid_to is None:
        void_assignment(
            db, replaced, actor_id=fact.actor_id, tenant_id=fact.tenant_id,
            reason=f"corrected on contract {fact.contract_number or fact.contract_id}",
        )
    recorded: VehiclePlate | None = None
    if stated is not None:
        try:
            recorded = record_plate(
                db,
                vehicle_id=vehicle_id,
                group_id=fact.group_id,
                recording_tenant_id=fact.tenant_id,
                actor_id=fact.actor_id,
                plate=stated.plate,
                canton=stated.canton,
                valid_from=stated.valid_from,
                move_from=fact.move_from,
            )
        except ConflictError as exc:
            # The car carries it already, by an entry that is not this contract's: nothing to add, and
            # nothing a later correction may take back.
            if (exc.details or {}).get("reason") != "plate_already_on_vehicle":
                raise
    row.plate_id = recorded.id if recorded is not None else None
    row.revision = fact.revision
    row.updated_at = utcnow()
    db.flush()


def _replaced_assignment(
    db: Session, fact: SalePlateFact, *, row: VehicleSalePlate, first_seen: bool, vehicle_id: uuid.UUID
) -> VehiclePlate | None:
    """The assignment this contract recorded before.

    A contract invoiced before KAN-1379 has no row here, and its first numbered statement replaces the
    plate its invoice request carried: the assignment of this Betrieb with that plate on that car from
    that day, recorded since the request. An older one was entered in Vehicles, and the request found it
    there. When a later statement is the first to arrive, the ones before it recorded nothing."""

    if row.plate_id is not None:
        return assignments_named(db, group_id=fact.group_id, plate_ids=[row.plate_id])[0]
    if not first_seen or fact.revision != 1 or fact.replaces is None or fact.invoice_requested_at is None:
        return None
    return sale_assignment_from(
        db, group_id=fact.group_id, recording_tenant_id=fact.tenant_id, vehicle_id=vehicle_id,
        plate=fact.replaces.plate, canton=fact.replaces.canton, valid_from=fact.replaces.valid_from,
        recorded_since=fact.invoice_requested_at,
    )


def _says(assignment: VehiclePlate, vehicle_id: uuid.UUID, stated: StatedPlate) -> bool:
    return assignment.valid_to is None and (
        assignment.vehicle_id, assignment.plate, assignment.canton, assignment.valid_from
    ) == (vehicle_id, stated.plate, stated.canton, stated.valid_from)


def _stated(source: dict) -> StatedPlate | None:
    if not source.get("plate"):
        return None
    return StatedPlate(
        plate=source["plate"], canton=source["canton"], valid_from=dt.date.fromisoformat(source["validFrom"])
    )


def apply_sale_plate_message(db: Session, message: OutboxMessage) -> None:
    """`sales.contract.plate_recorded` as its consumer receives it: the contract is the aggregate, the
    selling Betrieb the message's `tenant_id`."""

    if message.tenant_id is None:
        raise ValueError(f"{EVENT_TYPE} message {message.id} has no tenant_id.")
    payload = message.payload or {}
    recorded_by, invoiced = payload.get("recordedBy"), payload.get("invoiceRequestedAt")
    apply_sale_plate(
        db,
        SalePlateFact(
            tenant_id=message.tenant_id,
            contract_id=message.aggregate_id,
            contract_number=payload.get("contractNumber"),
            group_id=uuid.UUID(payload["groupId"]),
            vehicle_id=uuid.UUID(payload["vehicleId"]),
            revision=int(payload["revision"]),
            stated=_stated(payload),
            replaces=_stated(payload.get("replaces") or {}),
            move_from=[
                PlateVersionRef(uuid.UUID(ref["plateId"]), int(ref["version"])) for ref in payload.get("moveFrom") or []
            ],
            actor_id=uuid.UUID(recorded_by) if recorded_by else None,
            occurred_at=message.occurred_at,
            invoice_requested_at=dt.datetime.fromisoformat(invoiced) if invoiced else None,
        ),
    )
