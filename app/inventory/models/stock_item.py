"""The stock item (WP-7 PR-1): "this dealership commercially owns this
car." A pre-VIN factory order and a VIN'd car on the lot are the SAME
table, distinguished only by `lifecycle_status` and a null `vehicle_id` —
never a second, pipeline-only table (ADR-045's "pipeline vehicles are
stock items in inventory, never records in vehicle-mdm" cuts the other
way too: once inventory owns them, it owns them in one place).

Two axes, always independent (ADR-054): `lifecycle_status` and
`reservation_state`. Every combination is legal, including
`pipeline + reserved` (a factory order already sold) — a single merged
enum cannot express that, which is the ordinary case, not an edge case.

`lifecycle_status` has exactly THREE values. PRD-Stock's own data-spec
table (revised 2026-08-16, citing ADR-054) is authoritative here over an
earlier, stale four-value draft that included "sold": a sold (invoiced)
vehicle is never a lifecycle value, it is simply absent from the active
list (FR-I-12) — enforced by `left_stock_at IS NOT NULL` (PR-5), not a
fourth enum member. Reinforced by tests/inventory/test_inventory_stock_item.py's
own enum-shape assertion, so a future migration can't silently reintroduce
one.
"""

import datetime as dt
import enum
import uuid
from decimal import Decimal

from sqlalchemy import (
    DECIMAL,
    Boolean,
    CheckConstraint,
    ColumnElement,
    Date,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    case,
    cast,
    func,
    null,
    text,
    type_coerce,
)
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Mapped, column_property, mapped_column, query_expression
from sqlalchemy.sql.functions import FunctionElement

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, VersionedMixin
from app.core.config import get_settings
from app.core.enum_type import StoredEnum
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.types import GUID, UTCDateTime
from app.db import Base


class LifecycleStatus(str, enum.Enum):
    PIPELINE = "pipeline"
    IN_STOCK = "in_stock"
    STORNO_PENDING = "storno_pending"


class ReservationState(str, enum.Enum):
    NONE = "none"
    RESERVED = "reserved"


class StockItemCondition(str, enum.Enum):
    NEW = "new"
    USED = "used"
    DEMO = "demo"
    TAGESZ = "tagesz"


# PRD-Stock K-11 (D-09 resolved; FR-I-21, KAN-926): the one path a condition
# changes along — new → Vorführwagen (demo), new → Tageszulassung (tagesz), and
# demo ↔ tagesz. A used car never changes, and nothing goes back to new. No
# mileage or age limit (dealer discretion). «Zustand ändern» enforces it
# (`services/stock_item.py::change_condition`); every read names the car's
# targets (`StockItemRead.conditionChangeTargets`), so the dialog offers only these.
CONDITION_CHANGES: dict[StockItemCondition, frozenset[StockItemCondition]] = {
    StockItemCondition.NEW: frozenset({StockItemCondition.DEMO, StockItemCondition.TAGESZ}),
    StockItemCondition.DEMO: frozenset({StockItemCondition.TAGESZ}),
    StockItemCondition.TAGESZ: frozenset({StockItemCondition.DEMO}),
    StockItemCondition.USED: frozenset(),
}


def condition_change_targets(condition: StockItemCondition) -> list[StockItemCondition]:
    """K-11's targets from `condition`, in a stable order (by value)."""

    return sorted(CONDITION_CHANGES[condition], key=lambda c: c.value)


class TakeOverTyres(str, enum.Enum):
    """KAN-1265 PR 12 «Reifen dabei» (the board's three; Anto, 25.12.2026, ruling bb)."""

    SUMMER_MOUNTED = "summer_mounted"
    SUMMER_AND_WINTER = "summer_and_winter"
    WINTER_MOUNTED = "winter_mounted"


class EarlierOdometerSource(str, enum.Enum):
    """KAN-1265 PR 12 (rulings cc, gg): where the km a booking went below came from — the trade-in's
    valuation, else what was recorded of the car before (its own km, else its configuration's)."""

    VALUATION = "valuation"
    RECORDED = "recorded"


class AgeingBucket(str, enum.Enum):
    """WP-7 PR-7. Fixed, NOT dealer-configurable — "a configurable
    threshold is a settings screen, a migration and a per-tenant answer to
    'why is this car orange for you and green for me' for a number three
    buckets already express." Derived on read from the purchase
    date, else in_stock_at (KAN-1319, `grid_on_lot_since`), never
    stored. A SEPARATE, genuinely dealer-configurable alert-threshold
    setting (Dealership.ageing_alert_thresholds, default 30/60/90) drives
    notifications only — same underlying "days in stock" number, two
    independent consumers, never the same field or the same config
    screen.
    """

    GREEN = "green"  # 0-60 days
    AMBER = "amber"  # 61-120 days
    RED = "red"  # 121+ days


class DeleteBlocker(str, enum.Enum):
    """KAN-926 (FR-I-04): why a car cannot be deleted, in the order a refusal names them — each value is
    the 409's `details.reason` and an entry of the read's `deleteBlockedBy`. Worked out on read and
    again under the row lock (`services/stock_item_deletion.py`), never stored."""

    LEFT_STOCK = "stock_item_delete_left_stock"
    BOUGHT = "stock_item_delete_bought"
    RESERVED = "stock_item_delete_reserved"
    CONTRACT_LIVE = "stock_item_delete_contract_live"
    LISTED = "stock_item_delete_listed"
    LEDGER = "stock_item_delete_ledger"
    PURCHASE_DRAFT = "stock_item_delete_purchase_draft"


class StockNumberSequence(Base):
    """The counter Stock numbered with before KAN-1335, one row per tenant. It
    numbers nothing any more: a stock number comes from the Betrieb's
    `stock_number` range in Platform, and this row is only kept in step so that
    the code from before KAN-1335 numbers on correctly: after a rollback, or in
    a worker not yet deployed (ADR-443, `services/stock_number.py`).
    """

    __tablename__ = "stock_number_sequence"

    tenant_id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True)
    next_value: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


# An ISO 3779 VIN in Postgres's regex syntax (KAN-535): the stock VIN indexes below.
ISO_VIN_PATTERN = "^[A-HJ-NPR-Z0-9]{17}$"


class StockItem(PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "stock_item"
    __table_args__ = (
        UniqueConstraint("tenant_id", "stock_number", name="uq_stock_item_tenant_stock_number"),
        Index("ix_stock_item_tenant_lifecycle", "tenant_id", "lifecycle_status"),
        # WP-7 PR-4: at most one live reservation per item — a unique index,
        # as the migration created it (8b267a737fc8).
        Index("uq_stock_item_active_reservation_id", "active_reservation_id", unique=True),
        # KAN-111: a VIN is in a dealership's stock at most once, but only
        # among items that have not left stock — a car invoiced years ago
        # (left_stock_at set, FR-I-12) may come back, as a trade-in say, as
        # a new item; the sold row stays as history. A storno'd car keeps
        # blocking its VIN: it is still the dealership's car. The service
        # checks first, so a duplicate is a 409 with a reason
        # (services/stock_item.py::_check_vin_not_in_stock); this index is
        # what holds when two writers race past that check.
        # KAN-513: one configuration, one stock item (FR-C-11, KAN-509) — the
        # writers check under an advisory lock first (409
        # `configuration_held_by_stock_item`); this index holds for every
        # writer, one that skips the lock included. KAN-926: a deleted car
        # frees its configuration.
        Index(
            "uq_stock_item_tenant_id_configuration_id",
            "tenant_id",
            "configuration_id",
            unique=True,
            postgresql_where=text("configuration_id IS NOT NULL AND deleted_at IS NULL"),
            sqlite_where=text("configuration_id IS NOT NULL AND deleted_at IS NULL"),
        ),
        # KAN-535: the VIN index counts ISO 3779 VINs only — a pre-1981
        # car's chassis number is unique per make (Anto, option A), so two
        # cars of two makes may share one; such a car is in the dealership's
        # stock at most once by its vehicle-mdm record instead. The pattern is
        # `app.core.validators._VIN_RE`'s (tests/inventory/test_kan535_chassis_number_purchase.py
        # keeps them equal). SQLite (the fast lane) has no `~`: it keeps the
        # older, wider VIN predicate. KAN-926: a deleted car frees its VIN.
        Index(
            "uq_stock_item_tenant_id_iso_vin_in_stock",
            "tenant_id",
            "vin",
            unique=True,
            postgresql_where=text(f"vin ~ '{ISO_VIN_PATTERN}' AND left_stock_at IS NULL AND deleted_at IS NULL"),
            sqlite_where=text("vin IS NOT NULL AND left_stock_at IS NULL AND deleted_at IS NULL"),
        ),
        Index(
            "uq_stock_item_tenant_id_chassis_vehicle_in_stock",
            "tenant_id",
            "vehicle_id",
            unique=True,
            postgresql_where=text(
                f"vehicle_id IS NOT NULL AND vin !~ '{ISO_VIN_PATTERN}' AND left_stock_at IS NULL"
            ),
            sqlite_where=text("vehicle_id IS NOT NULL AND left_stock_at IS NULL"),
        ),
        # WP-7 PR-2: the defense-in-depth half of consumer idempotency — the
        # outbox harness's ProcessedEvent table already stops the SAME
        # message id from being handled twice, but this stops a genuinely
        # duplicate emission (a different message id, same business event)
        # from double-creating a pipeline item. A deleted car keeps its
        # `pipeline_ref` counted (KAN-926): a confirmation delivered again
        # finds the row and never takes the car in anew.
        Index(
            "uq_stock_item_tenant_id_pipeline_ref",
            "tenant_id",
            "pipeline_ref",
            unique=True,
            postgresql_where=text("pipeline_ref IS NOT NULL"),
            sqlite_where=text("pipeline_ref IS NOT NULL"),
        ),
        # KAN-926 (ADR-461): only a free car never bought is ever deleted, and nothing can
        # reserve, buy or sell a deleted one, whichever writer tries. Reads keyed on a record, a
        # reservation or a purchase rest on it (tests/architecture/test_stock_item_reads_say_deleted.py).
        CheckConstraint(
            "deleted_at IS NULL OR (lifecycle_status = 'pipeline' AND reservation_state = 'none' "
            "AND active_reservation_id IS NULL AND reserved_by_contract_id IS NULL AND vehicle_id IS NULL "
            "AND in_stock_at IS NULL AND purchase_price IS NULL AND left_stock_at IS NULL)",
            name="ck_stock_item_deleted_is_a_free_pipeline_car",
        ),
    )

    # Overrides TenantScopedMixin's bare column with the owner comment rule 2
    # asks for, as the migration that created the table wrote it (KAN-170).
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True, comment="Owned by the platform context (Dealership.id). No DB-level FK."
    )
    stock_number: Mapped[str] = mapped_column(String(16), nullable=False, index=True, info=IDENTIFIER_TEXT)

    # Null while lifecycle_status='pipeline' and no VIN has arrived yet
    # (ADR-045) — a pre-VIN factory order or trade-in has no vehicle-mdm
    # record at all. `vin` is denormalized from VehicleMdm once promotion
    # (PR-2) sets vehicle_id, purely so the grid and search don't need a
    # cross-context join for the one field everyone looks a car up by.
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the vehicle context (VehicleMdm.id). No DB-level FK."
    )
    vin: Mapped[str | None] = mapped_column(String(17), nullable=True, index=True, info=IDENTIFIER_TEXT)

    # Denormalized display text ("Volkswagen Käfer 1303 LS Cabriolet") —
    # populated from the catalogue when a variant is known, or typed by
    # hand for a manual/unverified configuration (FR-I-02). Never the
    # source of truth for make/model/trim; VehicleMdm's own catalogue
    # link is, once vehicle_id is set.
    vehicle_label: Mapped[str] = mapped_column(String(200), nullable=False)

    lifecycle_status: Mapped[LifecycleStatus] = mapped_column(
        StoredEnum(LifecycleStatus, length=16), nullable=False, default=LifecycleStatus.PIPELINE
    )
    reservation_state: Mapped[ReservationState] = mapped_column(
        StoredEnum(ReservationState, length=16), nullable=False, default=ReservationState.NONE
    )
    # WP-7 PR-4 (ADR-047). reserved_by_contract_id is opaque — Sales's own
    # id, never a real FK (no app.sales.Contract exists yet either). One
    # active reservation per item, enforced in services/reservation.py by
    # a row lock + state check, not a DB constraint (a partial unique
    # index on reservation_state alone can't express "at most one
    # RESERVED row," only "at most one row with this exact value," which
    # a native/portable index can't distinguish from the intent here
    # without also keying on the item itself — already true by definition
    # since these are columns on the item, not a separate table).
    reserved_by_contract_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the sales context (a future Contract.id). No DB-level FK."
    )
    active_reservation_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    condition: Mapped[StockItemCondition] = mapped_column(
        StoredEnum(StockItemCondition, length=16), nullable=False
    )

    location_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (Location.id). No DB-level FK."
    )
    # KAN-739 (rule 2's three-column pattern): the location's name beside its
    # id, read through `app.platform.public.get_location_labels` whenever the
    # id is set or changed, and kept current by the nightly
    # `inventory.location_labels`. What the Stock grid's «Standort» shows.
    location_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    location_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    odometer_km: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # KAN-1310 (ADR-439) — the car's colour. On a configured car a copy
    # of its configuration's own text (rule 2), written with the
    # configuration and following it (`services/configuration_facts.py`);
    # without a configuration, or while it names no colour, Stock's own text.
    # Stored, not read live: open offers learn a change (ADR-115), the feed
    # and the website snapshot state it, the grid sorts and filters by it.
    # AS24i's `Aussenfarbe` is mandatory and has to name the car's basic
    # colour (Schnittstellenbeschrieb v34 §4.8.1; KAN-27).
    exterior_colour: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # The body, under the same rule: on a configured car the configuration's
    # canonical `body_style` reference code (`sedan`; ADR-044), labelled by
    # the screen and mapped by the marketplace adapter; on a car without one,
    # Stock's own text. AS24i's `Aufbau` is mandatory (p8; KAN-27).
    body_style: Mapped[str | None] = mapped_column(String(64), nullable=True)
    list_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    effective_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)

    first_registration_date: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)

    # KAN-1263 (Anto, 22.12.2026) — the used car's facts the Betrieb keeps
    # about this unit. Here, beside `odometer_km`, `exterior_colour` and
    # `first_registration_date`, not on vehicle-mdm: that record is global,
    # and these are what this Betrieb knows and notes about the car it holds
    # (the note is its own, never another Betrieb's to read). All nullable —
    # null is "not recorded", never "no" — and private to the Betrieb: not on
    # the group read (ADR-055), in no event, listing, website payload or
    # marketplace feed until that is ruled.
    # «Letzte MFK»: the day of the car's last Motorfahrzeugkontrolle.
    last_mfk_date: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    # «Vorbesitzer»: how many holders the car had before this Betrieb.
    previous_owner_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # «Serviceheft lückenlos»: three states — yes, no, and null for unknown.
    service_book_complete: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # «Interne Bemerkung»: the Betrieb's own free text about the car.
    internal_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    # WP-7 PR-2 (ADR-045). Set only for an item that originated from a
    # Sales auto-create path (manual configuration or trade-in) — never
    # user-editable, the sole reason it exists is idempotency (see
    # __table_args__ above). An item added from the Stock list (the
    # configurator intake, KAN-463) never has one.
    pipeline_ref: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True, info=IDENTIFIER_TEXT)
    # KAN-632 — a trade-in's pipeline item keeps who traded the car in and
    # when the contract was signed, as `sales.contract.confirmed` said
    # (`contactId`, `signedAt`), so its purchase and storno events carry
    # them on (`tradeInContactId`, `tradeInSignedAt`) and the contact
    # context needs to ask nobody (ADR-131). A relayed fact, not a display
    # reference: no label (it would copy a contact's name nobody here
    # reads), as `reserved_by_contract_id`. Null on every other item and on
    # a trade-in created before KAN-632.
    trade_in_contact_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the contact context (Contact). No DB-level FK."
    )
    trade_in_signed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # KAN-536 (Anto, 2026-11-12, option A) — the VIN the trade-in's contract
    # holds, as `sales.contract.confirmed` said (`tradeIn.vin`): the car's
    # known future VIN. Not `vin`: that one is the car's own once Stock holds
    # it, unique among the Betrieb's live items (KAN-111) and binding on the
    # booking (`purchase_vin_mismatch`), while two contracts may carry one
    # trade-in (KAN-101). «Einkauf buchen» prefills this one and refuses
    # another (422 `trade_in_vin_differs`); it is never written again — what
    # the contract said stays as history after the purchase, a storno or a
    # VIN correction. Stock's own copy of a fact of a signed, frozen
    # contract, not another context's id: no label. A pre-1981 chassis
    # number is kept too (KAN-746: a contract holds one only with the
    # configuration carrying it, whose number decides at the booking). Null
    # on every other item and on a trade-in created before KAN-536.
    trade_in_vin: Mapped[str | None] = mapped_column(String(17), nullable=True, info=IDENTIFIER_TEXT)
    # KAN-1265 PR 9a (Anto, 24.12.2026): «Bestellung erfassen» — the dealer's order of a car not yet
    # bought: whom from, when, and the delivery date (`services/stock_order.py`, audited). The contact is
    # the three-column pattern (rule 2), kept apart from `supplier_*`: a storno clears those
    # (`purchase.storno_purchase`) and the order stays, and the booking may name another seller.
    # The label is refreshed nightly (`inventory.supplier_labels`) and follows a merge to the survivor
    # (`inventory.contact_merged`), like the booking's (KAN-1265 PR 9a-2); one left on a merged
    # contact is reported by reconciliation, never moved by the nightly job.
    order_date: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    expected_delivery: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    ordered_from_contact_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the contact context (Contact.id). No DB-level FK."
    )
    ordered_from_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ordered_from_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # KAN-1265 PR 12 «Technische Angaben» (Anto, 25.12.2026, rulings bb–dd): the take-over facts the
    # booking records beside the km — keys, tyres and the condition — internal (no event, listing or
    # customer document; not on the group read), changed later by `services/take_over.py` (audited) and
    # cleared by the storno with the other purchase facts. `odometer_earlier_*` is the mark: the higher
    # km a booking went below (its source: `EarlierOdometerSource`), kept as booked; the read shows it
    # while the car's km stays below it.
    key_count: Mapped[int | None] = mapped_column(SmallInteger(), nullable=True)
    tyres: Mapped[TakeOverTyres | None] = mapped_column(StoredEnum(TakeOverTyres, length=24), nullable=True)
    take_over_condition: Mapped[str | None] = mapped_column(Text, nullable=True)
    odometer_earlier_km: Mapped[int | None] = mapped_column(Integer, nullable=True)
    odometer_earlier_source: Mapped[EarlierOdometerSource | None] = mapped_column(
        StoredEnum(EarlierOdometerSource, length=16), nullable=True
    )
    # C-F (KAN-10, FR-C-12/FR-C-13) — the configuration this pipeline item
    # points at: a factory order (`build`) or a car being bought in
    # (`record`), added from the Stock list or created by a contract's
    # confirmation. "The configuration is what the pipeline item points at,
    # not a replacement for it" (PRD-Configurator). Three-column pattern,
    # owned by the vehicle context, no FK (rule 2). Goods-in verification
    # (WP-7) reads it; it never writes vehicle-mdm (ADR-070).
    configuration_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True,
        comment="Owned by the vehicle context (VehicleConfiguration.id). No DB-level FK.",
    )
    configuration_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    configuration_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # Set once, by promotion (pipeline.promote_and_flush — purchase booking
    # since KAN-446), the moment lifecycle_status
    # flips pipeline -> in_stock. Ageing (PR-7) is derived from this, never
    # from created_at — a factory order's time in the pipeline doesn't
    # count as ageing on the lot.
    in_stock_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    # WP-7 PR-3: purchase / landed cost / fiktiver Vorsteuerabzug
    # (Art. 28a MWSTG). ADR-057 — there is NO vatTreatment field anywhere;
    # notional_input_tax_* is a purchase-side fact, never shown to a
    # contact, never a per-vehicle "VAT treatment" the way pre-2010
    # Margenbesteuerung was.
    # KAN-465 (PRD-Stock: supplier = reference + label; Anto, 2026-11-21,
    # option A): the supplier is a contact with the supplier role, owned by the
    # contact context — the three-column pattern (rule 2), no FK. Every booking
    # since names one; a booking from before KAN-465 keeps the name typed then
    # as its label, with no contact (`supplier_contact_id` NULL). The label is
    # refreshed nightly (`inventory.supplier_labels`) and follows a contact
    # merge (`inventory.contact_merged`).
    supplier_contact_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True,
        comment="Owned by the contact context (Contact.id, a contact with the supplier role). No DB-level FK.",
    )
    supplier_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    supplier_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    supplier_is_vat_registered: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    purchase_date: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    purchase_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    purchase_invoice_ref: Mapped[str | None] = mapped_column(String(120), nullable=True, info=IDENTIFIER_TEXT)
    # KAN-920 (ADR-254): no landed-cost figure here. The costs of acquiring
    # the car are Wagenbuch `landed_cost` lines (stock_item_ledger), the
    # purchase dialog's «Nebenkosten» among them; the margin's cost basis sums
    # them (services/margin.py).
    # Prefilled automatically from supplier_is_vat_registered (false for a
    # VAT-registered business, true for a private individual) — an admin
    # override is permitted but always produces its own audit entry
    # (services/purchase.py::override_notional_input_tax), never a silent
    # overwrite.
    notional_input_tax_applicable: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    notional_input_tax_rate: Mapped[Decimal | None] = mapped_column(DECIMAL(5, 2), nullable=True)
    notional_input_tax_amount: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    notional_input_tax_overridden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # WP-7 PR-5 (ADR-052) — a replicated fact, set by record_purchase once
    # BOTH the VIN is known and the purchase is booked; Sales' invoicing
    # needs it, contract confirmation does not (KAN-100). Columns
    # land here (PR-3) since record_purchase is what first needs them; the
    # full reconciliation-against-finance.invoice.issued logic is PR-5.
    is_invoiceable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # FR-I-12: a sold (invoiced) item leaves the active list — enforced by
    # filtering WHERE left_stock_at IS NULL, never a 4th lifecycle value.
    left_stock_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # KAN-926 (FR-I-14, ADR-440): the Standtage at the last nightly ageing check — what makes
    # the ageing alert fire once per threshold (`services/ageing_alert.py`, the one writer). Null
    # until the check has seen the car, and never raised while the car is reserved (KAN-1671).
    # Never shown: `daysInStock` is computed on read.
    ageing_checked_days: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # KAN-1265 PR 6 (Anto, 22.12.2026): «Nicht inserieren» — one choice per car covering every
    # listing (AutoScout24 and the Betrieb's website). Set by the dealer's mark, cleared by its
    # undo and by publishing the car on any channel (`services/not_for_listing.py`), each audited.
    # Who marked it: the user id and the name as it stood — a record of its moment, never
    # refreshed (ADR-386's pattern, as the contract's `invoice_requested_by`). All three null
    # while the car is not marked.
    not_for_listing_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    not_for_listing_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    not_for_listing_by_label: Mapped[str | None] = mapped_column(String(200), nullable=True)

    # KAN-926 (FR-I-04, ADR-461): a free pipeline car the dealer deleted. The row stays (Sales'
    # offers and Stock's own redelivery check name it), every read leaves it out through
    # `not_deleted()`, and there is no undo: the car is taken in again as a new item. Who deleted it:
    # the user id and the name as it stood, as `not_for_listing_*`; no name for the system.
    # `services/stock_item_deletion.py` is the one writer.
    deleted_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    deleted_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    deleted_by_label: Mapped[str | None] = mapped_column(String(200), nullable=True)

    # WP-7 PR-9 (FR-I-22) — the base price a factory-option list adds on
    # top of. listPrice = basePrice + Σ options[].price when any options
    # exist; the plain typed-value listPrice above stands alone for the
    # ordinary used-car case (no options, condition=used).
    base_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)

    # WP-7 PR-9 — a denormalized POINTER only (ADR-066/ADR-048). Stock
    # never stores its own copy of a valuation's inputs/deductibles/net;
    # app.valuation is the single writer of the real record (no FK — a
    # cross-context id). Set on a trade-in's pipeline item when it is
    # created from a confirmed contract (KAN-101, services/pipeline.py).
    valuation_ref_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    valuation_ref_amount: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    valuation_ref_valued_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    valuation_ref_source: Mapped[str | None] = mapped_column(String(120), nullable=True)


def not_deleted(item: type[StockItem] = StockItem) -> ColumnElement[bool]:
    """The car was not deleted (KAN-926, ADR-461). Every read of `StockItem` carries it in its own
    statement, or stands with its reason in `tests/architecture/test_stock_item_reads_say_deleted.py`.
    `item` is an alias of the model where a statement reads it twice."""

    return item.deleted_at.is_(None)


class PlateText(TypeDecorator[str]):
    """The type of the grid's plate value: text that is an identifier («ZH 123456»), so a sort
    keeps byte order rather than the word collation (ADR-190), as on the Vehicles grid."""

    impl = String
    cache_ok = True


class ReferenceCodeText(TypeDecorator[str]):
    """KAN-1321: the type of the grid's «Treibstoff» and «Getriebe» values — a canonical reference
    code (ADR-044), so a sort keeps byte order rather than the word collation (ADR-190), as every
    coded column on the list-query layer sorts by its stored code."""

    impl = String
    cache_ok = True


# KAN-1129 PR-4b (ADR-361): the Stock grid's «Kontrollschild» cell when the grid sorts by it — the
# car's current plate in the CALLER's group's register, Vehicle's answer as plain values, bound per
# request (`services/stock_grid.py::read_stock_plates`, `with_expression`). Never stored on the item;
# every other read sees NULL. Named `grid_*` so no from-attributes read picks it up.
StockItem.grid_plate = query_expression(type_coerce(null(), PlateText()))  # type: ignore[attr-defined]

# KAN-1322 (Anto, 22.12.2026, KAN-1205): the Stock grid's «Marge» when the grid sorts by it — the
# margin `services/margin.py::grid_margin_expression` works out in SQL for the Betrieb's VAT rate,
# bound per request (`with_expression`), the same figure the read's `margin` carries. Never stored;
# every other read sees NULL. Named `grid_*` so no from-attributes read picks it up.
StockItem.grid_margin = query_expression(cast(null(), DECIMAL(12, 2)))  # type: ignore[attr-defined]

# KAN-1321 (Anto, 22.12.2026, KAN-1205): «Treibstoff», «Getriebe» and «PS» when the grid sorts by
# them — Vehicle's facts as plain values, bound per request (`services/stock_car_facts.py`,
# `with_expression`). Never stored; every other read sees NULL. Named `grid_*` as above.
StockItem.grid_fuel_type = query_expression(type_coerce(null(), ReferenceCodeText()))  # type: ignore[attr-defined]
StockItem.grid_transmission = query_expression(type_coerce(null(), ReferenceCodeText()))  # type: ignore[attr-defined]
StockItem.grid_power_ps = query_expression(type_coerce(null(), Integer()))  # type: ignore[attr-defined]


class swiss_day_start(FunctionElement[dt.datetime]):
    """The start of a calendar day in Switzerland (the session zone), as an instant: the moment a
    date-only business fact is booked at, as `services/purchase.py::_start_of_swiss_day` reckons it
    in Python (KAN-1319)."""

    type = UTCDateTime()
    inherit_cache = True
    name = "swiss_day_start"


@compiles(swiss_day_start, "postgresql")
def _swiss_day_start_postgresql(element: swiss_day_start, compiler: object, **kw: object) -> str:
    zone = get_settings().session_timezone.replace("'", "''")
    (day,) = element.clauses
    return f"(CAST({compiler.process(day, **kw)} AS TIMESTAMP) AT TIME ZONE '{zone}')"  # type: ignore[attr-defined]


@compiles(swiss_day_start)
def _swiss_day_start_other(element: swiss_day_start, compiler: object, **kw: object) -> str:
    # The SQLite fast lane only (never verification, ADR-011): the day's midnight, unzoned.
    (day,) = element.clauses
    return f"datetime({compiler.process(day, **kw)})"  # type: ignore[attr-defined]


# KAN-1319 (Anto, 22.12.2026: «from the purchase date»): the moment a car's Standtage count from —
# the start of the Swiss day of its recorded purchase date, else (no purchase recorded) the moment
# it came on the lot. `services/stock_item.py::compute_days_in_stock` reckons the same in Python;
# the grid sorts and filters «Standtage» and the ageing cue by this one expression.
StockItem.grid_on_lot_since = column_property(  # type: ignore[attr-defined]
    type_coerce(
        case(
            # Never in stock (pipeline): no Standtage, whatever purchase date it carries.
            (StockItem.in_stock_at.is_(None), null()),
            else_=func.coalesce(swiss_day_start(StockItem.purchase_date), StockItem.in_stock_at),
        ),
        UTCDateTime(),
    ).label("grid_on_lot_since"),
    deferred=True,
)
