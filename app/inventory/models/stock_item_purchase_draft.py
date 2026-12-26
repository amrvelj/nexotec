"""StockItemPurchaseDraft (KAN-1265 PR 13a; Anto, 26.12.2026, rulings oo, pp, qq, rr): the purchase a
dealer began on a car not yet bought and left with «Später weitermachen», kept until it is booked or
discarded.

It belongs to the car, not to the user who typed it (oo): anyone of the Betrieb allowed to book the
purchase continues it, on any device. At most one row per car
(`uq_stock_item_purchase_draft_stock_item_id`); none until the first save.

A draft is removed by emptying its row, never by deleting it (ADR-456): `removed_at` is set, the form's
fields are cleared (who began it stays until the next draft takes the row) and the version steps on. The next draft of the car takes the same row, its version counting
on, so an `If-Match` a colleague still holds from a removed draft never matches a new one (a lost update
otherwise: a draft restarting at version 1 would take a stale version 1 as current).

A row of its own beside the stock item, with its own `version` and `If-Match` (0 while none exists;
the precedent of `sales_contract_handover`, KAN-1375): saving a draft never steps the car's version,
so it never makes a colleague's price or field edit stale.

Every field is the form's state as typed, all nullable: a half-typed VIN or a price the booking would
refuse is kept, and the booking judges them (its own refusals, `services/purchase.py`). The booking
removes the draft in its own transaction (pp); «Entwurf verwerfen» removes it and is audited (qq); a
save is not audited (qq: the row says who started it and who saved last).

`started_by_label` is the name as it stood (ADR-386's pattern, as `stock_item.not_for_listing_by_label`):
a record of its moment, never refreshed. `supplier_contact_id` names a contact, its name read from
Contact on every read (a merged one as its survivor) — no stored label to keep fresh.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import DECIMAL, Boolean, Date, ForeignKey, Integer, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, VersionedMixin
from app.core.enum_type import StoredEnum
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.inventory.models.stock_item import TakeOverTyres


class StockItemPurchaseDraft(PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "stock_item_purchase_draft"
    __table_args__ = (UniqueConstraint("stock_item_id", name="uq_stock_item_purchase_draft_stock_item_id"),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True, comment="Owned by the platform context (Dealership.id). No DB-level FK."
    )
    stock_item_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("stock_item.id"), nullable=False)

    # Set while no draft is held: the row of a removed draft, its fields cleared (ADR-456).
    removed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    # Who began it (rr: «Einkauf begonnen von {Name}, {Datum}.»): set by the draft's first save.
    started_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    started_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    started_by_label: Mapped[str | None] = mapped_column(String(200), nullable=True)

    # The purchase's fields, as `RecordPurchaseRequest` names them.
    supplier_contact_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the contact context (Contact.id). No DB-level FK."
    )
    supplier_is_vat_registered: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    purchase_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    purchase_date: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    purchase_invoice_ref: Mapped[str | None] = mapped_column(String(120), nullable=True, info=IDENTIFIER_TEXT)
    additional_costs: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    vin: Mapped[str | None] = mapped_column(String(17), nullable=True, info=IDENTIFIER_TEXT)
    odometer_km: Mapped[int | None] = mapped_column(Integer, nullable=True)
    key_count: Mapped[int | None] = mapped_column(SmallInteger(), nullable=True)
    tyres: Mapped[TakeOverTyres | None] = mapped_column(StoredEnum(TakeOverTyres, length=24), nullable=True)
    take_over_condition: Mapped[str | None] = mapped_column(Text, nullable=True)
