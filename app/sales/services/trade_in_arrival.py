"""«Eintausch ist da» (KAN-1566, UIR-37; PRD Sales v2 FR-S-33; Anto, 2026-12-23): a confirmed contract
says that its trade-in is in the house, since when, and how that was noted.

`note` is the only writer of the four fields, for each of the three ways: the seller's click
(`note_by_seller`), «Rechnung anfordern» at the latest (`request_invoice`, in the request's own
transaction, refusing nothing), and the handover record once it is built (ADR-405 (4)). Only the
seller's own note can be taken back.

Each write is audited on the contract and publishes its fact in the same transaction:
`sales.contract.trade_in_received` (the purchase of the trade-in is due from then on) and
`sales.contract.trade_in_received_taken_back`. Neither names a person or an amount.
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.errors import ConflictError
from app.core.outbox import OutboxEvent, publish
from app.sales.models.contract import ContractStatus, SalesContract, TradeInReceivedSource
from app.sales.services.contract_events import contract_envelope
from app.sales.services.invoice_handover import swiss_day
from app.sales.services.priced_deal import has_trade_in
from app.sales.services.versions import actor_label


def _publish(db: Session, contract: SalesContract, event_type: str, payload: dict[str, Any]) -> None:
    publish(
        db,
        OutboxEvent(
            event_type=event_type,
            tenant_id=contract.tenant_id,
            producer="sales",
            aggregate_type="sales_contract",
            aggregate_id=contract.id,
            payload={**contract_envelope(contract), **payload},
        ),
    )


def _write(
    db: Session,
    contract: SalesContract,
    *,
    at: dt.datetime | None,
    source: TradeInReceivedSource | None,
    actor_id: uuid.UUID | None,
    action: str,
) -> None:
    def snapshot() -> dict[str, str | None]:
        noted, how = contract.trade_in_received_at, contract.trade_in_received_source
        return {
            "tradeInReceivedAt": noted.isoformat() if noted is not None else None,
            "tradeInReceivedSource": how.value if how is not None else None,
        }

    before = snapshot()
    contract.trade_in_received_at = at
    contract.trade_in_received_source = source
    contract.trade_in_received_by = actor_id if at is not None else None
    contract.trade_in_received_by_label = actor_label(db, actor_id) if at is not None else None
    record_audit_event(
        db,
        entity_type="sales_contract",
        entity_id=contract.id,
        tenant_id=contract.tenant_id,
        action=action,
        actor_id=actor_id,
        before=before,
        after=snapshot(),
    )


def note(
    db: Session,
    *,
    contract: SalesContract,
    source: TradeInReceivedSource,
    at: dt.datetime,
    actor_id: uuid.UUID | None,
) -> None:
    """Notes the arrival in the caller's transaction, on a contract whose row it holds: no check, no
    version, no commit. The caller knows that the contract has a trade-in and no note yet."""

    _write(db, contract, at=at, source=source, actor_id=actor_id, action="trade_in_received")
    _publish(
        db,
        contract,
        "sales.contract.trade_in_received",
        {
            "contactId": str(contract.contact_id) if contract.contact_id is not None else None,
            "ownerUserId": str(contract.owner_user_id) if contract.owner_user_id is not None else None,
            "receivedOn": swiss_day(at).isoformat(),
            "source": source.value,
            "vehicleLabel": contract.trade_in_label,
        },
    )


def _require_noteable(contract: SalesContract) -> None:
    if contract.status != ContractStatus.CONFIRMED:
        raise ConflictError(
            f"Contract {contract.contract_number} is not confirmed; its trade-in is noted once it is.",
            details={"reason": "contract_not_confirmed", "status": contract.status.value},
        )
    if contract.legacy_transaction_id is not None:
        raise ConflictError(
            f"Contract {contract.contract_number} was migrated from the legacy system, which handled its trade-in.",
            details={"reason": "legacy_sale"},
        )
    if not has_trade_in(contract):
        raise ConflictError(
            f"Contract {contract.contract_number} has no trade-in.", details={"reason": "no_trade_in"}
        )


def _commit(db: Session, contract: SalesContract, actor_id: uuid.UUID | None) -> SalesContract:
    contract.updated_by = actor_id
    contract.version += 1
    db.commit()
    db.refresh(contract)
    return contract


def note_by_seller(db: Session, *, contract: SalesContract, actor_id: uuid.UUID | None) -> SalesContract:
    """The click «Eintausch ist da». `contract` is loaded `for_update` at the version the caller read."""

    _require_noteable(contract)
    if contract.trade_in_received_at is not None:
        raise ConflictError(
            f"The trade-in of contract {contract.contract_number} was already noted as received "
            f"on {contract.trade_in_received_at.isoformat()}.",
            details={
                "reason": "trade_in_already_received",
                "tradeInReceivedAt": contract.trade_in_received_at.isoformat(),
            },
        )
    note(db, contract=contract, source=TradeInReceivedSource.SELLER, at=utcnow(), actor_id=actor_id)
    return _commit(db, contract, actor_id)


def take_back(db: Session, *, contract: SalesContract, actor_id: uuid.UUID | None) -> SalesContract:
    """«Zurücknehmen»: empties a seller's note. `contract` as for `note_by_seller`."""

    _require_noteable(contract)
    if contract.trade_in_received_at is None:
        raise ConflictError(
            f"The trade-in of contract {contract.contract_number} is not noted as received.",
            details={"reason": "trade_in_not_received"},
        )
    if contract.trade_in_received_source is not TradeInReceivedSource.SELLER:
        raise ConflictError(
            f"The trade-in of contract {contract.contract_number} was not noted by a seller, so it stays noted.",
            details={"reason": "trade_in_received_not_by_seller"},
        )
    _write(db, contract, at=None, source=None, actor_id=actor_id, action="trade_in_received_taken_back")
    _publish(db, contract, "sales.contract.trade_in_received_taken_back", {})
    return _commit(db, contract, actor_id)
