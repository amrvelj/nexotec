"""A contract holds its stock car from its creation on (KAN-1588; ADR-420; Anto, 2026-12-24), signed or
not, until it is cancelled or names another car.

Every door that gives a contract a stock car (creation, a pending contract's edit, «Wieder öffnen»,
the job for contracts from before the rule) asks Stock through `take`, and confirmation asks again.
Two contexts, two transactions (ADR-047, Pattern B): the reservation commits on a session of its
own, never on the request's, before Sales commits; when Sales' commit then fails, or once the
contract no longer names a car, `release_unless_named` gives that car back.

Lock order: contract → stock item, each on its own session. Postgres cannot see a wait across two
sessions of one request, so the caller ends the request's transaction before it releases anything.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.inventory.public import release, reserve_for_contract
from app.sales.models.contract import ContractStatus, SalesContract

# The same logger contract.py logs under, so the lines keep their place.
logger = logging.getLogger("app.sales.services.contract")

SessionFactory = Callable[[], Session]


@dataclass(frozen=True)
class Hold:
    """One reservation of one contract, as plain values: they outlive a rollback of the request."""

    tenant_id: uuid.UUID
    contract_id: uuid.UUID
    stock_item_id: uuid.UUID
    reservation_id: uuid.UUID


def held_car(contract: SalesContract) -> uuid.UUID | None:
    """The stock car the contract itself reserves. A manual configuration's `stock_item_id`, linked
    after signing, is the ordered car Stock reserved on its own (KAN-158)."""

    return contract.stock_item_id if contract.vehicle_source == "stock" else None


def current_hold(contract: SalesContract) -> Hold | None:
    car = held_car(contract)
    if car is None or contract.reservation_id is None:
        return None
    return Hold(contract.tenant_id, contract.id, car, contract.reservation_id)


def take(session_factory: SessionFactory, *, contract: SalesContract) -> Hold | None:
    """Reserves the contract's stock car and sets `reservation_id` (empty without a stock car). Stock
    answers the reservation this contract already holds, or makes one; a car another contract holds,
    one that left stock or a deleted one is Stock's own 409, and nothing is reserved."""

    car = held_car(contract)
    if car is None:
        contract.reservation_id = None
        return None
    session = session_factory()
    try:
        answer = reserve_for_contract(
            session,
            tenant_id=contract.tenant_id,
            stock_item_id=car,
            contract_id=contract.id,
            # Per car: a contract that changes its car asks for another one under another key.
            idempotency_key=f"sales.contract.reserve:{contract.id}:{car}",
        )
    finally:
        session.close()
    contract.reservation_id = uuid.UUID(answer["reservationId"])
    return Hold(contract.tenant_id, contract.id, car, contract.reservation_id)


def release_unless_named(session_factory: SessionFactory, hold: Hold | None, *, action: str) -> None:
    """Gives the car back unless the contract, as committed, still holds it: under the contract's row
    lock, so a write of the same contract that ran meanwhile (or a commit whose answer was lost) is
    seen. Never raises: what stays reserved is logged, and Stock's nightly sweep frees a car whose
    contract is missing, cancelled or names another car or none (KAN-1587)."""

    if hold is None:
        return
    extra = {
        "contractId": str(hold.contract_id),
        "stockItemId": str(hold.stock_item_id),
        "reservationId": str(hold.reservation_id),
        "action": action,
    }
    guard = session_factory()
    try:
        contract = guard.scalar(
            select(SalesContract)
            .where(SalesContract.tenant_id == hold.tenant_id, SalesContract.id == hold.contract_id)
            .with_for_update()
        )
        if (
            contract is not None
            and contract.status != ContractStatus.CANCELLED
            and held_car(contract) == hold.stock_item_id
        ):
            logger.warning("contract_reservation_kept", extra=extra)
            return
        session = session_factory()
        try:
            release(
                session,
                tenant_id=hold.tenant_id,
                reservation_id=hold.reservation_id,
                idempotency_key=f"sales.contract.release:{hold.contract_id}:{hold.reservation_id}",
            )
        except NotFoundError:
            # Released already, by Stock's consumer of the cancellation or by its sweep.
            logger.warning("contract_reservation_already_released", extra=extra)
        finally:
            session.close()
    except Exception:
        logger.exception("contract_reservation_release_failed", extra=extra)
    finally:
        guard.close()
