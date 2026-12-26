"""Valuation (WP-8 PR-5) — the 11th bounded context (ADR-066/ADR-048 as
amended, FR-V-09/FR-V-17). "A dated commercial opinion, not a vehicle
fact" (PRD-Vehicles' own module-decomposition table) — tenant-private even
within a group (ADR-029), unlike vehicle identity, which is global. This
is why it is not filed under `app.vehicle`.

Creatable with no contact, no offer and no vehicle in the register
(confirmed live, verbatim, on the reference prototype's own create
dialog: "Ohne Kunde, ohne Offerte, ohne Fahrzeug im Bestand"). `vehicle_id`
is therefore nullable, and — when null — the vehicle's own facts
(make/model/trim/plate/VIN/mileage/first registration) are captured
directly on this row, since there is no vehicle-mdm record to hold them.
When a VIN IS given, `services/valuation.py::create_valuation` links the
vehicle-mdm record the register already holds for it (`match_vehicle`, a
read) and sets vehicle_id; it creates none (KAN-189, Anto 2026-10-31 B,
ADR-070 as amended): a car enters the register when it is bought.

Lifecycle draft -> valid -> expired -> used is evaluated ON READ from
`is_draft`/`valid_until`/`used_at` — never stored, never repaired by a
nightly job (services/valuation.py::derive_status). A vehicle carries a
LIST of valuations: the newest is current, older ones stay readable as
superseded and are never edited or deleted — `supersedes_valuation_id`
records the lineage when "Neu bewerten" replaces an existing one.
"""

import datetime as dt
import enum
import uuid
from decimal import Decimal

from sqlalchemy import DECIMAL, JSON, Boolean, Date, ForeignKey, Integer, String, TypeDecorator, case, func, type_coerce
from sqlalchemy.orm import Mapped, column_property, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, VersionedMixin
from app.core.enum_type import StoredEnum
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.types import GUID, UTCDateTime
from app.db import Base


class ValuationSource(str, enum.Enum):
    AUTO_I_DAT = "auto_i_dat"
    MANUAL = "manual"


class ResidualTableState(str, enum.Enum):
    """KAN-552 — what became of a quote's residual-value table: loaded, not in
    the dealer's licence (403), unavailable (failure, timeout, open breaker), or
    the provider's own «cannot» for this car."""

    PRESENT = "present"
    NOT_IN_CONTRACT = "not_in_contract"
    UNAVAILABLE = "unavailable"
    DECLINED = "declined"


class ValuationProviderQuote(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """KAN-552 (Anto, 2026-11-09, option A) — the identAPI's answer for one
    configured car, fetched on the advisor's click before the valuation is
    created, and referenced by it. Stored so the provider figure on a
    valuation is the provider's, never typed; a valuation is never edited
    after creation (ADR-066), so the quote comes first. Written once, never
    updated. Tenant-private like the valuation (ADR-029).

    Kept as long as a valuation references it; one no valuation references is
    deleted ten years after `fetched_at` (KAN-599; Anto, 2026-11-13, option A;
    services/provider_quote_retention.py). No maximum age backs a valuation.

    «Wert auto-i-dat» is the trade-in (exchange) price, vehicle plus options;
    purchase and sale prices are kept beside it (Anto, 2026-11-09)."""

    __tablename__ = "valuation_provider_quote"

    configuration_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True,
        comment="Owned by the vehicle context (VehicleConfiguration.id). No DB-level FK.",
    )
    configuration_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    configuration_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    # What was asked — a valuation may reference the quote only for the same car,
    # first registration and mileage (services/provider_quote.py).
    fz_key: Mapped[str] = mapped_column(String(64), nullable=False)
    model_year: Mapped[int] = mapped_column(Integer, nullable=False)
    first_registration: Mapped[dt.date] = mapped_column(Date(), nullable=False)
    mileage: Mapped[int] = mapped_column(Integer, nullable=False)
    option_keys: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)

    # What the provider answered (CHF, as delivered).
    exchange_price: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    purchase_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    sale_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    vehicle_exchange_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    options_exchange_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    kilometre_correction_exchange: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    kilometre_expected: Mapped[int | None] = mapped_column(Integer, nullable=True)
    exchange_range_from: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    exchange_range_to: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    # The provider's "manually" flag: its figure invites a manual correction.
    provider_manual: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # [{de, fr, it, en}] — provider text, shown as delivered (ADR-044).
    screen_messages: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    print_messages: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)

    residual_table_state: Mapped[ResidualTableState] = mapped_column(
        StoredEnum(ResidualTableState, length=16), nullable=False
    )
    # [{durationMonths, kmPerYear, totalPercent, totalPrice}] — the predefined table, one request.
    residual_table: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)

    # The call-log correlation id of the requests that produced this quote.
    provider_request_ref: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    # Indexed for the daily retention purge (KAN-599,
    # services/provider_quote_retention.py), which reads by fetch date.
    fetched_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)


class ValuationNumberSequence(Base):
    """Per-tenant row-lock allocator for `B-000001`-style numbers — same
    idiom as app.inventory's StockNumberSequence. Per-tenant, not
    per-group or global, matching ADR-029: a valuation is private to the
    legal entity, not shared group-wide the way vehicle identity is.
    """

    __tablename__ = "valuation_number_sequence"

    tenant_id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True)
    next_value: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class Valuation(PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "valuation"

    valuation_number: Mapped[str] = mapped_column(String(16), nullable=False, index=True, info=IDENTIFIER_TEXT)

    # Null = no vehicle in the register yet (confirmed live). When set,
    # the make/model/trim/vin fields below stay populated too — denormalized
    # for display without a cross-context join, same posture as
    # app.inventory.StockItem.vehicle_label.
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the vehicle context (VehicleMdm.id). No DB-level FK."
    )
    vehicle_make: Mapped[str | None] = mapped_column(String(100), nullable=True)
    vehicle_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    vehicle_trim: Mapped[str | None] = mapped_column(String(200), nullable=True)
    vehicle_plate: Mapped[str | None] = mapped_column(String(16), nullable=True, info=IDENTIFIER_TEXT)
    # A code, not a word: it sorts in byte order (ADR-190, KAN-461 PR-4a).
    vehicle_vin: Mapped[str | None] = mapped_column(String(17), nullable=True, index=True, info=IDENTIFIER_TEXT)
    vehicle_first_registration: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    mileage: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # C-F (KAN-10, FR-C-14 amending FR-V-17) — the `record`-mode
    # configuration this valuation was captured from. A valuation made this
    # way creates **no vehicle-mdm record** (ADR-070); `vehicle_id` is set
    # only when the configuration already links an existing vehicle.
    # Three-column pattern, no FK (rule 2).
    configuration_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True,
        comment="Owned by the vehicle context (VehicleConfiguration.id). No DB-level FK.",
    )
    configuration_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    configuration_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    # Null = "Ohne Kunde" (confirmed live filter chip — the standalone
    # application's own unattached case, FR-V-17).
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the contact context. No DB-level FK."
    )
    contact_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # KAN-945 — rule 2's third column: when `contact_label` was last read
    # from the contact context (create, «Kontakt zuordnen», the signing's
    # buyer, and `valuation.contact_merged`). Null on rows written before.
    contact_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    source: Mapped[ValuationSource] = mapped_column(
        StoredEnum(ValuationSource, length=16), nullable=False
    )
    provider_value: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    # IHR EINTAUSCHANGEBOT (confirmed live) — the final trade-in offer.
    # Deliberately separate from provider_value minus deductions: "das
    # Eintauschangebot darf vom Wert nach Abzügen abweichen — das ist die
    # Verhandlung" (the create dialog's hint; the word is Anto's, KAN-948).
    final_offer: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    note: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    valid_from: Mapped[dt.date] = mapped_column(Date(), nullable=False)
    valid_until: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)

    # The only stored lifecycle fact besides valid_until/used_at — everything
    # else (valid/expired) is derived on read. A draft is never counted as
    # "valid" regardless of its own valid_until.
    is_draft: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Set when the first contract carrying this valuation as its trade-in
    # is confirmed (app.valuation.public.consume_valuation_for_contract,
    # KAN-101), or by hand («Als verwendet markieren») only when a signed
    # contract carries it — only a signed deal uses a valuation (KAN-115).
    # Further contracts may carry it too (Anto, 2026-09-29). Cleared by the compensating
    # revert_valuation_use when that confirmation's own transaction failed, or
    # by the dealer manager's «Verwendung aufheben» while no signed contract
    # carries it (KAN-253); once a contract is signed on it, "used" is
    # terminal (ADR-066).
    used_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    supersedes_valuation_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)

    # KAN-552 — the provider quote this valuation's provider figure came from.
    # With `source = auto_i_dat` the figure is the quote's trade-in price; with
    # `manual` beside a quote the advisor overrode it, and both are shown.
    provider_quote_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("valuation_provider_quote.id", name="fk_valuation_provider_quote_id"), nullable=True, index=True
    )


class ValuationDeduction(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """Append-alongside-the-valuation child rows — a valuation is never
    edited after creation (ADR-066), so these are written once, at
    create_valuation time, same-transaction, never updated individually.
    """

    __tablename__ = "valuation_deduction"

    valuation_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


# KAN-461 PR-4a (ADR-179): the valuation list's worked-out columns, never stored - deferred, so no
# other read loads them. «Fahrzeug» is what the list's cell shows: make, model and trim, else the VIN.
Valuation.grid_vehicle = column_property(  # type: ignore[attr-defined]
    type_coerce(
        func.coalesce(
            func.nullif(func.concat_ws(" ", Valuation.vehicle_make, Valuation.vehicle_model, Valuation.vehicle_trim), ""),
            Valuation.vehicle_vin,
        ),
        String(),
    ).label("grid_vehicle"),
    deferred=True,
)
# The status, derived on read as `services/valuation.py::derive_status` derives it (ADR-066: never
# stored): used, else draft, else expired once `valid_until` has passed, else valid. «Now» is
# `now()` here - the start of the transaction - and the application's clock in derive_status: only a
# valuation whose validity ends in the milliseconds between the two can read differently in the
# filter and on its row.
Valuation.grid_status = column_property(  # type: ignore[attr-defined]
    type_coerce(
        case(
            (Valuation.used_at.is_not(None), "used"),
            (Valuation.is_draft.is_(True), "draft"),
            (Valuation.valid_until < func.now(), "expired"),
            else_="valid",
        ),
        String(),
    ).label("grid_status"),
    deferred=True,
)
# The status sorts in the order a valuation passes it: draft, valid, expired, used.
Valuation.grid_status_rank = column_property(  # type: ignore[attr-defined]
    type_coerce(
        case(
            (Valuation.used_at.is_not(None), 4),
            (Valuation.is_draft.is_(True), 1),
            (Valuation.valid_until < func.now(), 3),
            else_=2,
        ),
        Integer(),
    ).label("grid_status_rank"),
    deferred=True,
)


class PlateSortKey(TypeDecorator[str]):
    """The plate's sort key is an identifier («ZH348117»), so a sort keeps byte order rather than
    the word collation (ADR-190; `is_plain_text_column` is False for a TypeDecorator)."""

    impl = String
    cache_ok = True


# KAN-461 (Anto, 2026-12-15): the plate column sorts by the plate as one spelling - upper case,
# without spaces, dots or dashes - so a valuation stored as typed before KAN-948 («zh-348.117»)
# sorts where the list shows it («ZH 348117»), as the filter and the search compare it (KAN-1111).
Valuation.grid_plate_sort = column_property(  # type: ignore[attr-defined]
    type_coerce(
        func.replace(func.replace(func.replace(func.upper(Valuation.vehicle_plate), " ", ""), ".", ""), "-", ""),
        PlateSortKey(),
    ).label("grid_plate_sort"),
    deferred=True,
)
