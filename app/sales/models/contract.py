"""SalesContract (WP-8 PR-1, S-D01/S-D06): contract = order for v1, no
separate Order entity. `offer_id` is nullable — the confirmed reference
prototype shows both a "Vertrag erzeugen" path (from an existing offer,
which denormalizes the offer's own number as lineage: "C-001195 ← O-003216")
and a direct "Vertrag erstellen" primary action on a stock item's detail
header with no prior offer at all.

`offer_id` carries no DB FK by house convention (a cross-context id would
never have one; here it is same-context but still deliberately opaque,
since a contract's whole point is that it can outlive being "the offer
that became this contract" — same posture PRD-Sales v2 gives it).

`status` has FOUR values, not three — `invoiced` is a real value the
reference prototype's own grid shows ("Fakturiert"), but WP-8 emits no
code path that sets it: finance (WP-9+) is what will flip a contract to
`invoiced` on `finance.invoice.issued`, once that context exists. Declaring
the value now keeps the schema honest about what the confirmed UI actually
renders, without inventing a fake trigger for it.
"""

import datetime as dt
import enum
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import DECIMAL, JSON, Date, Integer, String, UniqueConstraint, exists
from sqlalchemy.orm import Mapped, column_property, declared_attr, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, VersionedMixin
from app.core.enum_type import StoredEnum
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.sales.models.stock_item_purchase import SalesStockItemPurchase


class TradeInReceivedSource(str, enum.Enum):
    """How a contract came to say that its trade-in is in the house (KAN-1566, FR-S-33)."""

    SELLER = "seller"  # the click «Eintausch ist da»; the only one that can be taken back
    HANDOVER = "handover"  # the handover record (FR-S-32), once it is built
    INVOICE_REQUEST = "invoice_request"  # «Rechnung anfordern», when nobody had noted it


class FinancingKind(str, enum.Enum):
    CASH = "cash"
    LEASING = "leasing"
    CREDIT = "credit"


class ContractStatus(str, enum.Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    INVOICED = "invoiced"


# A signed contract: what is agreed beside it is written only while it is one (ADR-408 (1)).
SIGNED_STATUSES = (ContractStatus.CONFIRMED, ContractStatus.INVOICED)


class SalesContract(PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "sales_contract"
    # One number per Betrieb, held by the database too, not only by the number range's row lock (KAN-1636).
    __table_args__ = (
        UniqueConstraint("tenant_id", "contract_number", name="uq_sales_contract_tenant_id_contract_number"),
    )

    contract_number: Mapped[str] = mapped_column(String(16), nullable=False, index=True, info=IDENTIFIER_TEXT)

    # Opaque lineage, set once at creation, never repointed. Null for a
    # contract created directly (S-D01's "two linked entities" does not
    # require the link to exist).
    offer_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    offer_number: Mapped[str | None] = mapped_column(String(16), nullable=True)

    status: Mapped[ContractStatus] = mapped_column(
        StoredEnum(ContractStatus, length=16), nullable=False, default=ContractStatus.PENDING
    )

    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the contact context. No DB-level FK."
    )
    contact_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    contact_locality: Mapped[str | None] = mapped_column(String(100), nullable=True)
    contact_denorm_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    contact_language: Mapped[str | None] = mapped_column(String(2), nullable=True)

    # KAN-200 (FR-A-37): the responsible seller, copied from the offer at
    # creation (the creator for a contract started directly), handed over
    # or cleared by the deactivation step while the contract is pending —
    # see SalesOffer.owner_user_id. Three-column pattern, no FK.
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the platform context (User). No DB-level FK."
    )
    owner_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    owner_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    # WP-8 PR-6 — copied from the offer at creation (S-D09/ADR-045's
    # own vocabulary): "existing" once confirmed means the reservation targets a
    # real stock_item_id; "manual" means handle_sales_contract_confirmed
    # (already built, WP-7) materializes a new pipeline stock item instead.
    vehicle_source: Mapped[str | None] = mapped_column(String(16), nullable=True)  # "stock" | "manual"
    stock_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the inventory context (StockItem.id). No DB-level FK."
    )
    # Rule 2's display label (the stock number) and when it was last read. Set
    # when Sales learns a manual configuration's pipeline item (KAN-144),
    # and for a stock car once, when it is put on the contract or on the
    # offer the contract copies (KAN-157, Anto 2026-11-03, option A); the
    # time moves on every stock freeze, which copies the car's name with it
    # («Aktualisieren» included, KAN-1167).
    stock_item_label: Mapped[str | None] = mapped_column(String(16), nullable=True)
    stock_item_denorm_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    vehicle_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    manual_vehicle_condition: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # C-F (KAN-10, FR-C-12) — offer Path B: the configuration this vehicle
    # was built in, a `build`-mode configuration owned by the vehicle
    # context (three-column pattern, rule 2). Set only with
    # vehicle_source == "manual". vehicle_label above is its display label
    # at attach time; the frozen vehicle_snapshot carries its spec block.
    configuration_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        nullable=True,
        index=True,  # KAN-563: vehicle's purge asks `referenced_configuration_ids` by this column
        comment="Owned by the vehicle context (VehicleConfiguration.id). No DB-level FK.",
    )
    configuration_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    configuration_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    # KAN-67 (ADR-083) — the pricing INPUTS, same columns and meaning as on
    # SalesOffer, so a pending contract runs the offer's own snapshot and
    # build-up code (services/snapshot.py, services/pricing.py) rather than
    # a second copy of it. Copied from the offer at creation, together with
    # its line items (SalesLineItem.contract_id); set by the contract's own
    # edit routes while it is pending; frozen once it is confirmed.
    manual_base_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    vehicle_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    vehicle_snapshot_frozen_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # KAN-553 (ADR-115): Stock changed the car's commercial data after the
    # freeze (`inventory.stock_item.commercial_changed`) — when it last did,
    # and which fields (merged). The snapshot stays frozen (ADR-041); refresh
    # or dismiss clears both.
    vehicle_changed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    vehicle_changed_fields: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    # KAN-926 (Anto, 11.12.2026, Q2 A): the stock car was deleted in Stock
    # (`inventory.stock_item.deleted`), when. Not a change to refresh or to
    # ignore: another car on the deal, or none, is what clears it.
    vehicle_removed_from_stock_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # «Ignorieren»: the seller kept the frozen car as of then; the nightly
    # check compares Stock's later changes only.
    vehicle_change_dismissed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # The car's {listPrice, effectivePrice} the seller accepted with «Ignorieren».
    vehicle_change_dismissed_prices: Mapped[dict[str, str | None] | None] = mapped_column(JSON, nullable=True)
    discount_type: Mapped[str | None] = mapped_column(String(16), nullable=True)  # "percent" | "amount"
    discount_value: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)

    # WP-8 PR-7 — the full build-up, copied from the offer at creation so
    # the contract's own generated document (services/document.py) can
    # itemize base -> options -> list -> discount -> price, exactly like
    # the confirmed live Preisaufbau tab on an already-confirmed contract.
    # KAN-67: re-derived by pricing.apply_build_up on every edit of a
    # pending contract, never trusted from the client.
    base_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    options_total: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    list_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    accessories_total: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    total_before_discount: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    discount_amount: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    gross_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    # WP-8 PR-3 — read from Stock when the contract is made and at every
    # build-up while it is pending (KAN-1327), and on Stock's own facts until
    # «Rechnung anfordern» fixes it (KAN-1067: services/deal_margin.py);
    # entity-private, same posture as SalesOffer.margin and
    # SalesOffer.cost_basis (ADR-029).
    cost_basis: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    margin: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    # KAN-1067 (Anto, 2026-12-15, option 1; ADR-434): when the two figures
    # above were fixed — the moment the invoice was requested; the signature for
    # a contract signed with a figure before KAN-1327's formula (migration
    # 7d3b9e1f4a60; Anto, 2026-12-24: it keeps that figure). Null while they
    # still follow the car's cost; nothing changes them once it is set.
    margin_fixed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    # WP-8 PR-6 — trade-in, copied from the offer at creation; since KAN-189
    # it creates no vehicle-mdm record and allocates no party (the car's
    # contact becomes its former owner when it is bought); since KAN-67
    # (ADR-083) a pending contract may also record its own, through the
    # offer's trade-in service — a read-only reference all the same. At
    # confirmation (KAN-101)
    # the valuation is consumed through app.valuation.public, and its id
    # travels in the sales.contract.confirmed payload so inventory can set
    # the pipeline stock item's valuation pointer when it creates the item.
    trade_in_vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the vehicle context (VehicleMdm.id). No DB-level FK."
    )
    trade_in_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    trade_in_vin: Mapped[str | None] = mapped_column(String(17), nullable=True)
    # KAN-1621: SalesOffer's columns, copied at creation, frozen at confirmation.
    trade_in_first_registration: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    trade_in_mileage: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # C-F (KAN-10) — a trade-in captured through the valuation path in
    # `record` mode (FR-C-12's carve-out, S-D11) carries the valuation's
    # configuration; trade_in_label is its display label. No vehicle-mdm
    # record exists for such a trade-in (ADR-070), so trade_in_vehicle_id
    # stays null.
    trade_in_configuration_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        nullable=True,
        index=True,  # KAN-563: vehicle's purge asks `referenced_configuration_ids` by this column
        comment="Owned by the vehicle context (VehicleConfiguration.id). No DB-level FK.",
    )
    trade_in_configuration_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    trade_in_valuation_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the valuation context (Valuation.id). No DB-level FK."
    )
    trade_in_value: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    trade_in_purchase_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    payable: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    # KAN-1376 (HO-02, H-1): «Anzahlung» and «zahlbar bis» — what the buyer agrees to pay the garage
    # before the handover. No price: nothing is deducted from `payable`, which only limits it. A
    # leasing down payment is another figure (below). Rules: services/contract_deposit.py. Frozen at
    # confirmation; what is agreed later is `sales_contract_deposit_agreement`.
    deposit_amount: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    deposit_due_date: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)

    financing: Mapped[FinancingKind | None] = mapped_column(
        StoredEnum(FinancingKind, length=16), nullable=True
    )
    # KAN-943 — the offer's three leasing figures (SalesOffer's columns, same
    # names and meaning), copied at creation, edited while pending through
    # deal_editing (ADR-083) and frozen at confirmation. `financing` follows
    # them: a deal with a leasing term is a leasing deal
    # (deal_editing.financing_of).
    leasing_down_payment: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    leasing_term_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    leasing_km_per_year: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # KAN-1329 (Anto, 2026-12-22, option A; ADR-437): the warranty and the payment line the
    # seller picked for the Kaufvertrag, by the code of the Betrieb's standard text; null prints
    # the Betrieb's default line. Editable while pending. The wording signed is the confirmed
    # version's (`SalesContractVersion.terms`), never read from the library again.
    warranty_text_code: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        info=IDENTIFIER_TEXT,
        comment="Owned by the platform context (StandardText.code). No DB-level FK.",
    )
    payment_text_code: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        info=IDENTIFIER_TEXT,
        comment="Owned by the platform context (StandardText.code). No DB-level FK.",
    )

    # WP-8 PR-6 (ADR-047, Pattern B) — set by confirm_contract's own
    # reserve_for_contract() call; opaque, matches app.inventory's own
    # StockItem.active_reservation_id shape (no DB FK, cross-context id).
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    signed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # KAN-928 (Anto, 2026-12-11, option 1): how often «Wieder öffnen» brought
    # this contract back from a cancellation before signing. Every
    # `sales.contract.*` fact carries it (`reopenCount`, contract_envelope),
    # so Stock's order-free projection can tell a fact of the contract's
    # second life from one of its first: «cancelled is final» holds per count.
    reopen_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    delivery_date: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    # KAN-539 (Anto, 2026-11-03, option A): «Rechnung anfordern» happens once
    # per contract. Set by request_invoice in the same transaction as the
    # `sales.contract.invoice_requested` outbox row; a second request is
    # refused (409 `invoice_already_requested`), so Finance never receives
    # two triggers for one sale. Who asked is in the audit log.
    invoice_requested_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # KAN-1176 (ADR-386): who asked, shown in the contract's header beside the day. The name as
    # it stood: the request is a record of its moment, never refreshed (as a version's actor).
    # Null on a contract requested before KAN-1176 (the audit log names who asked there).
    invoice_requested_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User). No DB-level FK."
    )
    invoice_requested_by_label: Mapped[str | None] = mapped_column(String(200), nullable=True)

    # KAN-1566 (Anto, 2026-12-23; FR-S-33): the trade-in is in the house, since when, noted by whom
    # and how. Written by `services/trade_in_arrival.py` alone, all four together; empty until noted.
    # The name is a record of its moment, as `invoice_requested_by_label`.
    trade_in_received_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    trade_in_received_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User). No DB-level FK."
    )
    trade_in_received_by_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    trade_in_received_source: Mapped[TradeInReceivedSource | None] = mapped_column(
        StoredEnum(TradeInReceivedSource, length=16), nullable=True
    )

    @declared_attr
    def is_invoiceable(cls) -> Mapped[bool]:
        """ADR-052 / KAN-100 — derived on read from Sales' local replica of
        Stock's purchase fact (SalesStockItemPurchase), in the same SELECT
        that loads the contract; never stored, never read live from Stock.
        A stored copy could miss a purchase consumed while the contract was
        being written, and nothing would ever correct it. False for a
        contract with no stock item yet: a manual configuration's contract
        gets one when Sales consumes `inventory.stock_item.added` for it
        (`app/sales/consumers.py`, KAN-144), and the purchase gate applies
        from then on."""

        return column_property(
            exists().where(
                SalesStockItemPurchase.tenant_id == cls.tenant_id,
                SalesStockItemPurchase.stock_item_id == cls.stock_item_id,
            )
        )
    # Populated later by finance (WP-9+, out of scope) on
    # finance.invoice.issued — declared now for the same reason
    # ContractStatus.INVOICED is declared now.
    invoice_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)

    cancelled_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # KAN-26 (ADR-050): provenance + idempotency key the legacy transaction
    # import wrote (the script went with KAN-79, ADR-153), matching VehicleMdm.
    # migrated_from_legacy_vehicle_id's own precedent — never used for
    # lookups by the live application: an audit trail, a "already
    # migrated, do not re-migrate" guard, and (KAN-147) the mark that makes
    # request_invoice and cancel_contract refuse a sale the legacy system
    # already invoiced (`is_legacy` on the read model).
    # Null for every ordinarily-created contract.
    legacy_transaction_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)

    @property
    def is_legacy(self) -> bool:
        return self.legacy_transaction_id is not None
