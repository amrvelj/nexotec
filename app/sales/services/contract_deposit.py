"""The deposit agreed on a contract (KAN-1376, HO-02; slice H-1, H-1b; ADR-408) — its rules, once.

«Anzahlung» is what the buyer agrees to pay the garage before the handover; «zahlbar bis» its
optional due day. The amount is free: no setting suggests or asks for one. It is no price — it is
never deducted from «Zu bezahlen», which only limits it — and no leasing down payment. Nexotec
records what was agreed, never that money came in, and nothing waits for it (H-4).

- A pending contract's two fields are edited through `deal_editing` (ADR-083). Every edit that
  moves the deposit or the price it is limited by ends in `require_deposit_within_payable`, called
  where `payable` is written, so a price, a trade-in, a line or a car cannot leave a deposit above
  what is left to pay. The day is judged when the deposit is edited, not on an unrelated edit.
- `require_valid_deposit` judges both again at «Vertrag bestätigen», before the confirmation
  reserves anything.
- After signing both stay as they are; `contract_handover.agree_deposit` adds a row beside them.
  `agreed_deposit` answers what the garage asks for now.
"""

import datetime as dt
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import UnprocessableEntityError
from app.sales.models.contract import SalesContract
from app.sales.models.contract_deposit_agreement import SalesContractDepositAgreement
from app.sales.models.offer import SalesOffer
from app.sales.services.invoice_handover import swiss_today

DEPOSIT_FIELDS = frozenset({"deposit_amount", "deposit_due_date"})


@dataclass(frozen=True)
class AgreedDeposit:
    """What is asked for now. `agreed_at` and `agreed_by_label` are set when it was agreed after
    signing; without them it is the contract's own figure."""

    amount: Decimal | None
    due_date: dt.date | None
    agreed_at: dt.datetime | None = None
    agreed_by_label: str | None = None


def agreed_deposit(db: Session, contract: SalesContract) -> AgreedDeposit:
    """The latest agreement after signing, whole, else the contract's own figures: an agreement
    without a due day has none, whatever day was signed."""

    latest = db.scalars(
        select(SalesContractDepositAgreement)
        .where(
            SalesContractDepositAgreement.tenant_id == contract.tenant_id,
            SalesContractDepositAgreement.contract_id == contract.id,
        )
        .order_by(SalesContractDepositAgreement.agreed_at.desc(), SalesContractDepositAgreement.id.desc())
        .limit(1)
    ).first()
    if latest is None:
        return AgreedDeposit(amount=contract.deposit_amount, due_date=contract.deposit_due_date)
    return AgreedDeposit(
        amount=latest.amount,
        due_date=latest.due_date,
        agreed_at=latest.agreed_at,
        agreed_by_label=latest.agreed_by_label,
    )


def is_overdue(due_date: dt.date | None) -> bool:
    """Due before today in Switzerland; on the day itself it is still in time. The Sales list works
    the same out in SQL (`SalesDeal.deposit_overdue`)."""

    return due_date is not None and due_date < swiss_today()


def complete_deposit_changes(changes: dict[str, Any]) -> None:
    """A PATCH that takes the amount off takes its due day with it, unless it names one (refused)."""

    if "deposit_amount" in changes and changes["deposit_amount"] is None:
        changes.setdefault("deposit_due_date", None)


def require_deposit_within_payable(deal: SalesOffer | SalesContract) -> None:
    """422 `deposit_above_payable` where the deposit is more than is left to pay, or nothing is
    (no price yet, or the trade-in covers it). An offer has no deposit."""

    if isinstance(deal, SalesContract):
        _require_within(deal, deal.deposit_amount)


def require_valid_deposit(contract: SalesContract) -> None:
    """Every rule of a deposit, as it stands on the contract."""

    require_deposit(contract, amount=contract.deposit_amount, due_date=contract.deposit_due_date)


def require_deposit(contract: SalesContract, *, amount: Decimal | None, due_date: dt.date | None) -> None:
    """The one judgement of an amount and its due day, before signing and after it."""

    if amount is None and due_date is not None:
        raise UnprocessableEntityError(
            "A due day needs a deposit amount.", details={"reason": "deposit_due_date_without_amount"}
        )
    _require_within(contract, amount)
    if due_date is not None and is_overdue(due_date):
        raise UnprocessableEntityError(
            "The deposit's due day is in the past.",
            details={"reason": "deposit_due_date_past", "dueDate": due_date.isoformat()},
        )


def _require_within(contract: SalesContract, amount: Decimal | None) -> None:
    payable = contract.payable
    if amount is not None and (payable is None or amount > payable):
        raise UnprocessableEntityError(
            f"The deposit of contract {contract.contract_number} is above what is left to pay.",
            details={
                "reason": "deposit_above_payable",
                "depositAmount": str(amount),
                "payable": str(payable) if payable is not None else None,
            },
        )


def new_agreement(
    contract: SalesContract,
    *,
    amount: Decimal,
    due_date: dt.date | None,
    actor_id: uuid.UUID | None,
    actor_label: str | None,
) -> SalesContractDepositAgreement:
    """What is agreed on a signed contract, judged: within «Zu bezahlen» and never less than was
    signed — the contract stands (422 `deposit_below_signed`)."""

    require_deposit(contract, amount=amount, due_date=due_date)
    if contract.deposit_amount is not None and amount < contract.deposit_amount:
        raise UnprocessableEntityError(
            f"Contract {contract.contract_number} was signed with a higher deposit.",
            details={"reason": "deposit_below_signed", "signedAmount": str(contract.deposit_amount)},
        )
    return SalesContractDepositAgreement(
        tenant_id=contract.tenant_id,
        contract_id=contract.id,
        amount=amount,
        due_date=due_date,
        agreed_by=actor_id,
        agreed_by_label=actor_label,
    )
