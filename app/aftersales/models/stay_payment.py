"""The payment recorded at the handover (KAN-1005 criterion 9; ruling 210 of 5.12.2026;
build slice 1, table 3.4, check 52; ADR-276).

With a Kreditsperre the car leaves only once the payment is recorded: the amount, how it
was paid (cash, card, TWINT, transfer), who took it and when. It replaces the bare tick
«Zahlung erhalten» (`service_stay.payment_received`, kept for the stays handed over before:
they read as «recorded as a tick, amount not known»).

A wrong entry is never changed: it is corrected by a new entry with a reason, which names
the entry it corrects (`corrects_payment_id`). An entry is corrected once — the partial
unique index keeps the chain a line — and the latest entry of the chain is what was paid.
The database refuses UPDATE and DELETE on the table (`app.core.append_only`, ADR-276 (2)).

No receipt is printed: the numbered receipt comes with Finance (ruling 210).
"""

import datetime as dt
import enum
import uuid
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Index, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.append_only import refuse_changes_on
from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin
from app.core.enum_type import StoredEnum
from app.core.types import GUID, UTCDateTime
from app.db import Base

PAYMENT_LABEL_LENGTH = 200
CORRECTION_REASON_LENGTH = 500


class PaymentMethod(str, enum.Enum):
    """How the customer paid at the handover (ruling 210)."""

    CASH = "cash"
    CARD = "card"
    TWINT = "twint"
    TRANSFER = "transfer"


class ServiceStayPayment(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "service_stay_payment"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_service_stay_payment_amount_positive"),
        # A correction names the entry it corrects and says why; a first entry does neither.
        CheckConstraint(
            "(corrects_payment_id IS NULL) = (correction_reason IS NULL)",
            name="ck_service_stay_payment_correction_reason",
        ),
        CheckConstraint(
            "correction_reason IS NULL OR length(trim(correction_reason)) > 0",
            name="ck_service_stay_payment_correction_reason_not_blank",
        ),
        # An entry is corrected once: the chain of corrections is a line, its last entry what was paid.
        Index(
            "uq_service_stay_payment_corrects",
            "corrects_payment_id",
            unique=True,
            postgresql_where=text("corrects_payment_id IS NOT NULL"),
            sqlite_where=text("corrects_payment_id IS NOT NULL"),
        ),
    )

    stay_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_stay.id"), nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    method: Mapped[PaymentMethod] = mapped_column(StoredEnum(PaymentMethod, length=16), nullable=False)
    # Who took the payment: the user who recorded it at the desk (rule 2), the name as it stood then.
    taken_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    taken_by_label: Mapped[str] = mapped_column(String(PAYMENT_LABEL_LENGTH), nullable=False)
    taken_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    corrects_payment_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("service_stay_payment.id"), nullable=True
    )
    correction_reason: Mapped[str | None] = mapped_column(String(CORRECTION_REASON_LENGTH), nullable=True)


# ADR-276 (2): a payment recorded at a handover is refused UPDATE and DELETE by the database
# (the migration `a7c3e1f05b92` installs the same trigger).
refuse_changes_on(ServiceStayPayment.__table__)  # type: ignore[arg-type]
