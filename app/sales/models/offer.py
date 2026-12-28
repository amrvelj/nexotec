"""SalesOffer (WP-8 PR-1, S-D01): "a quote for one contact and one car,
not yet a deal." An offer starts as a bare draft, without a number, and
is filled in by the container-based generation workspace (PR-2 onward).

`offer_number` is null on a draft and taken from the Betrieb's range when the
offer is generated, or when a contract is made straight from the draft
(`services/numbering.py::take_offer_number`; KAN-1695, Anto 2026-12-11,
ADR-507). A draft started before that kept the number it had. Once taken
it is an immutable business key, never reused (same posture as
app.contact's contact_number — see app/contact/services/contact.py's
own reasoning: a reused number would silently point at two different
records over time).

`contact_id`/`contact_label`/`contact_locality` follow the "split by
staleness class" rule established for this package: offer_number itself is
an immutable business key and never refreshes; these three are genuinely
mutable display fields and share ONE refresh timestamp. What keeps them
current today: the buyer's attach (`offer.apply_contact_change`), the
`sales.contact_merged` consumer, which writes the survivor's label onto
every moved row (`services/contact_merge.py`, KAN-580), and the nightly
`sales.contact_labels` job (`services/contact_label.py`, KAN-590), which
re-reads the label and the correspondence language of a renamed contact on
open work — a draft or open offer no signed contract was made from, a pending
contract and their deal rows — within a day; a signed contract and its offer
keep the name the buyer signed under (Anto, 2026-11-10). `contact_locality` is written by no path at all and stays so
(Anto, 2026-11-10: neither filled nor dropped).

`vehicle_label` here is a working field, distinct from the ADR-041 *frozen*
`vehicle_snapshot` that PR-3 adds once pricing exists — before a snapshot is
taken there is nothing to freeze yet. For a manual car it is the seller's
text; for a stock car it is Stock's name for the car, copied at each freeze
through `inventory.public` and never taken from the client (KAN-1167).
"""

import datetime as dt
import enum
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    DDL,
    DECIMAL,
    JSON,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    event,
    inspect,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.append_only import REFUSED_SQLSTATE
from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, VersionedMixin, utcnow
from app.core.enum_type import StoredEnum
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.types import GUID, UTCDateTime
from app.db import Base


class OfferStatus(str, enum.Enum):
    DRAFT = "draft"
    OPEN = "open"
    CANCELLED = "cancelled"


class SalesOffer(PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "sales_offer"
    __table_args__ = (
        # One number per Betrieb, held by the database too, not only by the number range's row lock
        # (KAN-1636). Any number of drafts without one: Postgres counts no two nulls as equal.
        UniqueConstraint("tenant_id", "offer_number", name="uq_sales_offer_tenant_id_offer_number"),
        # KAN-1695: a sent offer always has its number.
        CheckConstraint("status <> 'open' OR offer_number IS NOT NULL", name="ck_sales_offer_open_has_number"),
        # KAN-1695: the drafts a user started, and the ones due for removal.
        Index(
            "ix_sales_offer_drafts", "tenant_id", "created_by", "edited_at",
            postgresql_where=text("status = 'draft'"),
        ),
    )

    # Null until the offer is generated (the module docstring).
    offer_number: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True, info=IDENTIFIER_TEXT)
    status: Mapped[OfferStatus] = mapped_column(
        StoredEnum(OfferStatus, length=16), nullable=False, default=OfferStatus.DRAFT
    )

    # KAN-1695 (ADR-508): when somebody last changed the offer, its lines or its trade-in: what a
    # draft's 30 days count from. `updated_at` does not say it: a refreshed label, a followed contact
    # merge and a flagged stock price move that one too. Follows `version` (`_stamp_edit` below);
    # an empty offer taken again starts anew without one (KAN-1816, `services/empty_offer.py`).
    edited_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)

    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the contact context. No DB-level FK."
    )
    contact_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    contact_locality: Mapped[str | None] = mapped_column(String(100), nullable=True)
    contact_denorm_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # WP-8 PR-7 — "the contact's correspondence language is not the
    # user's UI language" (CLAUDE.md's own rule). Denormalized alongside
    # contact_label at the same moment, same refresh timestamp — a
    # generated document (services/document.py) reads THIS, never the
    # generating seller's own UI locale.
    contact_language: Mapped[str | None] = mapped_column(String(2), nullable=True)

    # KAN-200 (FR-A-37, D-A-35; Anto, 2026-10-19): the responsible seller —
    # the person whose open offer this is, as distinct from `created_by`
    # (who typed it, kept for the record, A-RULE-5). Defaults to the creator,
    # changes when a manager hands the offer to a colleague, and is cleared
    # ("unassigned", the sales list's own queue) when a leaver's open offers
    # go to nobody. Rule 2's three-column pattern: a platform User id, its
    # display label and when the label was read — never a FK.
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the platform context (User). No DB-level FK."
    )
    owner_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    owner_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    # WP-8 PR-2 (FR-S-08's two-path vehicle container): "stock" means
    # stock_item_id is the source of truth; "manual" means vehicle_label +
    # manual_vehicle_condition are hand-typed (ADR-045 — this never creates
    # a vehicle-mdm record; a pipeline stock item is only materialized on
    # contract confirmation, PR-6).
    vehicle_source: Mapped[str | None] = mapped_column(String(16), nullable=True)  # "stock" | "manual"
    stock_item_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the inventory context (StockItem.id). No DB-level FK."
    )
    # Rule 2's display label (the stock number), copied once when the car is
    # put on the offer (KAN-157, Anto 2026-11-03, option A: a stock number
    # never changes), and when the number and the car's name were last read
    # from Stock: every stock freeze, «Aktualisieren» included (KAN-1167).
    # Cleared with stock_item_id.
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
    # WP-8 PR-3 — a manual configuration has no stock item to price from,
    # so the seller enters this directly; unlike a stock vehicle's price
    # (frozen from live data, ADR-041), this is a plain mutable field with
    # no external source to protect against, same posture as vehicle_label.
    manual_base_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)

    # WP-8 PR-2 (S-D03) — the Leasing container is a refused calculator:
    # free-text inputs only, captured so a later real calculator can be
    # dropped in without a schema change, never computed here.
    leasing_down_payment: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    leasing_term_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    leasing_km_per_year: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # WP-8 PR-3 (ADR-041) — frozen once, from app.inventory.public.
    # get_stock_item_pricing's plain dict, never re-read from live stock
    # data afterward: "a later catalogue correction never changes an
    # existing offer" (confirmed live, verbatim, on the reference
    # prototype's own Preisaufbau footer). Re-frozen only if the vehicle
    # identity itself changes (a different stock item, or manual details
    # edited) — see services/snapshot.py::freeze_vehicle_snapshot.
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

    # WP-8 PR-3 — pricing.build_up()'s materialized result. base -> options
    # -> list -> accessories -> total -> discount -> price (FR-S spec's own
    # level order). discount_type/discount_value are the seller's input;
    # everything else here is derived, never independently editable.
    base_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    options_total: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    list_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    accessories_total: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    total_before_discount: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    discount_type: Mapped[str | None] = mapped_column(String(16), nullable=True)  # "percent" | "amount"
    discount_value: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    discount_amount: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    # Materialized total — pricing.build_up()'s final `grossPrice`. What
    # the grid and this row itself display; the printed document's own
    # ONE price (ADR-057/S-D10) is this same figure, VAT included. The
    # document's one VAT line is the component contained in it, computed
    # at render time (document.py::_compute_vat_amount, ADR-098) and never
    # stored here; nothing is ever added on top.
    gross_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)

    # WP-8 PR-3 (ADR-049/ADR-029) — «Kostenbasis»: what the stock car cost,
    # VAT included, Stock's figure as of the last build-up (KAN-1327,
    # services/pricing.py::cost_basis_of); None for a manual configuration,
    # which has no real stock-item cost to compare against. Entity-private: no
    # group-read endpoint exists anywhere for sales_offer/sales_contract or
    # sales_deal (see app/sales/models/deal.py's own docstring) — that
    # absence, not a filtered column, is what ADR-029 relies on here.
    cost_basis: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    margin: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)

    # The vehicle-mdm record of the traded-in car, when the register already
    # holds it: since KAN-189 (Anto, 2026-10-31 B / 2026-11-01 A) the trade-in
    # only LINKS an existing record (vehicle.public.match_vehicle) and creates
    # none, and allocates no owner/keeper; a VIN-only trade-in keeps
    # trade_in_vin, and the car enters the register at its purchase
    # (ADR-103), when its contact is recorded as former owner and keeper
    # (contact.trade_in_purchased). Sales never owns the vehicle.
    trade_in_vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the vehicle context (VehicleMdm.id). No DB-level FK."
    )
    trade_in_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    trade_in_vin: Mapped[str | None] = mapped_column(String(17), nullable=True)
    # KAN-1621: the car's first registration and km as its valuation holds them, printed on the
    # offer and the Kaufvertrag. Written by `services/trade_in.py` alone; null without a valuation.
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
    # S-D04: the valuation is a read-only REFERENCE — Sales never copies
    # its inputs/deductibles, only its id and final_offer (three-column
    # pointer, same shape as app.inventory.StockItem.valuation_ref_*).
    trade_in_valuation_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the valuation context (Valuation.id). No DB-level FK."
    )
    # The FINAL OFFER (ADR-060's own tradeInValue) — what the contact
    # sees on the document, never the valuation's raw net-after-deductions
    # figure and never the entity-private purchase price below.
    trade_in_value: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    # S-D04: "deductibles + final-offer are separate" from what the
    # dealership will actually book on acquisition — entity-private
    # (never on the contact document), seller-adjustable independently of
    # trade_in_value (the negotiated trade-in offer and the eventual
    # Wagenbuch acquisition entry are not required to be the same number).
    trade_in_purchase_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    # Materialized = gross_price - trade_in_value (confirmed live "Zu
    # bezahlen" stat).
    payable: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)

    cancelled_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # KAN-928 PR-2 (FR-S-10, «Wieder öffnen»): the status the offer was
    # cancelled from, so a reopen gives back a draft as a draft and a sent
    # offer as sent. Set by `cancel_offer`, cleared by the reopen; an offer
    # cancelled before the column existed has none and reopens as a draft.
    status_before_cancel: Mapped[OfferStatus | None] = mapped_column(StoredEnum(OfferStatus, length=16), nullable=True)
    # KAN-928 PR-2 (FR-S-10, «Löschen», soft delete): a deleted offer is gone
    # from every screen and every read (404) but kept, with its versions and
    # documents, under the retention rules (PRD-Sales v2 §Data protection).
    # Who deleted it is `updated_by` and the audit row `sales_offer_deleted`.
    deleted_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    # KAN-12 / PRD-Sales v2's own versioning section: "`Copy Offer` starts
    # a new lineage at version 1 and records `copiedFromOfferId`." A real
    # FK (unlike the cross-context GUID columns above) — this points at
    # another row in this SAME table/context, so rule 2's "no cross-context
    # FK" doesn't apply. Nullable: most offers are not copies, and a copy
    # outlives a source draft that was removed (KAN-1695).
    copied_from_offer_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("sales_offer.id", ondelete="SET NULL"), nullable=True, index=True
    )

    @property
    def named(self) -> str:
        """The offer as a refusal's sentence names it: by its number, or a draft without one."""

        return f"Offer {self.offer_number}" if self.offer_number is not None else "This draft offer"


@event.listens_for(SalesOffer, "before_update")
def _stamp_edit(_mapper: Any, _connection: Any, offer: SalesOffer) -> None:
    """`version` goes up on every write a person makes to the offer, its lines or its trade-in, and
    on no other: so it is what `edited_at` follows, whichever service wrote."""

    if inspect(offer).attrs.version.history.has_changes():
        offer.edited_at = utcnow()


# KAN-1695 (ADR-508): an offer is deleted for good only while it is a draft no contract was ever
# made from. The database holds it too, as it does for the versions that go with the offer (`version.py`).
# «Löschen» is no such delete: it sets `deleted_at`. The Sales migration `d5f2a8c03e71` installs the same text.
_REFUSE_DELETION = (
    (
        "CREATE OR REPLACE FUNCTION sales_offer_refuse_deletion() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF OLD.status = 'draft' AND NOT EXISTS (SELECT 1 FROM sales_contract WHERE offer_id = OLD.id) "
        "THEN RETURN OLD; END IF; "
        "RAISE EXCEPTION 'DELETE on sales_offer is refused: only a draft without a contract is removed (KAN-1695)' "
        f"USING ERRCODE = '{REFUSED_SQLSTATE}'; END $$"
    ),
    (
        "CREATE OR REPLACE TRIGGER trg_sales_offer_refuse_deletion BEFORE DELETE ON sales_offer "
        "FOR EACH ROW EXECUTE FUNCTION sales_offer_refuse_deletion()"
    ),
)
for _statement in _REFUSE_DELETION:
    event.listen(SalesOffer.__table__, "after_create", DDL(_statement).execute_if(dialect="postgresql"))
