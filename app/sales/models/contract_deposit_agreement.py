"""SalesContractDepositAgreement (KAN-1376, HO-02; slice H-1b; ADR-408 (1)): a deposit set or
raised after the contract was signed, in a row of its own beside it.

The signed figures (`sales_contract.deposit_amount`, `deposit_due_date`) are frozen with the
contract and never overwritten. What the seller agrees with the buyer afterwards is a new row per
change; the latest is what the garage asks for now (`services/contract_deposit.agreed_deposit`).
A row is a record of its moment — who agreed it, by the name as it stood, and when — so the
database refuses UPDATE and DELETE (ADR-276).

It records a request, never money: no payment, no «received» mark, no event (ADR-408 (3)).
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import DECIMAL, Date, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.append_only import refuse_changes_on
from app.core.base import PrimaryKeyMixin, TenantScopedMixin, utcnow
from app.core.types import GUID, UTCDateTime
from app.db import Base


class SalesContractDepositAgreement(PrimaryKeyMixin, TenantScopedMixin, Base):
    __tablename__ = "sales_contract_deposit_agreement"
    __table_args__ = (Index("ix_sales_contract_deposit_agreement_contract", "tenant_id", "contract_id"),)

    contract_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    # The whole amount asked for now, never the difference to the signed one.
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    due_date: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    agreed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    agreed_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User). No DB-level FK."
    )
    agreed_by_label: Mapped[str | None] = mapped_column(String(200), nullable=True)


refuse_changes_on(SalesContractDepositAgreement.__table__)  # type: ignore[arg-type]
