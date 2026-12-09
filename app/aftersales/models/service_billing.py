"""«Rechnungsbereit» (KAN-816; build slice 1, sections 3.3 and 3.7, D11).

- `service_order_time_to_bill`: the time to bill of one labour position by time
  — the advisor's choice (the counted time, the counted time without what came
  after a failed check, the offered time, or a typed time), the minutes, who and
  when. While it exists the position's quantity to bill is locked; reopening the
  choice deletes it (the history keeps it), and a clock corrected on the position
  reopens it in the correction's own transaction (decision 81).
- `service_order_billing_package`: the package for the customer, made when
  «Rechnungsbereit» is confirmed — the positions, net, VAT, «Rundung», the
  total, the payment terms. A stored record of what was said: it never changes
  when a rate, a setting or a text changes later. KAN-964 (ADR-278 (5), ruling 207):
  numbered versions per order; taking «Rechnungsbereit» back keeps the version and the
  next «Rechnungsbereit» makes the next one. The database refuses UPDATE and DELETE
  (ADR-276).
- `service_order_billing_withdrawal` (KAN-964, ruling 207): a version taken back — who
  (the name as it stood), when and why. One per version; append-only.
- `service_order_billing_invoice` (KAN-964, ADR-278 (6)): Finance's word that it issued an
  invoice from a version — after it, taking back is refused. Append-only.
"""

from __future__ import annotations

import datetime as dt
import enum
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.aftersales.models.service_order import LABEL_LENGTH, OrderPaymentTerms
from app.core.append_only import refuse_changes_on
from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin
from app.core.enum_type import StoredEnum
from app.core.types import GUID, UTCDateTime
from app.db import Base

MINUTES_TYPE = Numeric(9, 2)
AMOUNT_TYPE = Numeric(12, 2)


class TimeToBillChoice(str, enum.Enum):
    """Table 3.3, «choose the time to bill» (decisions 68, 73; ruling 179)."""

    COUNTED = "counted"
    COUNTED_BEFORE_FAIL = "counted_before_fail"
    OFFERED = "offered"
    TYPED = "typed"


class PaymentTermsSource(str, enum.Enum):
    """Where the package's payment terms came from (decision 74, rulings 1 and 186)."""

    # The invoice recipient's own terms.
    CONTACT = "contact"
    # Typed on the order.
    ORDER = "order"
    # «aus Betriebsvorgabe»: the Betrieb's default number of days.
    DEALERSHIP_DEFAULT = "dealership_default"
    # A Kreditsperre: «at pick-up», locked.
    CREDIT_BLOCK = "credit_block"


class ServiceOrderTimeToBill(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "service_order_time_to_bill"

    service_order_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order.id"), nullable=False, index=True
    )
    # One choice per position; it goes with the position (a position without clocked time may be deleted).
    position_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order_position.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    choice: Mapped[TimeToBillChoice] = mapped_column(StoredEnum(TimeToBillChoice, length=24), nullable=False)
    minutes: Mapped[Decimal] = mapped_column(MINUTES_TYPE, nullable=False)
    chosen_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    chosen_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (User.id). No DB-level FK."
    )

    __table_args__ = (CheckConstraint("minutes >= 0", name="ck_service_order_time_to_bill_minutes"),)


class ServiceOrderBillingPackage(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """One package per «Rechnungsbereit», for the customer (the one payer of this slice): version
    1, 2, … of the order (KAN-964, ADR-278 (5)). Never changed, also not in the database."""

    __tablename__ = "service_order_billing_package"

    service_order_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_order.id"), nullable=False)
    # KAN-964: the version's number within the order, from 1; a package made before it is 1.
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    made_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    made_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    payer: Mapped[str] = mapped_column(String(16), nullable=False)
    invoice_recipient_contact_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the contact context (group-scoped). No DB-level FK."
    )
    invoice_recipient_label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    # The positions as they were shown: text, kind, the time billed, unit price, net and gross.
    lines: Mapped[list[dict[str, Any]]] = mapped_column(JSON(), nullable=False)
    vat_lines: Mapped[list[dict[str, Any]]] = mapped_column(JSON(), nullable=False)
    net: Mapped[Decimal] = mapped_column(AMOUNT_TYPE, nullable=False)
    vat: Mapped[Decimal] = mapped_column(AMOUNT_TYPE, nullable=False)
    total: Mapped[Decimal] = mapped_column(AMOUNT_TYPE, nullable=False)
    rounding: Mapped[Decimal] = mapped_column(AMOUNT_TYPE, nullable=False)
    rounded_total: Mapped[Decimal] = mapped_column(AMOUNT_TYPE, nullable=False)
    # The terms: a code of the contact's vocabulary, or the Betrieb's default number of days.
    payment_terms: Mapped[OrderPaymentTerms | None] = mapped_column(
        StoredEnum(OrderPaymentTerms, length=20), nullable=True
    )
    payment_terms_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payment_terms_source: Mapped[PaymentTermsSource] = mapped_column(
        StoredEnum(PaymentTermsSource, length=24), nullable=False
    )
    # KAN-964 criterion 7 (ADR-278 (4), check 54; Anto D1 = A, D2 = A): what Finance needs without
    # reading today's data, as it was at «Rechnungsbereit». All null on a version made before
    # (`contents_recorded` false): those were not kept then and are never filled in afterwards.
    contents_recorded: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # The day the work was finished (D1 = A): the latest «done» or clock end of the billed work,
    # else the «Rechnungsbereit» day — the Europe/Zurich calendar day.
    work_date: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    # The invoice recipient's address then (D2 = A): billing if usable, else domicile; `none`
    # when he had neither (the package says «keine Adresse»).
    invoice_recipient_address_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    invoice_recipient_address: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # The car then: its record, VIN, the order's latest mileage reading and its current plate
    # (KAN-964 D4 = A; null when it had none, or on a version made before migration a4d8e2c61f37).
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the vehicle context (VehicleMdm.id). No DB-level FK."
    )
    vehicle_vin: Mapped[str | None] = mapped_column(String(32), nullable=True)
    vehicle_plate: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # True from PR-3 on: whether the plate was asked at all. A version of PR-2 (21f9031) has
    # contents but no plate asked — «nicht festgehalten», never «ohne Kontrollschild».
    vehicle_plate_recorded: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    vehicle_mileage: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "invoice_recipient_address_kind IS NULL"
            " OR invoice_recipient_address_kind IN ('billing', 'domicile', 'none')",
            name="ck_service_order_billing_package_address_kind",
        ),
        CheckConstraint(
            "(invoice_recipient_address IS NULL)"
            " = (invoice_recipient_address_kind IS NULL OR invoice_recipient_address_kind = 'none')",
            name="ck_service_order_billing_package_address",
        ),
        CheckConstraint(
            "NOT contents_recorded OR (work_date IS NOT NULL AND invoice_recipient_address_kind IS NOT NULL"
            " AND vehicle_id IS NOT NULL AND vehicle_vin IS NOT NULL)",
            name="ck_service_order_billing_package_contents",
        ),
        CheckConstraint(
            "vehicle_plate IS NULL OR vehicle_plate_recorded", name="ck_service_order_billing_package_plate"
        ),
        CheckConstraint(
            "(payment_terms IS NOT NULL) <> (payment_terms_days IS NOT NULL)",
            name="ck_service_order_billing_package_terms",
        ),
        UniqueConstraint("service_order_id", "version_number", name="uq_service_order_billing_package_version"),
        CheckConstraint("version_number >= 1", name="ck_service_order_billing_package_version_number"),
    )


BILLING_REASON_LENGTH = 500


class ServiceOrderBillingWithdrawal(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """«Rechnungsbereit» taken back (KAN-964; ruling 207, check 53): the version it took back,
    who (the name as it stood), when and why. The version stays; the next «Rechnungsbereit»
    makes the next one. Append-only (ADR-276)."""

    __tablename__ = "service_order_billing_withdrawal"
    __table_args__ = (
        CheckConstraint("length(trim(reason)) > 0", name="ck_service_order_billing_withdrawal_reason"),
        Index("ix_service_order_billing_withdrawal_order", "service_order_id"),
    )

    package_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order_billing_package.id"), nullable=False, unique=True
    )
    service_order_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_order.id"), nullable=False)
    reason: Mapped[str] = mapped_column(String(BILLING_REASON_LENGTH), nullable=False)
    withdrawn_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    withdrawn_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    withdrawn_by_label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)


class ServiceOrderBillingInvoice(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """Finance issued an invoice from this package version (KAN-964, ADR-278 (6)): Finance lies
    above Aftersales and says so by a call down (`aftersales.public.record_invoice_issued`).
    From then on the order cannot be taken back; only a credit note corrects it. Until Finance
    exists nothing writes it. Append-only (ADR-276)."""

    __tablename__ = "service_order_billing_invoice"
    __table_args__ = (Index("ix_service_order_billing_invoice_order", "service_order_id"),)

    package_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order_billing_package.id"), nullable=False, unique=True
    )
    service_order_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_order.id"), nullable=False)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the finance context (the invoice). No DB-level FK."
    )
    issued_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)


refuse_changes_on(ServiceOrderBillingPackage.__table__)  # type: ignore[arg-type]
refuse_changes_on(ServiceOrderBillingWithdrawal.__table__)  # type: ignore[arg-type]
refuse_changes_on(ServiceOrderBillingInvoice.__table__)  # type: ignore[arg-type]
