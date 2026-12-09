"""«Preisänderung» (KAN-1005 PR-6; slice 2, section 3.7, «A higher price on an accepted line»;
ruling 101, decision 167, check 143; ADR-276, ADR-332).

A higher price per unit on a line of an accepted job is never billed behind the customer's
back: the line keeps the price the customer accepted, and the new price is its own item, asked
like a job. Two append-only tables, refused UPDATE and DELETE by the database (ADR-276):

- `service_order_price_change` — the item as it was raised: the position (and its text as it
  stood), the old price and the new one, each as typed with its VAT rate and the figures per
  unit shown then, the difference per unit, who raised it and when. The new price carries its
  source (typed or a proposed rate), so a yes prices the line exactly as the change was typed.
- `service_order_price_change_answer` — what became of it: accepted or declined (the customer's
  answer at the desk, with the channel, the note, who and when), or withdrawn (the line's price
  changed again, or the line went, before an answer: nobody is asked about a price no longer
  meant).

The state is worked out: no answer → open; else the answer's result. A yes sets the line's price
to the new one; a no leaves the old price, and the difference stays the Betrieb's cost — read
from the declined item (Finance books from it later). An open item stops «Rechnungsbereit»
(`service_order_billing_price_change_open`).
"""

import datetime as dt
import enum
import uuid
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.aftersales.models.service_order import (
    UNIT_PRICE_TYPE,
    VAT_RATE_TYPE,
    AnswerChannel,
    RateSource,
)
from app.core.append_only import refuse_changes_on
from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin
from app.core.enum_type import StoredEnum
from app.core.money import PriceEntry
from app.core.types import GUID, UTCDateTime
from app.db import Base

PRICE_CHANGE_NOTE_LENGTH = 1000


class PriceChangeResult(str, enum.Enum):
    """What became of a «Preisänderung»."""

    ACCEPTED = "accepted"
    DECLINED = "declined"
    # The line's price changed again, or the line went, before an answer.
    WITHDRAWN = "withdrawn"


class ServiceOrderPriceChange(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "service_order_price_change"
    __table_args__ = (
        CheckConstraint("diff_net > 0", name="ck_service_order_price_change_higher"),
    )

    service_order_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order.id"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_order_job.id"), nullable=False)
    position_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True,
        comment="The service_order_position (same context); no FK: the position may go.",
    )
    position_text: Mapped[str] = mapped_column(String(1000), nullable=False)

    # The price the customer accepted, as typed, and per unit as shown then.
    old_unit_price: Mapped[Decimal] = mapped_column(UNIT_PRICE_TYPE, nullable=False)
    old_price_entered: Mapped[PriceEntry] = mapped_column(StoredEnum(PriceEntry, length=8), nullable=False)
    old_vat_rate: Mapped[Decimal] = mapped_column(VAT_RATE_TYPE, nullable=False)
    old_net: Mapped[Decimal] = mapped_column(UNIT_PRICE_TYPE, nullable=False)
    old_gross: Mapped[Decimal] = mapped_column(UNIT_PRICE_TYPE, nullable=False)

    # The new price, as typed or proposed, with its source (check 11).
    new_unit_price: Mapped[Decimal] = mapped_column(UNIT_PRICE_TYPE, nullable=False)
    new_price_entered: Mapped[PriceEntry] = mapped_column(StoredEnum(PriceEntry, length=8), nullable=False)
    new_vat_rate: Mapped[Decimal] = mapped_column(VAT_RATE_TYPE, nullable=False)
    new_net: Mapped[Decimal] = mapped_column(UNIT_PRICE_TYPE, nullable=False)
    new_gross: Mapped[Decimal] = mapped_column(UNIT_PRICE_TYPE, nullable=False)
    new_rate_source: Mapped[RateSource] = mapped_column(StoredEnum(RateSource, length=16), nullable=False)
    new_labour_rate_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True,
        comment="Owned by the platform context (LabourRate.id or LabourRateAgreement.id). No DB-level FK.",
    )
    new_rate_valid_from: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)

    # The difference per unit (new − old), net and gross, as shown.
    diff_net: Mapped[Decimal] = mapped_column(UNIT_PRICE_TYPE, nullable=False)
    diff_gross: Mapped[Decimal] = mapped_column(UNIT_PRICE_TYPE, nullable=False)

    raised_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    raised_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )


class ServiceOrderPriceChangeAnswer(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "service_order_price_change_answer"
    __table_args__ = (
        # The customer's answer comes by a channel; a withdrawal is nobody's answer.
        CheckConstraint(
            "(result = 'withdrawn') = (channel IS NULL)", name="ck_service_order_price_change_answer_channel"
        ),
        CheckConstraint(
            "result <> 'declined' OR (note IS NOT NULL AND length(trim(note)) > 0)",
            name="ck_service_order_price_change_answer_note",
        ),
    )

    service_order_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order.id"), nullable=False, index=True
    )
    # One answer per item: the unique FK keeps it so under two desks at once.
    price_change_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order_price_change.id"), nullable=False, unique=True
    )
    result: Mapped[PriceChangeResult] = mapped_column(StoredEnum(PriceChangeResult, length=16), nullable=False)
    channel: Mapped[AnswerChannel | None] = mapped_column(StoredEnum(AnswerChannel, length=16), nullable=True)
    note: Mapped[str | None] = mapped_column(String(PRICE_CHANGE_NOTE_LENGTH), nullable=True)
    recorded_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )


# ADR-276: both are refused UPDATE and DELETE by the database (the migration installs the same trigger).
refuse_changes_on(ServiceOrderPriceChange.__table__)  # type: ignore[arg-type]
refuse_changes_on(ServiceOrderPriceChangeAnswer.__table__)  # type: ignore[arg-type]
