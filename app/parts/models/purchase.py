"""A part bought for an order (KAN-1006 PR-1; Aftersales build slice 2, sections 3.5, 3.11 and 6;
decisions 101, 102, 173; rulings 29, 75, 93; ADR-259, ADR-273, ADR-274 (6), ADR-275, ADR-276,
ADR-277, ADR-356).

**Every purchase is a purchase order** (decision 101, ADR-259), also the one the advisor never
opens: lines ordered together at one supplier are one `parts_purchase_order`, numbered from
Platform's range «Teilebestellung» (ADR-109), naming the supplier and the location. Its lines
(`parts_purchase_order_line`) each name an article, the quantity ordered, the purchase price
expected (net, ADR-261), a deposit where the supplier charges one, and the expected date.

**One line for the customer, shares below it** (ADR-275 (1), (2)). The order's line is
Aftersales'; Parts knows it only as a **purpose** (`parts_purpose`): the opaque line reference,
the order number, and the car by the three-column pattern (vehicle id, plate label, stamp;
ADR-275 (3)). Parts never reads the order (decision 92). What a purchase line holds for a
purpose is a **share** (`parts_purchase_share`): the quantity ordered for it, and what has
arrived for it with its value. A purchase line may hold more than its shares ask (packs,
ruling 93): on arrival that surplus lies on the list «Teile ohne Auftrag»
(`parts_part_without_order`, check 111).

**Order per line** (ADR-273 (3)): every call names the purpose's sequence, which only rises;
`parts_purpose.last_sequence` is the last one applied, and a lower one does nothing.

**The journal** (`parts_purchase_movement`) is append-only at the database (ADR-276): every
order, arrival, arrival taken back and new expected date, with its quantity, its value, who and
when. A mistake is corrected by a new movement — an arrival taken back names the arrival it
reverses, once. Pieces that leave the list «Teile ohne Auftrag» (KAN-1006 PR-2, section 3.6) are
movements of the journal too, naming the list's row they left: **written off** (numbered from
Platform's range «Abschreibung», with a reason, a name and a time; ruling 193, check 206) or
**taken from the list** for another order's line (the share they now lie in).

**Value** (ADR-274 (6)): a quantity has three decimals and a price four (ADR-261), so a value is
kept exactly at seven (`Numeric(24, 7)`) and never rounded before the edge. A part arrived
without a purchase price has no value (NULL, «cost unknown», check 134): it is counted as such,
never as zero.

Where each piece lies (section 3.11) is read from these rows: owed by the supplier (a line's
quantity not yet arrived, by its purchase order), on the order shelf (a share's arrived
quantity, by its purpose), on the list «Teile ohne Auftrag» (by its purchase order).
"""

import datetime as dt
import enum
import uuid
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.append_only import refuse_changes_on
from app.core.base import PrimaryKeyMixin, TimestampMixin, VersionedMixin, utcnow
from app.core.enum_type import StoredEnum
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.parts.models.tenancy import PartsTenantMixin

LABEL_LENGTH = 200
NUMBER_LENGTH = 16
ORDER_NUMBER_LENGTH = 32
PLATE_LABEL_LENGTH = 20
SUPPLIER_ORDER_NUMBER_LENGTH = 60
# Numeric(12, 3) × Numeric(12, 4): exact at seven decimals (ADR-261, ADR-274 (6)).
VALUE_PRECISION, VALUE_SCALE = 24, 7


class PurchaseOrderKind(str, enum.Enum):
    """Express for the parts of an order, Stock for refills (section 3.13; decision 225). Only
    Express is placed before KAN-967."""

    EXPRESS = "express"
    STOCK = "stock"


class PlacedVia(str, enum.Enum):
    """How the order reached the supplier (section 3.5, T9): in his shop, by e-mail, by phone."""

    SHOP = "shop"
    EMAIL = "email"
    PHONE = "phone"


class MovementKind(str, enum.Enum):
    ORDERED = "ordered"
    ARRIVED = "arrived"
    ARRIVAL_TAKEN_BACK = "arrival_taken_back"
    EXPECTED_DATE_CHANGED = "expected_date_changed"
    # KAN-1006 PR-2: pieces leave the list «Teile ohne Auftrag».
    WRITTEN_OFF = "written_off"
    TAKEN_FROM_LIST = "taken_from_list"


class PartsPurpose(PrimaryKeyMixin, PartsTenantMixin, VersionedMixin, TimestampMixin, Base):
    """What a share is for (ADR-275 (3)): one line of an order, as Parts may know it."""

    __tablename__ = "parts_purpose"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_purpose_id_tenant_id"),
        UniqueConstraint("tenant_id", "reference", name="uq_parts_purpose_tenant_reference"),
        CheckConstraint("last_sequence >= 0", name="ck_parts_purpose_last_sequence"),
        # The stamp says when the plate was read; nothing is stamped before a plate is.
        CheckConstraint(
            "(plate_label IS NULL) = (plate_label_refreshed_at IS NULL)", name="ck_parts_purpose_plate_label_stamp"
        ),
        CheckConstraint("plate_label IS NULL OR vehicle_id IS NOT NULL", name="ck_parts_purpose_plate_needs_vehicle"),
    )

    reference: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        nullable=False,
        comment="Owned by the aftersales context (the order's position id), opaque to Parts. No DB-level FK.",
    )
    # The order's number never changes (ADR-275 (3)); it is what a purchase order prints.
    order_number: Mapped[str] = mapped_column(String(ORDER_NUMBER_LENGTH), nullable=False, info=IDENTIFIER_TEXT)
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the vehicle context (VehicleMdm.id). No DB-level FK."
    )
    # The car's plate as Vehicle had it at the stamp; read and refreshed by KAN-1006 plan step 8
    # (check 222, ADR-085 amended for the purchase). Until then it stays empty.
    plate_label: Mapped[str | None] = mapped_column(String(PLATE_LABEL_LENGTH), nullable=True)
    plate_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_sequence: Mapped[int] = mapped_column(Integer, nullable=False)


class PurchaseOrder(PrimaryKeyMixin, PartsTenantMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "parts_purchase_order"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_purchase_order_id_tenant_id"),
        UniqueConstraint("tenant_id", "number", name="uq_parts_purchase_order_tenant_number"),
        ForeignKeyConstraint(
            ["supplier_id", "tenant_id"],
            ["parts_supplier.id", "parts_supplier.tenant_id"],
            name="fk_parts_purchase_order_supplier",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["parts_location_id", "tenant_id"],
            ["parts_location.id", "parts_location.tenant_id"],
            name="fk_parts_purchase_order_location",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "supplier_order_number IS NULL OR length(trim(supplier_order_number)) > 0",
            name="ck_parts_purchase_order_supplier_order_number_not_blank",
        ),
    )

    number: Mapped[str] = mapped_column(String(NUMBER_LENGTH), nullable=False, info=IDENTIFIER_TEXT)
    supplier_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    parts_location_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    kind: Mapped[PurchaseOrderKind] = mapped_column(StoredEnum(PurchaseOrderKind, length=16), nullable=False)
    placed_via: Mapped[PlacedVia] = mapped_column(StoredEnum(PlacedVia, length=16), nullable=False)
    # Optional, however the part was ordered (ruling 226, check 110).
    supplier_order_number: Mapped[str | None] = mapped_column(
        String(SUPPLIER_ORDER_NUMBER_LENGTH), nullable=True, info=IDENTIFIER_TEXT
    )
    placed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    placed_by_label: Mapped[str | None] = mapped_column(String(LABEL_LENGTH), nullable=True)


class PurchaseOrderLine(PrimaryKeyMixin, PartsTenantMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "parts_purchase_order_line"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_purchase_order_line_id_tenant_id"),
        ForeignKeyConstraint(
            ["purchase_order_id", "tenant_id"],
            ["parts_purchase_order.id", "parts_purchase_order.tenant_id"],
            name="fk_parts_purchase_order_line_order",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["article_id", "tenant_id"],
            ["parts_article.id", "parts_article.tenant_id"],
            name="fk_parts_purchase_order_line_article",
            ondelete="RESTRICT",
        ),
        CheckConstraint("quantity_ordered > 0", name="ck_parts_purchase_order_line_quantity_ordered"),
        CheckConstraint("unit_price IS NULL OR unit_price >= 0", name="ck_parts_purchase_order_line_unit_price"),
        CheckConstraint(
            "deposit_per_unit IS NULL OR deposit_per_unit >= 0", name="ck_parts_purchase_order_line_deposit"
        ),
    )

    purchase_order_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    article_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    quantity_ordered: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    # The purchase price expected, net (ADR-261); none when nobody knew it (check 134).
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    # Stored; what follows from it comes with AS2-06 (exit criterion 3).
    deposit_per_unit: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    expected_date: Mapped[dt.date] = mapped_column(Date, nullable=False)


class PurchaseShare(PrimaryKeyMixin, PartsTenantMixin, VersionedMixin, TimestampMixin, Base):
    """What one purchase line holds for one purpose (ADR-275 (2)). Its version rises with every
    change and travels on each fact, so a consumer that receives them out of order keeps the
    newest (events.md: delivery is unordered)."""

    __tablename__ = "parts_purchase_share"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_purchase_share_id_tenant_id"),
        UniqueConstraint("purchase_order_line_id", "purpose_id", name="uq_parts_purchase_share_line_purpose"),
        ForeignKeyConstraint(
            ["purchase_order_line_id", "tenant_id"],
            ["parts_purchase_order_line.id", "parts_purchase_order_line.tenant_id"],
            name="fk_parts_purchase_share_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["purpose_id", "tenant_id"],
            ["parts_purpose.id", "parts_purpose.tenant_id"],
            name="fk_parts_purchase_share_purpose",
            ondelete="RESTRICT",
        ),
        CheckConstraint("quantity_ordered > 0", name="ck_parts_purchase_share_quantity_ordered"),
        CheckConstraint(
            "quantity_arrived >= 0 AND quantity_arrived <= quantity_ordered",
            name="ck_parts_purchase_share_quantity_arrived",
        ),
        CheckConstraint(
            "quantity_cost_unknown >= 0 AND quantity_cost_unknown <= quantity_arrived",
            name="ck_parts_purchase_share_quantity_cost_unknown",
        ),
        CheckConstraint("value_arrived >= 0", name="ck_parts_purchase_share_value_arrived"),
    )

    purchase_order_line_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    purpose_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    quantity_ordered: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    quantity_arrived: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False, default=Decimal(0))
    # The value of the arrived pieces whose purchase price was known, and how many arrived
    # without one (check 134).
    value_arrived: Mapped[Decimal] = mapped_column(
        Numeric(VALUE_PRECISION, VALUE_SCALE), nullable=False, default=Decimal(0)
    )
    quantity_cost_unknown: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False, default=Decimal(0))


class PartWithoutOrder(PrimaryKeyMixin, PartsTenantMixin, TimestampMixin, Base):
    """Pieces on the list «Teile ohne Auftrag» (section 3.6): the surplus of an arrival (ruling 93,
    check 111); a part that lost its order comes with KAN-1006's «when plans change». `quantity` and
    `value` are what still lies there: a write-off or a part taken for another order lowers them
    and writes its movement (`PurchaseMovement.part_without_order_id`), at the arrival's unit value,
    so the value stays exactly quantity × that unit value."""

    __tablename__ = "parts_part_without_order"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_part_without_order_id_tenant_id"),
        # One row per arrival that brought a surplus.
        UniqueConstraint("arrival_id", name="uq_parts_part_without_order_arrival"),
        ForeignKeyConstraint(
            ["purchase_order_line_id", "tenant_id"],
            ["parts_purchase_order_line.id", "parts_purchase_order_line.tenant_id"],
            name="fk_parts_part_without_order_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["arrival_id", "tenant_id"],
            ["parts_purchase_movement.id", "parts_purchase_movement.tenant_id"],
            name="fk_parts_part_without_order_arrival",
            ondelete="RESTRICT",
        ),
        CheckConstraint("cause IN ('surplus')", name="ck_parts_part_without_order_cause"),
        CheckConstraint("quantity >= 0", name="ck_parts_part_without_order_quantity"),
        CheckConstraint("value IS NULL OR value >= 0", name="ck_parts_part_without_order_value"),
    )

    purchase_order_line_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    arrival_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    cause: Mapped[str] = mapped_column(String(16), nullable=False, default="surplus")
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    # None: the arrival had no purchase price (check 134).
    value: Mapped[Decimal | None] = mapped_column(Numeric(VALUE_PRECISION, VALUE_SCALE), nullable=True)


class PurchaseMovement(PrimaryKeyMixin, PartsTenantMixin, Base):
    """The journal of a part bought for an order (ADR-274 (2) for purchases; ADR-276): never
    changed, never deleted."""

    __tablename__ = "parts_purchase_movement"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_purchase_movement_id_tenant_id"),
        ForeignKeyConstraint(
            ["purchase_order_line_id", "tenant_id"],
            ["parts_purchase_order_line.id", "parts_purchase_order_line.tenant_id"],
            name="fk_parts_purchase_movement_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["share_id", "tenant_id"],
            ["parts_purchase_share.id", "parts_purchase_share.tenant_id"],
            name="fk_parts_purchase_movement_share",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["reverses_id", "tenant_id"],
            ["parts_purchase_movement.id", "parts_purchase_movement.tenant_id"],
            name="fk_parts_purchase_movement_reverses",
            ondelete="RESTRICT",
        ),
        # An arrival is taken back once.
        Index(
            "uq_parts_purchase_movement_reverses",
            "reverses_id",
            unique=True,
            postgresql_where=text("reverses_id IS NOT NULL"),
            sqlite_where=text("reverses_id IS NOT NULL"),
        ),
        CheckConstraint("quantity_to_share >= 0", name="ck_parts_purchase_movement_quantity_to_share"),
        CheckConstraint("quantity_surplus >= 0", name="ck_parts_purchase_movement_quantity_surplus"),
        CheckConstraint("unit_value IS NULL OR unit_value >= 0", name="ck_parts_purchase_movement_unit_value"),
        CheckConstraint(
            "(kind = 'arrival_taken_back') = (reverses_id IS NOT NULL)", name="ck_parts_purchase_movement_reverses"
        ),
        CheckConstraint(
            "(kind = 'expected_date_changed') = (expected_date IS NOT NULL)",
            name="ck_parts_purchase_movement_expected_date",
        ),
        ForeignKeyConstraint(
            ["part_without_order_id", "tenant_id"],
            ["parts_part_without_order.id", "parts_part_without_order.tenant_id"],
            name="fk_parts_purchase_movement_part_without_order",
            ondelete="RESTRICT",
            # The list's row names the arrival that brought it: a cycle between the two tables,
            # broken for table ordering by adding this key after both exist.
            use_alter=True,
        ),
        ForeignKeyConstraint(
            ["reason_id", "tenant_id"],
            ["parts_reason.id", "parts_reason.tenant_id"],
            name="fk_parts_purchase_movement_reason",
            ondelete="RESTRICT",
        ),
        # A write-off's number is the Betrieb's once (check 206).
        Index(
            "uq_parts_purchase_movement_document_number",
            "tenant_id",
            "document_number",
            unique=True,
            postgresql_where=text("document_number IS NOT NULL"),
            sqlite_where=text("document_number IS NOT NULL"),
        ),
        CheckConstraint(
            "(kind IN ('written_off', 'taken_from_list')) = (part_without_order_id IS NOT NULL)",
            name="ck_parts_purchase_movement_from_list",
        ),
        CheckConstraint(
            "(kind = 'written_off') = (document_number IS NOT NULL)", name="ck_parts_purchase_movement_document_number"
        ),
        CheckConstraint(
            "(kind = 'written_off') = (reason_label IS NOT NULL)", name="ck_parts_purchase_movement_reason_label"
        ),
        CheckConstraint("reason_id IS NULL OR kind = 'written_off'", name="ck_parts_purchase_movement_reason"),
        CheckConstraint(
            "kind <> 'taken_from_list' OR share_id IS NOT NULL", name="ck_parts_purchase_movement_taken_share"
        ),
    )

    purchase_order_line_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    # The share the movement was for; for a new expected date, the share of the line whose order
    # asked for it (the date is the line's, and every share's version rises with it).
    share_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    kind: Mapped[MovementKind] = mapped_column(StoredEnum(MovementKind, length=32), nullable=False)
    reverses_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    # Ordered: the share's quantity. Arrived: what went to the share and what was surplus. Taken
    # back: the arrival's own figures, again.
    quantity_to_share: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False, default=Decimal(0))
    quantity_surplus: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False, default=Decimal(0))
    # Net per unit; none when the purchase price was not known (check 134).
    unit_value: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    expected_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    # The purpose's sequence the call carried (ADR-273 (3)); none for a call naming no purpose.
    sequence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Written off or taken from the list: the list's row the pieces left (KAN-1006 PR-2); the
    # quantity is `quantity_surplus` for a write-off and `quantity_to_share` for a part taken.
    part_without_order_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    # A write-off's number (range «Abschreibung», check 206) and its reason: one of the Betrieb's
    # write-off reasons, or typed while that list is empty (ruling 202); the label is the reason's
    # name as it stood, kept for good.
    document_number: Mapped[str | None] = mapped_column(String(NUMBER_LENGTH), nullable=True, info=IDENTIFIER_TEXT)
    reason_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    reason_label: Mapped[str | None] = mapped_column(String(LABEL_LENGTH), nullable=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    actor_label: Mapped[str | None] = mapped_column(String(LABEL_LENGTH), nullable=True)
    recorded_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


refuse_changes_on(PurchaseMovement.__table__)  # type: ignore[arg-type]
