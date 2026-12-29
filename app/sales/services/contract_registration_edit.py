"""The writes of a sold car's registration («Einlösung»; KAN-1378, HO-04; slice H-6, H-7, H-10;
ADR-408 (1)), on a signed contract only (409 `contract_not_signed`), at any time while it is one.

- `edit_registration` — who registers, «Halter, falls abweichend» and the remark, under the
  registration's own `If-Match` (0 while it has no row).
- `save_point` — one point, whole, under the point's own `If-Match` (0 while it has no row). Two
  people saving two points wait for each other and both go through; the same point saved twice
  from one reading is a stale-version 409.
- `enter_plate` — the plate typed in «Rechnung anfordern» while the list has none (KAN-1379).

None moves the contract's version. The one fact another context reads is the plate the car carries:
each write that may change it ends in `contract_plate.state_plate`, which states it when it did.

Lock order (sales.md: offer → contract → deal): the keeper's attach lock (ADR-135), the contract's
row, the registration's rows, then the deal row through `upsert_deal_projection`.

Both are audited on the contract (`registration_changed`, `registration_point_changed`; before and
after), so the log keeps a tick and its take-back, each with who and when.
"""

import datetime as dt
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy.orm import Session

from app.contact.public import ContactLifecycleStatus, get_contact_or_404, resolve_live_contact_id
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import ConflictError, UnprocessableEntityError
from app.sales.models.contract import SalesContract
from app.sales.models.contract_registration import (
    RegistrationMode,
    RegistrationPlateKind,
    RegistrationPointCode,
    RegistrationPointState,
    SalesContractRegistration,
    SalesContractRegistrationPoint,
)
from app.sales.services import contract_plate
from app.sales.services.contact_attach_lock import lock_contact_for_attach
from app.sales.services.contract_handover import require_signed
from app.sales.services.contract_registration import Points, listed_codes, mode_of, points_of, registration_of
from app.sales.services.deal_projection import upsert_deal_projection
from app.sales.services.invoice_handover import HandoverPlate, swiss_today
from app.sales.services.offer import resolve_contact_label
from app.sales.services.versions import actor_label
from app.vehicle.public import normalise_kontrollschild

# The points whose day says when they were done («eingelöst am», «mitgegeben am»): done needs the
# day, never a future one, and an open or «entfällt» point has none.
DAY_OF_DONE = frozenset({RegistrationPointCode.NEW_REGISTRATION_DOC, RegistrationPointCode.BUYER_PAPERS_GIVEN})
_WITH_DATE = DAY_OF_DONE | {RegistrationPointCode.INSURANCE, RegistrationPointCode.MFK}
# The points at which a plate may start on the car, so the register can ask about another car there.
_WITH_MOVE = frozenset({RegistrationPointCode.PLATES, RegistrationPointCode.NEW_REGISTRATION_DOC})


@dataclass(frozen=True)
class PointInput:
    """A point as the user leaves it; a field the point does not have stays empty."""

    state: RegistrationPointState
    date: dt.date | None = None
    insurer: str | None = None
    plate_kind: RegistrationPlateKind | None = None
    previous_document_received: bool = False
    plate: str | None = None
    canton: str | None = None
    # False: the caller does not know the field, and the plate stays as it is.
    plate_sent: bool = False
    move_from: Sequence[tuple[uuid.UUID, int]] = ()


def edit_registration(
    db: Session,
    *,
    contract: SalesContract,
    group_id: uuid.UUID,
    if_match: int,
    changes: dict[str, Any],
    actor_id: uuid.UUID | None,
    session_factory: Callable[[], Session],
) -> SalesContractRegistration | None:
    """Only the fields in `changes` (`mode`, `keeper_contact_id`, `remark`) move; what is so already
    writes nothing. The caller takes the new keeper's attach lock, then loads `contract`
    `for_update`. «Ohne Einlösung» takes a stated plate back, and leaving it states it again."""

    require_signed(contract)
    registration = registration_of(db, contract, for_update=True)
    check_version(
        registration.version if registration is not None else 0, if_match, entity_name="SalesContractRegistration"
    )
    before = _registration_snapshot(registration)
    row = registration or SalesContractRegistration(
        tenant_id=contract.tenant_id,
        contract_id=contract.id,
        mode=RegistrationMode.GARAGE,
        created_by=actor_id,
        version=0,
    )
    if "mode" in changes:
        row.mode = changes["mode"]
    if "remark" in changes:
        row.remark = changes["remark"]
    if "keeper_contact_id" in changes and changes["keeper_contact_id"] != row.keeper_contact_id:
        _set_keeper(db, contract=contract, group_id=group_id, row=row, contact_id=changes["keeper_contact_id"])
    after = _registration_snapshot(row)
    if after == before:
        return registration
    if registration is None:
        db.add(row)
    row.updated_by = actor_id
    row.version += 1
    db.flush()
    _audit(db, contract, "registration_changed", actor_id=actor_id, before=before, after=after)
    if after["mode"] != before["mode"]:
        contract_plate.state_plate(
            db, contract=contract, mode=row.mode, points=points_of(db, contract), group_id=group_id,
            actor_id=actor_id, session_factory=session_factory,
        )
    upsert_deal_projection(db, contract=contract)
    db.commit()
    db.refresh(row)
    return row


def _set_keeper(
    db: Session,
    *,
    contract: SalesContract,
    group_id: uuid.UUID,
    row: SalesContractRegistration,
    contact_id: uuid.UUID | None,
) -> None:
    """The keeper is a contact of the group, never the buyer (empty means the buyer keeps the car)
    and never a merged record (a stale search; KAN-656). «Nicht kontaktieren» is no reason to
    refuse: naming who the car is registered on contacts nobody."""

    if contact_id is None:
        row.keeper_contact_id = row.keeper_label = row.keeper_label_refreshed_at = None
        return
    lock_contact_for_attach(db, contact_id)  # re-entrant: the route took it before its row lock
    contact = get_contact_or_404(db, group_id, contact_id)
    if contact.lifecycle_status == ContactLifecycleStatus.MERGED:
        survivor_id = resolve_live_contact_id(db, group_id=group_id, contact_id=contact.id)
        raise ConflictError(
            f"Contact {contact.contact_number} has been merged into another; name the contact it was merged into.",
            details={"reason": "registration_keeper_merged", "mergedIntoContactId": str(survivor_id) if survivor_id else None},
        )
    if contact.id == contract.contact_id:
        raise UnprocessableEntityError(
            "The buyer is the keeper already; name a keeper only when it is somebody else.",
            details={"reason": "registration_keeper_is_buyer"},
        )
    row.keeper_contact_id = contact.id
    row.keeper_label = resolve_contact_label(contact)
    row.keeper_label_refreshed_at = utcnow()


def save_point(
    db: Session,
    *,
    contract: SalesContract,
    group_id: uuid.UUID,
    code: RegistrationPointCode,
    if_match: int,
    point: PointInput,
    actor_id: uuid.UUID | None,
    session_factory: Callable[[], Session],
) -> None:
    """`contract` is loaded `for_update` by the caller: the points of one contract are saved one
    after the other, each against its own version."""

    require_signed(contract)
    points = points_of(db, contract)
    row = points.get(code)
    check_version(row.version if row is not None else 0, if_match, entity_name="SalesContractRegistrationPoint")
    mode = mode_of(registration_of(db, contract))
    added_by_hand = code is RegistrationPointCode.MFK and mode is RegistrationMode.GARAGE
    if not added_by_hand:
        _require_listed(contract, code, mode=mode, points=points)
    if contract_plate.sold_vehicle_id(db, contract) is None:
        raise contract_plate.vehicle_unknown(contract)
    point = _judged(code, point, plate_so_far=row.plate if row is not None else None)
    typed = point.plate != (row.plate if row is not None else None)
    unchanged = not typed and _point_snapshot(code, row) == _point_snapshot(code, point)
    if unchanged and (row is not None or not added_by_hand):
        return
    points[code] = _write_point(db, contract, code, row, point, actor_id=actor_id, plate_changed=typed)
    if code in _WITH_MOVE:
        contract_plate.state_plate(
            db, contract=contract, mode=mode, points=points, group_id=group_id, actor_id=actor_id,
            move_from=point.move_from, typed=typed, session_factory=session_factory,
        )
    upsert_deal_projection(db, contract=contract)
    db.commit()


def enter_plate(
    db: Session, *, contract: SalesContract, points: dict[RegistrationPointCode, SalesContractRegistrationPoint],
    mode: RegistrationMode, typed: HandoverPlate, actor_id: uuid.UUID | None,
) -> bool:
    """«Rechnung anfordern» names the plate the list does not have yet: it goes on the list, where it is
    corrected from then on. True when it was new there. Another plate than the one on the list is refused
    (409 `invoice_plate_already_set`): it has one editor. Typing one answers «entfällt» and «kein Schild».
    The caller holds the contract's row, states the plate and commits."""

    code = RegistrationPointCode.PLATES
    _require_listed(contract, code, mode=mode, points=points)
    _, plate = normalise_kontrollschild(canton=typed.canton, plate=typed.plate)
    row = points.get(code)
    if row is not None and row.plate is not None:
        if row.plate == plate:
            return False
        raise ConflictError(
            f"Contract {contract.contract_number} already names the plate its vehicle leaves with.",
            details={"reason": "invoice_plate_already_set"},
        )
    kind = row.plate_kind if row is not None else None
    closed = row is not None and row.state is RegistrationPointState.NOT_APPLICABLE
    point = PointInput(
        state=RegistrationPointState.OPEN if row is None or closed else row.state,
        plate_kind=None if kind is RegistrationPlateKind.NONE else kind,
        previous_document_received=row.previous_document_received if row is not None else False,
        plate=plate,
    )
    points[code] = _write_point(db, contract, code, row, point, actor_id=actor_id, plate_changed=True)
    upsert_deal_projection(db, contract=contract)
    return True


def _require_listed(
    contract: SalesContract, code: RegistrationPointCode, *, mode: RegistrationMode, points: Points
) -> None:
    if code not in listed_codes(contract, mode=mode, points=points):
        raise ConflictError(
            f"The point {code.value} is not on the registration list of contract {contract.contract_number}.",
            details={"reason": "registration_point_not_listed", "code": code.value},
        )


def _write_point(
    db: Session,
    contract: SalesContract,
    code: RegistrationPointCode,
    row: SalesContractRegistrationPoint | None,
    point: PointInput,
    *,
    actor_id: uuid.UUID | None,
    plate_changed: bool,
) -> SalesContractRegistrationPoint:
    """The row as `point` says, with its audit row; the caller commits."""

    before = _point_snapshot(code, row)
    if row is None:
        row = SalesContractRegistrationPoint(
            tenant_id=contract.tenant_id, contract_id=contract.id, code=code, created_by=actor_id, version=0,
            state=RegistrationPointState.OPEN,
        )
        db.add(row)
    if point.state is not row.state:
        closed = point.state is not RegistrationPointState.OPEN
        row.closed_at = utcnow() if closed else None
        row.closed_by = actor_id if closed else None
        row.closed_by_label = actor_label(db, actor_id) if closed else None
    row.state = point.state
    row.point_date = point.date
    row.insurer = point.insurer
    row.plate_kind = point.plate_kind
    row.previous_document_received = point.previous_document_received
    if plate_changed:
        row.plate, row.plate_move_from = point.plate, None
    row.updated_by = actor_id
    row.version += 1
    db.flush()
    after = _point_snapshot(code, row)
    if code is RegistrationPointCode.PLATES:
        after["plateChanged"] = plate_changed
    _audit(db, contract, "registration_point_changed", actor_id=actor_id, before=before, after=after)
    return row


def _judged(code: RegistrationPointCode, point: PointInput, *, plate_so_far: str | None) -> PointInput:
    """The point with the fields it has. A field of another point is refused; the previous car's
    Fahrzeugausweis goes with the buyer's own plate and falls away with it, the day of a point that
    is not done falls away with the tick, and the plate with «entfällt» and «kein Schild»."""

    plates = code is RegistrationPointCode.PLATES
    foreign = [
        name
        for name, given, has in (
            ("date", point.date is not None, code in _WITH_DATE),
            ("insurer", point.insurer is not None, code is RegistrationPointCode.INSURANCE),
            ("plateKind", point.plate_kind is not None, plates),
            ("previousDocumentReceived", point.previous_document_received, plates),
            ("plate", point.plate is not None, plates),
            ("moveFrom", bool(point.move_from), code in _WITH_MOVE),
        )
        if given and not has
    ]
    if foreign:
        raise UnprocessableEntityError(
            f"The point {code.value} has no {', '.join(foreign)}.",
            details={"reason": "registration_field_not_of_point", "code": code.value, "fields": foreign},
        )
    date = point.date
    if code in DAY_OF_DONE:
        if point.state is not RegistrationPointState.DONE:
            date = None
        elif date is None:
            raise UnprocessableEntityError(
                f"The point {code.value} is done on a day; none is given.",
                details={"reason": "registration_day_missing", "code": code.value},
            )
        elif date > swiss_today():
            raise UnprocessableEntityError(
                f"The point {code.value} cannot be done on a future day.",
                details={"reason": "registration_day_future", "code": code.value, "date": date.isoformat()},
            )
    plate = plate_so_far
    if point.plate_sent:
        plate = None
        if point.plate is not None and point.canton is not None:
            _, plate = normalise_kontrollschild(canton=point.canton, plate=point.plate)
    if point.state is RegistrationPointState.NOT_APPLICABLE or point.plate_kind is RegistrationPlateKind.NONE:
        plate = None
    return replace(
        point,
        date=date,
        previous_document_received=point.previous_document_received
        and point.plate_kind is RegistrationPlateKind.OWN,
        plate=plate,
    )


def _registration_snapshot(registration: SalesContractRegistration | None) -> dict[str, Any]:
    if registration is None:
        return {"mode": RegistrationMode.GARAGE.value, "keeperContactId": None, "remark": None}
    keeper = registration.keeper_contact_id
    return {
        "mode": registration.mode.value,
        "keeperContactId": str(keeper) if keeper is not None else None,
        "remark": registration.remark,
    }


def _point_snapshot(
    code: RegistrationPointCode, point: SalesContractRegistrationPoint | PointInput | None
) -> dict[str, Any]:
    """What the log keeps of a point: the plate's kind and that there is one, never a plate (ADR-408 (2))."""

    if point is None:
        point = PointInput(state=RegistrationPointState.OPEN)
    date = point.date if isinstance(point, PointInput) else point.point_date
    snapshot: dict[str, Any] = {"code": code.value, "state": point.state.value}
    if code in _WITH_DATE:
        snapshot["date"] = date.isoformat() if date is not None else None
    if code is RegistrationPointCode.INSURANCE:
        snapshot["insurer"] = point.insurer
    if code is RegistrationPointCode.PLATES:
        snapshot["plateKind"] = point.plate_kind.value if point.plate_kind is not None else None
        snapshot["previousDocumentReceived"] = point.previous_document_received
        snapshot["plateSet"] = point.plate is not None
    return snapshot


def _audit(
    db: Session,
    contract: SalesContract,
    action: str,
    *,
    actor_id: uuid.UUID | None,
    before: dict[str, Any],
    after: dict[str, Any],
) -> None:
    record_audit_event(
        db,
        entity_type="sales_contract",
        entity_id=contract.id,
        tenant_id=contract.tenant_id,
        action=action,
        actor_id=actor_id,
        before=before,
        after=after,
    )
