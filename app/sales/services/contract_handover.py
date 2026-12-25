"""The agreed handover of a signed contract (KAN-1375, HO-01; slice H-11, A-1; ADR-408 (1)):
the appointment, and the deposit asked for after signing (KAN-1376, HO-02; H-1b).

«Übergabe am» — a day, an optional time and the mark «voraussichtlich» — is set and changed on a
signed contract only (confirmed or invoiced); a pending or cancelled one refuses
(409 `contract_not_signed`). It lives in `sales_contract_handover`, beside the contract, with its
own version: the route takes the handover's `If-Match` (0 while no row exists), never the
contract's, and the contract's version and row stay as they were.

Lock order (sales.md: offer → contract → deal): the contract's row lock first — so a
cancellation and this write run one after the other and a handover is never set on a contract
cancelled meanwhile — then the handover row, then the deal row through `upsert_deal_projection`.

The write is audited on the contract (`handover_scheduled`, before and after). It publishes no
event: no other context reads the appointment (an edit publishes no event, sales.md).

`agree_deposit` takes the same locks and moves the same version: one region, one `If-Match`, so
two sellers agreeing at once do not pass each other. The signed figures stay on the contract; each
change is a new `sales_contract_deposit_agreement` row, audited (`handover_deposit_agreed`). No
event either: a request for money is no fact to publish (ADR-408 (3)).
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.concurrency import check_version
from app.core.errors import ConflictError
from app.sales.models.contract import SIGNED_STATUSES, SalesContract
from app.sales.models.contract_handover import SalesContractHandover
from app.sales.services.contract_deposit import AgreedDeposit, agreed_deposit, new_agreement
from app.sales.services.deal_projection import upsert_deal_projection
from app.sales.services.versions import actor_label


def handover_of(db: Session, contract: SalesContract, *, for_update: bool = False) -> SalesContractHandover | None:
    stmt = select(SalesContractHandover).where(
        SalesContractHandover.tenant_id == contract.tenant_id,
        SalesContractHandover.contract_id == contract.id,
    )
    if for_update:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def _snapshot(handover: SalesContractHandover | None) -> dict[str, Any]:
    if handover is None:
        return {"deliveryDate": None, "deliveryTime": None, "deliveryTentative": False}
    return {
        "deliveryDate": handover.delivery_date.isoformat() if handover.delivery_date else None,
        "deliveryTime": format_time(handover.delivery_time),
        "deliveryTentative": handover.delivery_tentative,
    }


def format_time(value: dt.time | None) -> str | None:
    """«HH:MM», the deal row's and the API's spelling of the time of day."""

    return value.strftime("%H:%M") if value is not None else None


def write_handover(
    db: Session,
    *,
    contract: SalesContract,
    handover: SalesContractHandover | None,
    delivery_date: dt.date | None,
    delivery_time: dt.time | None,
    delivery_tentative: bool,
    actor_id: uuid.UUID | None,
) -> SalesContractHandover:
    """The write and its audit row, in the caller's transaction: no deal row, no commit.
    `handover` is the contract's row, locked by the caller, or None while it has none.
    `set_handover` uses it, and `confirm_contract` when «Vertrag bestätigen» names the
    delivery day (KAN-1563): the row is written in the signing's own transaction."""

    before = _snapshot(handover)
    if handover is None:
        handover = SalesContractHandover(
            tenant_id=contract.tenant_id, contract_id=contract.id, created_by=actor_id, version=0
        )
        db.add(handover)
    handover.delivery_date = delivery_date
    handover.delivery_time = delivery_time
    handover.delivery_tentative = delivery_tentative
    handover.updated_by = actor_id
    handover.version += 1
    db.flush()
    record_audit_event(
        db,
        entity_type="sales_contract",
        entity_id=contract.id,
        tenant_id=contract.tenant_id,
        action="handover_scheduled",
        actor_id=actor_id,
        before=before,
        after=_snapshot(handover),
    )
    return handover


def require_signed(contract: SalesContract) -> None:
    """What lives beside a contract is written while it is signed (confirmed or invoiced) only."""

    if contract.status not in SIGNED_STATUSES:
        raise ConflictError(
            f"Contract {contract.contract_number} is not signed; its handover is agreed once it is.",
            details={"reason": "contract_not_signed", "status": contract.status.value},
        )


def _signed_handover(db: Session, contract: SalesContract, *, if_match: int) -> SalesContractHandover | None:
    """The handover row, locked, of a signed contract, at the version the caller read (0: none)."""

    require_signed(contract)
    handover = handover_of(db, contract, for_update=True)
    check_version(handover.version if handover is not None else 0, if_match, entity_name="SalesContractHandover")
    return handover


def set_handover(
    db: Session,
    *,
    contract: SalesContract,
    if_match: int,
    delivery_date: dt.date | None,
    delivery_time: dt.time | None,
    delivery_tentative: bool,
    actor_id: uuid.UUID | None,
) -> SalesContractHandover:
    """`contract` is loaded `for_update` by the caller. `if_match` is the handover's version,
    0 when the contract has none yet."""

    handover = _signed_handover(db, contract, if_match=if_match)
    handover = write_handover(
        db,
        contract=contract,
        handover=handover,
        delivery_date=delivery_date,
        delivery_time=delivery_time,
        delivery_tentative=delivery_tentative,
        actor_id=actor_id,
    )
    upsert_deal_projection(db, contract=contract)
    db.commit()
    db.refresh(handover)
    return handover


def _deposit_snapshot(deposit: AgreedDeposit) -> dict[str, str | None]:
    return {
        "depositAmount": str(deposit.amount) if deposit.amount is not None else None,
        "depositDueDate": deposit.due_date.isoformat() if deposit.due_date is not None else None,
    }


def agree_deposit(
    db: Session,
    *,
    contract: SalesContract,
    if_match: int,
    amount: Decimal,
    due_date: dt.date | None,
    actor_id: uuid.UUID | None,
) -> SalesContractHandover | None:
    """What the garage asks for from now on. `contract` and `if_match` as for `set_handover`. The
    figures already agreed, sent again, change nothing and write nothing."""

    handover = _signed_handover(db, contract, if_match=if_match)
    before = agreed_deposit(db, contract)
    if (before.amount, before.due_date) == (amount, due_date):
        return handover
    agreement = new_agreement(
        contract, amount=amount, due_date=due_date, actor_id=actor_id, actor_label=actor_label(db, actor_id)
    )
    db.add(agreement)
    if handover is None:
        handover = SalesContractHandover(
            tenant_id=contract.tenant_id, contract_id=contract.id, created_by=actor_id, version=0
        )
        db.add(handover)
    handover.updated_by = actor_id
    handover.version += 1
    db.flush()
    record_audit_event(
        db,
        entity_type="sales_contract",
        entity_id=contract.id,
        tenant_id=contract.tenant_id,
        action="handover_deposit_agreed",
        actor_id=actor_id,
        before=_deposit_snapshot(before),
        after=_deposit_snapshot(AgreedDeposit(amount=amount, due_date=due_date)),
    )
    upsert_deal_projection(db, contract=contract)
    db.commit()
    db.refresh(handover)
    return handover
