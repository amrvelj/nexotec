"""«Wieder öffnen» on a contract (KAN-928, FR-S-10; Anto, 2026-12-11, option 1;
ADR-347): a contract cancelled before signing is pending again. Its own module
beside `contract.py` (KAN-617's size ratchet), on the same seam as
`contract_compensation.py`."""

import uuid
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.contact.public import get_contact_or_404
from app.core.audit import record_audit_event
from app.core.concurrency import check_version
from app.core.errors import ConflictError
from app.core.outbox import OutboxEvent, publish
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.services import contract_reservation, ownership
from app.sales.services.contract_events import contract_envelope
from app.sales.services.deal_margin import refresh_reopened_deal
from app.sales.services.deal_projection import upsert_deal_projection
from app.sales.services.offer import refuse_unattachable_contact
from app.sales.services.valuation_carry import commit_carrying, own_session_factory
from app.sales.services.vehicle_change import flag_reopened_deal

_EVENT_PRODUCER = "sales"


def _require_reopenable(contract: SalesContract) -> None:
    if contract.status != ContractStatus.CANCELLED:
        raise ConflictError(
            f"Contract {contract.contract_number} is not cancelled (status '{contract.status.value}') — "
            f"only a cancelled contract can be reopened.",
            details={"reason": "contract_not_cancelled", "status": contract.status.value},
        )
    if contract.signed_at is not None:
        # Anto, 2026-12-11 (KAN-928, option 1): a contract signed and then
        # cancelled stays closed; the seller makes a new contract from the
        # freed offer. Its signature consumed the valuation for good (ADR-066)
        # and its reservation and pipeline facts are history.
        raise ConflictError(
            f"Contract {contract.contract_number} was signed before it was cancelled and stays closed — "
            f"make a new contract.",
            details={"reason": "contract_signed_before_cancel"},
        )


def reopen_contract(
    db: Session,
    *,
    contract: SalesContract,
    version_seen: int,
    group_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    session_factory: Callable[[], Session] | None = None,
) -> SalesContract:
    """KAN-928 (FR-S-10, «Wieder öffnen»; Anto, 2026-12-11, option 1): a
    contract cancelled **before signing** is pending again — editable,
    confirmable, cancellable — and its number, buyer, car, prices and
    trade-in are as they were. A contract signed and then cancelled is
    refused (409 `contract_signed_before_cancel`).

    Row locks in the rule's order, offer → contract (`sales.md`): the
    contract was read without a lock, its offer is locked first, then the
    contract, and If-Match is checked on the row as locked. One live
    contract per offer still holds: the offer must not be cancelled
    (`offer_cancelled`) and must have no other live contract
    (`offer_already_contracted`). The buyer is held to the attach rules again
    (do-not-contact, merged), as on a reopened offer. A seller who can no
    longer act in the Betrieb leaves the contract in the unassigned queue (a
    pending contract is a queue item, `sales.md`). A car price that moved
    while it was cancelled is flagged (ADR-115).

    `reopen_count` rises and every fact from now on carries it
    (`contract_envelope`); `sales.contract.reopened` states the reopen, so
    Stock's projection learns the contract is pending again (ADR-145).
    Audited `sales_contract_reopened`. A trade-in valuation is carried again
    as pending (`commit_carrying`, ADR-131): before the commit, released
    again if the commit fails. So is its stock car (KAN-1588): one another
    contract holds by now refuses the reopen (409 `vehicle_reserved`)."""

    db.flush()
    _require_reopenable(contract)  # on the row as read: refuse before any lock
    if contract.offer_id is not None:
        offer = db.scalar(
            select(SalesOffer)
            .where(SalesOffer.tenant_id == contract.tenant_id, SalesOffer.id == contract.offer_id)
            .with_for_update()
        )
    else:
        offer = None
    db.refresh(contract, with_for_update=True)
    check_version(contract.version, version_seen, entity_name="SalesContract")
    _require_reopenable(contract)

    if offer is not None:
        if offer.status == OfferStatus.CANCELLED or offer.deleted_at is not None:
            raise ConflictError(
                f"{offer.named} is cancelled; contract {contract.contract_number} cannot be reopened "
                f"from it.",
                details={"reason": "offer_cancelled", "offerNumber": offer.offer_number},
            )
        live = db.scalar(
            select(SalesContract.contract_number)
            .where(
                SalesContract.tenant_id == contract.tenant_id,
                SalesContract.offer_id == offer.id,
                SalesContract.id != contract.id,
                SalesContract.status != ContractStatus.CANCELLED,
            )
            .limit(1)
        )
        if live is not None:
            raise ConflictError(
                f"{offer.named} already has contract {live}; contract {contract.contract_number} "
                f"cannot be reopened beside it.",
                details={"reason": "offer_already_contracted", "contractNumber": live},
            )
    if contract.contact_id is not None:
        # A read, no attach: the buyer does not change (as reopen_offer).
        contact = get_contact_or_404(db, group_id, contract.contact_id)
        refuse_unattachable_contact(db, contact=contact, group_id=group_id, host="a contract")

    before = {"status": contract.status.value, "cancelledReason": contract.cancelled_reason}
    contract.status = ContractStatus.PENDING
    contract.cancelled_reason = None
    contract.reopen_count = (contract.reopen_count or 0) + 1
    if contract.owner_user_id is not None and not ownership.can_own(
        db, tenant_id=contract.tenant_id, user_id=contract.owner_user_id
    ):
        ownership.apply_owner(contract, ownership.no_owner())
    contract.updated_by = actor_id
    contract.version += 1
    db.flush()
    flag_reopened_deal(db, deal=contract, reason="sales.contract.reopened")
    refresh_reopened_deal(db, deal=contract, reason="sales.contract.reopened")  # KAN-1067

    record_audit_event(
        db,
        entity_type="sales_contract",
        entity_id=contract.id,
        tenant_id=contract.tenant_id,
        action="sales_contract_reopened",
        actor_id=actor_id,
        before=before,
        after={"status": ContractStatus.PENDING.value, "reopenCount": contract.reopen_count},
    )
    publish(
        db,
        OutboxEvent(
            event_type="sales.contract.reopened",
            tenant_id=contract.tenant_id,
            producer=_EVENT_PRODUCER,
            aggregate_type="sales_contract",
            aggregate_id=contract.id,
            payload={**contract_envelope(contract), "status": ContractStatus.PENDING.value},
        ),
    )
    upsert_deal_projection(db, contract=contract)
    factory = own_session_factory(db, session_factory)
    hold = contract_reservation.take(factory, contract=contract)
    try:
        commit_carrying(
            db, contract=contract, previous_valuation_id=None, actor_id=actor_id, session_factory=session_factory
        )
    except Exception:
        db.rollback()
        contract_reservation.release_unless_named(factory, hold, action="compensate_reopen")
        raise
    db.refresh(contract)
    return contract
