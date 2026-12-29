"""The due date: what is due on one car at one Betrieb (KAN-1529, AS11-01; build slice 11, section
3.1; decisions F-1, F-2; ADR-516).

| What happens | Result | Refused when |
| --- | --- | --- |
| A due date is added by hand: the car, a kind, a date, a mileage or both, «was ansteht» | «offen» | The car is not found; the kind is declined work or a warranty's end (they come from a declined job and from coverage); an own kind is not this Betrieb's or switched off; the car has an open due date of that kind here (409, naming it — check 1209); neither date nor mileage is typed and the kind proposes none (check 1209) |
| … with no date and no mileage typed | The kind's proposal: the day plus its months, the car's last mileage here plus its kilometres (check 1210) | – |
| A due date is changed: date, mileage, «was ansteht» (If-Match) | As typed | It is closed («erledigt», «verworfen»); neither date nor mileage would remain; an old version (409, nothing changes — check 1242) |

**One car at one Betrieb** (F-1): the Betrieb is the token's; another Betrieb's due date is «not
found» to read and to change, its sister's too (check 1224; rule 7). The car is Vehicle's record,
named by its plate (`car_names`), the live record when the id names a merged one. A due date names
no contact (F-1).

**One open per kind** (3.1): checked under the car's lock at this Betrieb and held by the database
(partial unique indexes). A proposed one («vorgeschlagen») is not open and does not count. Declined
work has one per declined job, so it is never refused for another declined job of the car.

**«Now» is a value** (`today`, the Swiss day): the API reads the clock at its edge.

**No fact is published** (ADR-516): nobody outside Aftersales consumes a due date — the car's and
the contact's page ask Aftersales' own route (F-6), the reminder is Aftersales' own send (F-9). A
due date's changes are audited. A fact comes with the first consumer, through the outbox.

The caller (the API) checks the role and the module. Writes commit here.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.due_date import (
    MAX_DUE_MILEAGE,
    NOTE_LENGTH,
    VEHICLE_LABEL_LENGTH,
    DueDateState,
    DueKind,
    ServiceDueDate,
    ServiceDueKind,
)
from app.aftersales.models.service_stay import ServiceStay
from app.aftersales.services import due_kinds
from app.aftersales.services.car_names import name_of_recorded_car
from app.aftersales.services.due_date_rules import propose
from app.aftersales.services.service_order import advisory_lock, lock_order_vehicle
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.vehicle.public import get_vehicle_mdm_or_404, resolve_merged_vehicle_id

ENTITY_TYPE = "service_due_date"
# Declined work comes from a declined job (build slice 5), a warranty's end from coverage (AS11-23).
NOT_BY_HAND: frozenset[DueKind] = frozenset({DueKind.DECLINED_WORK, DueKind.WARRANTY_END})
CLOSED: frozenset[DueDateState] = frozenset({DueDateState.DONE, DueDateState.DISMISSED})
_UNSET: Any = object()
UNSET = _UNSET


@dataclass(frozen=True)
class DueDateInput:
    vehicle_id: uuid.UUID
    kind: DueKind
    own_kind_id: uuid.UUID | None = None
    due_on: dt.date | None = None
    due_mileage: int | None = None
    note: str | None = None


@dataclass(frozen=True)
class DueDateChange:
    """The fields sent; one left `UNSET` keeps its value, `None` empties it."""

    due_on: Any = _UNSET
    due_mileage: Any = _UNSET
    note: Any = _UNSET


def _clean_note(note: str | None) -> str | None:
    cleaned = " ".join((note or "").split())
    if len(cleaned) > NOTE_LENGTH:
        raise UnprocessableEntityError(
            f"«Was ansteht» has at most {NOTE_LENGTH} characters.", details={"reason": "service_due_date_note_too_long"}
        )
    return cleaned or None


def _check_mileage(mileage: int | None) -> None:
    if mileage is not None and not 0 < mileage <= MAX_DUE_MILEAGE:
        raise UnprocessableEntityError(
            f"A due mileage lies between 1 and {MAX_DUE_MILEAGE} km.",
            details={"reason": "service_due_date_mileage_out_of_range", "field": "dueMileage"},
        )


def _refuse_without_when(due_on: dt.date | None, due_mileage: int | None) -> None:
    if due_on is None and due_mileage is None:
        raise UnprocessableEntityError(
            "A due date needs a date, a mileage or both.", details={"reason": "service_due_date_when_required"}
        )


def snapshot(due: ServiceDueDate) -> dict[str, Any]:
    return {
        "vehicleId": str(due.vehicle_id),
        "kind": due.kind.value,
        "ownKindId": str(due.own_kind_id) if due.own_kind_id else None,
        "declinedJobId": str(due.declined_job_id) if due.declined_job_id else None,
        "dueOn": due.due_on.isoformat() if due.due_on else None,
        "dueMileage": due.due_mileage,
        "note": due.note,
        "state": due.state.value,
        "dismissalReason": due.dismissal_reason.value if due.dismissal_reason else None,
    }


# --- reads ------------------------------------------------------------------------------------


def get_due_date_or_404(
    db: Session, *, dealership_id: uuid.UUID, due_date_id: uuid.UUID, lock: bool = False
) -> ServiceDueDate:
    """The Betrieb's own due date; another Betrieb's — a sister's too — is «not found» (check 1224)."""

    stmt = select(ServiceDueDate).where(ServiceDueDate.id == due_date_id, ServiceDueDate.tenant_id == dealership_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    due = db.scalar(stmt)
    if due is None:
        raise NotFoundError(f"Due date {due_date_id} was not found.")
    return due


def due_dates_of_car(db: Session, *, dealership_id: uuid.UUID, vehicle_id: uuid.UUID) -> list[ServiceDueDate]:
    """Every due date of the car at this Betrieb, the earliest day first, then the oldest."""

    return list(
        db.scalars(
            select(ServiceDueDate)
            .where(ServiceDueDate.tenant_id == dealership_id, ServiceDueDate.vehicle_id == vehicle_id)
            .order_by(ServiceDueDate.due_on.asc().nulls_last(), ServiceDueDate.created_at, ServiceDueDate.id)
        )
    )


def own_kinds_of(db: Session, due_dates: list[ServiceDueDate]) -> dict[uuid.UUID, ServiceDueKind]:
    ids = {due.own_kind_id for due in due_dates if due.own_kind_id is not None}
    if not ids:
        return {}
    return {kind.id: kind for kind in db.scalars(select(ServiceDueKind).where(ServiceDueKind.id.in_(ids)))}


def last_mileage_here(db: Session, *, dealership_id: uuid.UUID, vehicle_id: uuid.UUID) -> int | None:
    """The mileage read at the car's latest arrival at this Betrieb (3.5: only its own readings)."""

    return db.scalar(
        select(ServiceStay.arrival_mileage)
        .where(ServiceStay.tenant_id == dealership_id, ServiceStay.vehicle_id == vehicle_id)
        .order_by(ServiceStay.arrived_at.desc(), ServiceStay.id.desc())
        .limit(1)
    )


def _open_of_kind(
    db: Session, *, dealership_id: uuid.UUID, vehicle_id: uuid.UUID, kind: DueKind, own_kind_id: uuid.UUID | None
) -> ServiceDueDate | None:
    stmt = select(ServiceDueDate).where(
        ServiceDueDate.tenant_id == dealership_id,
        ServiceDueDate.vehicle_id == vehicle_id,
        ServiceDueDate.kind == kind,
        ServiceDueDate.state == DueDateState.OPEN,
    )
    if own_kind_id is not None:
        stmt = stmt.where(ServiceDueDate.own_kind_id == own_kind_id)
    return db.scalar(stmt.limit(1))


# --- writes -----------------------------------------------------------------------------------


def _lock_car_here(db: Session, *, dealership_id: uuid.UUID, vehicle_id: uuid.UUID) -> None:
    """The car's merge lock, then its due dates' lock at this Betrieb: «one open per kind» is
    checked under it."""

    lock_order_vehicle(db, vehicle_id)
    advisory_lock(db, f"aftersales.due_dates:{dealership_id}:{vehicle_id}")


def _own_kind(db: Session, *, dealership_id: uuid.UUID, data: DueDateInput) -> ServiceDueKind | None:
    if data.kind is not DueKind.OWN:
        if data.own_kind_id is not None:
            raise UnprocessableEntityError(
                "Only a kind of the garage's own names its kind.",
                details={"reason": "service_due_date_own_kind_unexpected", "field": "ownKindId"},
            )
        return None
    if data.own_kind_id is None:
        raise UnprocessableEntityError(
            "Choose which of the garage's kinds is due.",
            details={"reason": "service_due_date_own_kind_required", "field": "ownKindId"},
        )
    try:
        kind = due_kinds.get_kind_or_404(db, dealership_id=dealership_id, kind_id=data.own_kind_id)
    except NotFoundError:
        raise UnprocessableEntityError(
            "This kind of due date is not one of this business's.",
            details={"reason": "service_due_date_own_kind_unknown", "field": "ownKindId"},
        ) from None
    if not kind.is_active:
        raise ConflictError(
            f"The kind «{kind.name}» is switched off and is offered for no new due date.",
            details={"reason": "service_due_kind_inactive"},
        )
    return kind


def create_due_date(
    db: Session, *, dealership_id: uuid.UUID, actor_id: uuid.UUID | None, data: DueDateInput, today: dt.date
) -> ServiceDueDate:
    """A due date added by hand, «offen». With neither date nor mileage typed, the kind's proposal
    on `today` (check 1210); with no proposal either, refused (check 1209)."""

    if data.kind in NOT_BY_HAND:
        raise UnprocessableEntityError(
            "Declined work and a warranty's end are not added by hand: they come from a declined job and from coverage.",
            details={"reason": "service_due_date_kind_not_by_hand", "field": "kind"},
        )
    note = _clean_note(data.note)
    _check_mileage(data.due_mileage)
    _lock_car_here(db, dealership_id=dealership_id, vehicle_id=data.vehicle_id)
    vehicle_id = resolve_merged_vehicle_id(db, data.vehicle_id)
    record = get_vehicle_mdm_or_404(db, vehicle_id)
    if vehicle_id != data.vehicle_id:
        _lock_car_here(db, dealership_id=dealership_id, vehicle_id=vehicle_id)
    own_kind = _own_kind(db, dealership_id=dealership_id, data=data)

    due_on, due_mileage = data.due_on, data.due_mileage
    if due_on is None and due_mileage is None and own_kind is not None:
        proposal = propose(
            today=today,
            months=own_kind.months,
            kilometres=own_kind.kilometres,
            last_mileage=last_mileage_here(db, dealership_id=dealership_id, vehicle_id=record.id),
        )
        due_on, due_mileage = proposal.due_on, proposal.due_mileage
    _refuse_without_when(due_on, due_mileage)

    existing = _open_of_kind(
        db,
        dealership_id=dealership_id,
        vehicle_id=record.id,
        kind=data.kind,
        own_kind_id=own_kind.id if own_kind else None,
    )
    if existing is not None:
        raise ConflictError(
            "This car already has an open due date of this kind here.",
            details={
                "reason": "service_due_date_kind_open",
                "existingDueDateId": str(existing.id),
                "existingDueOn": existing.due_on.isoformat() if existing.due_on else None,
                "existingDueMileage": existing.due_mileage,
            },
        )

    name = name_of_recorded_car(db, tenant_id=dealership_id, vehicle_id=record.id)
    now = utcnow()
    due = ServiceDueDate(
        tenant_id=dealership_id,
        vehicle_id=record.id,
        vehicle_label=(name.label if name else record.vin)[:VEHICLE_LABEL_LENGTH],
        vehicle_label_refreshed_at=now,
        kind=data.kind,
        own_kind_id=own_kind.id if own_kind else None,
        due_on=due_on,
        due_mileage=due_mileage,
        note=note,
        state=DueDateState.OPEN,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(due)
    db.flush()
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=due.id,
        tenant_id=dealership_id,
        action="service_due_date_created",
        actor_id=actor_id,
        after=snapshot(due),
    )
    db.commit()
    db.refresh(due)
    return due


def change_due_date(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    due_date_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
    change: DueDateChange,
) -> ServiceDueDate:
    """Date, mileage and «was ansteht», with If-Match on the due date's version: an old version is
    refused before anything is touched (check 1242). A closed due date is not changed."""

    due = get_due_date_or_404(db, dealership_id=dealership_id, due_date_id=due_date_id, lock=True)
    check_version(due.version, expected_version, entity_name="Due date")
    if due.state in CLOSED:
        raise ConflictError(
            "This due date is closed and is no longer changed.", details={"reason": "service_due_date_closed"}
        )
    before = snapshot(due)
    due_on = due.due_on if change.due_on is _UNSET else change.due_on
    due_mileage = due.due_mileage if change.due_mileage is _UNSET else change.due_mileage
    _check_mileage(due_mileage)
    _refuse_without_when(due_on, due_mileage)
    note = due.note if change.note is _UNSET else _clean_note(change.note)
    due.due_on, due.due_mileage, due.note = due_on, due_mileage, note
    after = snapshot(due)
    if after == before:
        db.rollback()
        return get_due_date_or_404(db, dealership_id=dealership_id, due_date_id=due_date_id)
    due.version += 1
    due.updated_by = actor_id
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=due.id,
        tenant_id=dealership_id,
        action="service_due_date_changed",
        actor_id=actor_id,
        before=before,
        after=after,
    )
    db.commit()
    db.refresh(due)
    return due
