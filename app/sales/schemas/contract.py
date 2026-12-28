"""SalesContract schemas (WP-8 PR-1)."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.core.i18n import SwissLanguage
from app.core.permissions import MARGIN_FIGURE, SALES_FIGURE
from app.core.schemas import CamelModel
from app.core.validators import DecimalStr
from app.platform.public import StandardTextSlot
from app.sales.models.contract import ContractStatus, FinancingKind, TradeInReceivedSource
from app.sales.schemas.offer import LeasingFiguresUpdate, OfferContainerState


class ContractCreate(CamelModel):
    # Exactly one of offer_id, contact_id and stock_item_id (KAN-276, Anto
    # 2026-10-11: "no empty contracts"; KAN-307, Anto 2026-10-12: a contract
    # can start from a car like an offer does). A contract with none had no
    # buyer, no vehicle and no price, and could still be completed and
    # signed (KAN-67).
    offer_id: uuid.UUID | None = None
    # KAN-58 — the contact→contract entry point (FR-22 "New contract" on
    # the contact row menu / 360 overflow / offers-and-contracts tab). An
    # offer already carries its own contact, so this and offer_id are
    # mutually exclusive — see the validator below.
    contact_id: uuid.UUID | None = None
    # KAN-307 — "Vertrag erstellen" on a stock car: the contract starts with
    # that car (FR-S-05 Path A, priced as the contract's own PATCH prices
    # it) and the buyer is picked inside the contract, as on an offer.
    # `vehicle_label` is still accepted with stock_item_id (and only with it), so
    # no client breaks, but ignored: the car's name is Stock's fact, copied through
    # inventory.public when the car is chosen (KAN-1167). The buyer is set
    # afterwards through ContractUpdate.contact_id.
    stock_item_id: uuid.UUID | None = None
    vehicle_label: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _exactly_one_source(self) -> "ContractCreate":
        sources = [s for s in (self.offer_id, self.contact_id, self.stock_item_id) if s is not None]
        if self.offer_id is not None and self.contact_id is not None:
            raise ValueError(
                "offerId and contactId cannot both be set — a contract born from an offer already has that "
                "offer's contact."
            )
        if len(sources) > 1:
            raise ValueError(
                "stockItemId cannot be combined with offerId or contactId — a contract starts from one of the three."
            )
        if not sources:
            raise ValueError(
                "A contract needs offerId, contactId or stockItemId — it is created from an offer, for a contact "
                "or for a car, never from nothing."
            )
        if self.vehicle_label is not None and self.stock_item_id is None:
            raise ValueError("vehicleLabel is only accepted with stockItemId.")
        return self


class ContractUpdate(LeasingFiguresUpdate):
    """KAN-67 (ADR-083) — completes or adjusts a PENDING contract: its
    vehicle (FR-S-05 Path A: a stock item; Path B: a `build` configuration;
    or a manually described car) and the seller's own pricing inputs. Every
    field is optional and applied incrementally, like the offer's autosave
    PATCH (OfferUpdate) and with the same meaning; every derived figure is
    recomputed server-side, never taken from the client. The trade-in and
    the line items have their own routes, as on the offer.

    `contact_id` (KAN-307, Anto 2026-10-12, amending ADR-083): the buyer is
    set, changed or cleared while the contract is pending, exactly as the
    offer workspace does it — a contract started from a stock car gets its
    buyer here. Confirmation refuses a contract without one
    (`missing_contact`).

    KAN-943: the three leasing figures, with the offer's own bounds
    (LeasingFiguresUpdate); `financing` follows the term.

    KAN-1376 (HO-02): the agreed deposit and its due day
    (services/contract_deposit.py); a null amount takes the day with it.
    """

    contact_id: uuid.UUID | None = None
    # KAN-948: an explicit null takes the car off the deal (deal_editing._remove_vehicle).
    vehicle_source: Literal["stock", "manual"] | None = None
    stock_item_id: uuid.UUID | None = None
    vehicle_label: str | None = Field(default=None, max_length=200)
    manual_vehicle_condition: str | None = Field(default=None, max_length=16)
    manual_base_price: DecimalStr | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    # FR-C-12, `build` mode only. Setting it makes the vehicle a
    # configuration; null detaches it.
    configuration_id: uuid.UUID | None = None
    discount_type: Literal["percent", "amount"] | None = None
    discount_value: DecimalStr | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    # KAN-200 (FR-A-37): the responsible seller, as on the offer.
    owner_user_id: uuid.UUID | None = None
    deposit_amount: DecimalStr | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    deposit_due_date: dt.date | None = None
    # KAN-1329 (FR-S-15): the warranty and the payment line, by the code of the Betrieb's text
    # (`GET /sales/contracts/{id}/terms` lists them); null is the Betrieb's default line.
    warranty_text_code: str | None = Field(default=None, min_length=1, max_length=100)
    payment_text_code: str | None = Field(default=None, min_length=1, max_length=100)


class ContractRead(CamelModel):
    id: uuid.UUID
    contract_number: str
    offer_id: uuid.UUID | None
    offer_number: str | None
    status: ContractStatus
    contact_id: uuid.UUID | None
    contact_label: str | None
    contact_locality: str | None
    owner_user_id: uuid.UUID | None = None
    owner_label: str | None = None
    vehicle_source: str | None
    stock_item_id: uuid.UUID | None
    # KAN-570: the stock car's number (KAN-157's copy; null without one).
    stock_item_label: str | None = None
    vehicle_label: str | None
    configuration_id: uuid.UUID | None = None
    configuration_label: str | None = None
    manual_vehicle_condition: str | None
    # KAN-67 — the pricing inputs and the full build-up, as on OfferRead.
    manual_base_price: Decimal | None = None
    vehicle_snapshot_frozen_at: dt.datetime | None = None
    # KAN-553 (ADR-115): «Fahrzeug im Lager geändert» — when Stock last
    # changed the car after the freeze, and which fields (listPrice,
    # effectivePrice, options, exteriorColour, odometerKm, configurationLabel).
    vehicle_changed_at: dt.datetime | None = None
    vehicle_changed_fields: list[str] | None = None
    # KAN-926: «Fahrzeug nicht mehr im Lager» — when the stock car was deleted in Stock. While it is
    # set, `vehicle-refresh`, its `dismiss` and a contract's confirmation are 409
    # `vehicle_removed_from_stock`; another car clears it.
    vehicle_removed_from_stock_at: dt.datetime | None = None
    base_price: Decimal | None = None
    options_total: Decimal | None = None
    list_price: Decimal | None = None
    accessories_total: Decimal | None = None
    total_before_discount: Decimal | None = None
    discount_type: str | None = None
    # The discount stands on the customer's offer: shown in Verkauf «ohne Preise» too (Anto, 24.12.2026, Q3 A).
    discount_value: Decimal | None = None
    discount_amount: Decimal | None = None
    gross_price: Decimal | None
    # ADR-049/029 — entity-private, like OfferRead's: no group-scoped
    # endpoint returns a contract.
    cost_basis: Annotated[Decimal | None, MARGIN_FIGURE] = None
    margin: Annotated[Decimal | None, MARGIN_FIGURE]
    trade_in_vehicle_id: uuid.UUID | None
    trade_in_label: str | None
    trade_in_vin: str | None
    trade_in_configuration_id: uuid.UUID | None = None
    trade_in_valuation_id: uuid.UUID | None
    trade_in_value: Decimal | None
    trade_in_purchase_price: Annotated[Decimal | None, SALES_FIGURE]
    payable: Decimal | None
    financing: FinancingKind | None
    # KAN-943 — the leasing figures, as on OfferRead.
    leasing_down_payment: Decimal | None = None
    leasing_term_months: int | None = None
    leasing_km_per_year: int | None = None
    # KAN-1376 (HO-02) — the deposit as agreed in the contract, frozen at signing; what is asked
    # for since is on ContractHandoverRead. A private figure (slice H-1); the day is none.
    deposit_amount: Annotated[Decimal | None, SALES_FIGURE] = None
    deposit_due_date: dt.date | None = None
    # KAN-1329: the seller's pick; null while the Betrieb's default line applies.
    warranty_text_code: str | None = None
    payment_text_code: str | None = None
    reservation_id: uuid.UUID | None
    signed_at: dt.datetime | None
    delivery_date: dt.date | None
    # KAN-539 — when «Rechnung anfordern» was done; set once, never cleared.
    invoice_requested_at: dt.datetime | None
    # KAN-1176 — who asked, by the name as it stood; null before KAN-1176 and for a system request.
    invoice_requested_by: uuid.UUID | None = None
    invoice_requested_by_label: str | None = None
    # KAN-1566 (FR-S-33) — «Eintausch ist da»: since when, noted by whom (the name as it stood) and
    # how; empty until noted. Only a note with the source `seller` can be taken back.
    trade_in_received_at: dt.datetime | None = None
    trade_in_received_by_label: str | None = None
    trade_in_received_source: TradeInReceivedSource | None = None
    is_invoiceable: bool
    # KAN-147 — migrated from the legacy `transaction` table (ADR-050): the
    # old system invoiced it, so it can be neither invoiced nor cancelled.
    is_legacy: bool
    invoice_ref: str | None
    cancelled_reason: str | None
    # KAN-67 — computed in the API's _contract_read, never stored (as on
    # OfferRead): what is still missing, and the condition the per-line
    # discount rule reads.
    containers: list[OfferContainerState] = Field(default_factory=list)
    vehicle_condition: str | None = None
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime


class ContractCancelRequest(CamelModel):
    # KAN-1330: as long as `cancelled_reason` holds.
    reason: str = Field(max_length=500)


class PlateMoveAnswer(CamelModel):
    """One other car's plate assignment the user confirmed moving the plate
    from, at the version the refusal showed (its If-Match)."""

    plate_id: uuid.UUID
    version: int


class ContractInvoiceRequest(CamelModel):
    """KAN-523 — «Rechnung anfordern» with the plate the car leaves with
    (Anto, 2026-11-01: entered in this step). `plate` and `canton` together,
    or neither («ohne Kontrollschild»). The body is optional: a request
    without one hands the car over without a plate, as before.

    When the plate is current on another car of the dealer group the request
    is refused (409 `plate_current_on_other_vehicle`, the cars in
    `details.holders` with each assignment's `version`); the user's answer is the same request
    with `moveFrom` — exactly the listed assignments at their versions."""

    plate: str | None = Field(default=None, min_length=1, max_length=16)
    canton: str | None = Field(default=None, min_length=2, max_length=2)
    move_from: list[PlateMoveAnswer] = Field(default_factory=list, max_length=2)

    @model_validator(mode="after")
    def _plate_and_canton_together(self) -> "ContractInvoiceRequest":
        if (self.plate is None) != (self.canton is None):
            raise ValueError("plate and canton are given together, or neither")
        if self.plate is None and self.move_from:
            raise ValueError("moveFrom answers about a plate; none is given")
        return self


class ContractPage(CamelModel):
    items: list[ContractRead]
    next_cursor: str | None
    total: int
    total_is_estimate: bool


class ContractTermChoiceRead(CamelModel):
    """One text of the Betrieb's list, as it would print on this contract."""

    code: str
    # The name to pick it by, per language that has one.
    titles: dict[SwissLanguage, str]
    # In the contract's language; null when a placeholder in it has no value here.
    text: str | None
    is_default: bool
    # Nexotec's sample, not yet the Betrieb's own wording («Vorlage — bitte prüfen»).
    is_sample: bool


class ContractTermRead(CamelModel):
    """One of the contract's legal texts (KAN-1329, FR-S-15), in the order they print."""

    slot: StandardTextSlot
    # What prints now, or was signed; null when nothing prints or the text cannot print.
    code: str | None
    text: str | None
    chosen_code: str | None
    # The picked text is no longer in the Betrieb's list: printing and signing refuse until another is picked.
    chosen_unavailable: bool
    # Empty once the contract is no longer pending.
    choices: list[ContractTermChoiceRead]


class ContractTermsRead(CamelModel):
    contract_id: uuid.UUID
    terms: list[ContractTermRead]


class ContractConfirmRequest(CamelModel):
    """KAN-1563 (Anto, 24.12.2026, A): «Vertrag bestätigen» signs on today's date, never another
    (`signedAt` is stamped by the server); it may name the agreed delivery day, which fills the
    handover («Übergabe», ADR-408 (1)). The body and its one field are optional: a confirmation
    without a body is what it always was."""

    delivery_date: dt.date | None = None


class ContractHandoverRead(CamelModel):
    """KAN-1375 (HO-01): the contract's agreed handover (ADR-408 (1)). `version` is the
    handover row's own, sent back as `If-Match`; 0 while the contract has none.

    KAN-1376 (HO-02): with the deposit asked for now — the signed one, or the latest agreed after
    signing (`depositAgreedAt` and by whom, the name as it stood; both null for the signed one)."""

    contract_id: uuid.UUID
    delivery_date: dt.date | None = None
    # «HH:MM», Swiss wall-clock time.
    delivery_time: str | None = None
    delivery_tentative: bool = False
    deposit_amount: Annotated[Decimal | None, SALES_FIGURE] = None
    # Whether one is asked for at all, which a reader «ohne Preise» reads without its amount.
    deposit_agreed: bool = False
    deposit_due_date: dt.date | None = None
    # «Anzahlung überfällig»: due before today in Switzerland, on a signed contract.
    deposit_overdue: bool = False
    deposit_agreed_at: dt.datetime | None = None
    deposit_agreed_by_label: str | None = None
    version: int = 0
    updated_at: dt.datetime | None = None


class ContractHandoverUpdate(CamelModel):
    """KAN-1375: «Übergabe am», its optional time and «voraussichtlich», replaced together. A
    time or the mark needs a day; past days are allowed. Every field is optional (none newly
    required): an empty body clears the appointment."""

    delivery_date: dt.date | None = None
    delivery_time: dt.time | None = None
    delivery_tentative: bool = False

    @model_validator(mode="after")
    def _a_time_needs_a_day(self) -> "ContractHandoverUpdate":
        if self.delivery_date is None and (self.delivery_time is not None or self.delivery_tentative):
            raise ValueError("deliveryTime and deliveryTentative need a deliveryDate")
        if self.delivery_time is not None and (self.delivery_time.second or self.delivery_time.microsecond):
            raise ValueError("deliveryTime is a time of day in whole minutes (HH:MM)")
        if self.delivery_time is not None and self.delivery_time.tzinfo is not None:
            raise ValueError("deliveryTime is Swiss wall-clock time, without a zone")
        return self


class ContractDepositAgreementUpdate(CamelModel):
    """KAN-1376 (HO-02, H-1b): the whole amount asked for from now on, never above «Zu bezahlen»
    nor below what was signed, and its due day; without a day it has none."""

    deposit_amount: DecimalStr = Field(gt=0, max_digits=12, decimal_places=2)
    deposit_due_date: dt.date | None = None
