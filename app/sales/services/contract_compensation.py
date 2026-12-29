"""A confirmation's compensating action (ADR-047), split from contract.py
so that file stays within the source-size ratchet (KAN-617): when a
confirmation fails after it stamped the trade-in valuation, that is undone
on a session of its own, under the contract's row lock. The car stays: the
contract is still pending, and a pending contract holds its car (ADR-420,
KAN-1588; `contract_reservation.py`).
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.sales.models.contract import SalesContract
from app.valuation.public import revert_valuation_use

# The same logger contract.py logs under, so the compensation log lines keep their name.
logger = logging.getLogger("app.sales.services.contract")


@dataclass(frozen=True)
class ConfirmationIds:
    tenant_id: uuid.UUID
    contract_id: uuid.UUID
    valuation_id: uuid.UUID | None


def compensate_confirmation(
    ids: ConfirmationIds,
    *,
    valuation_newly_used: bool,
    actor_id: uuid.UUID,
    session_factory: Callable[[], Session],
) -> None:
    """ADR-047's compensating action for a confirmation that did not
    complete: revert the trade-in valuation's "used" when this confirmation
    set it and no other signed contract carries it (a signed contract stays
    signed on it even if cancelled — ADR-066), on its own short-lived
    session, like the call it undoes.

    Called from an `except` block, which re-raises the original error: a
    failure here is logged rather than raised, so it never masks why the
    confirmation failed. ADR-047 leaves what stays undone to the nightly
    run: the valuation job reports a "used valuation with no signed contract
    carrying it" (KAN-115).

    KAN-192: by the time this runs, the confirmation's own transaction has
    ended, and with it the contract's row lock. A second confirmation of the
    same contract may have taken the lock meanwhile and committed, with the
    valuation already stamped. So the action runs under the contract's row
    lock, taken here on a session of its own, and not once the contract is
    signed: what a committed confirmation points at is never undone.
    """

    if not valuation_newly_used or ids.valuation_id is None:
        return

    guard = session_factory()
    try:
        try:
            signed_at = guard.scalar(
                select(SalesContract.signed_at)
                .where(SalesContract.tenant_id == ids.tenant_id, SalesContract.id == ids.contract_id)
                .with_for_update()
            )
        except Exception:
            # Without the lock this cannot tell whether a concurrent
            # confirmation committed, so it undoes nothing: the nightly
            # report names what stays done (as above).
            logger.exception(
                "contract_confirm_compensation_failed",
                extra={"contractId": str(ids.contract_id), "action": "lock_contract"},
            )
            return
        if signed_at is not None:
            logger.warning(
                "contract_confirm_compensation_skipped",
                extra={"contractId": str(ids.contract_id), "reason": "confirmed_concurrently"},
            )
            return
        try:
            _revert_use(ids, valuation_id=ids.valuation_id, actor_id=actor_id, session_factory=session_factory)
        except Exception:
            logger.exception(
                "contract_confirm_compensation_failed",
                extra={"contractId": str(ids.contract_id), "action": "revert_valuation_use"},
            )
    finally:
        guard.close()


def _revert_use(
    ids: ConfirmationIds, *, valuation_id: uuid.UUID, actor_id: uuid.UUID, session_factory: Callable[[], Session]
) -> None:
    compensating = session_factory()
    try:
        signed_elsewhere = compensating.scalar(
            select(SalesContract.id)
            .where(
                SalesContract.tenant_id == ids.tenant_id,
                SalesContract.trade_in_valuation_id == valuation_id,
                SalesContract.id != ids.contract_id,
                SalesContract.signed_at.is_not(None),
            )
            .limit(1)
        )
        if signed_elsewhere is None:
            revert_valuation_use(compensating, tenant_id=ids.tenant_id, valuation_id=valuation_id, actor_id=actor_id)
    finally:
        compensating.close()
