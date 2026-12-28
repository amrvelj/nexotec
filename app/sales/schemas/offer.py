"""SalesOffer schemas (WP-8 PR-1). Creation takes no body: it opens an
empty draft, without a number, before anything is chosen; every field is
filled in afterward through the autosave PATCH the container workspace
uses (PR-2).
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field

from app.core.permissions import MARGIN_FIGURE, SALES_FIGURE
from app.core.schemas import CamelModel
from app.core.validators import DecimalStr, NormalisedVinOrChassisNumber
from app.sales.models.offer import OfferStatus


class OfferContainerState(CamelModel):
    """WP-8 PR-2 — one entry per workspace container, computed server-side
    (never client-derived) so the sticky footer's missing-requirements list
    and each container's own status badge always agree, by construction.
    """

    id: str  # "contact" | "vehicle" | "pricing" | "trade_in" | "leasing"
    requirement: str  # "required" | "optional"
    status: str  # "not_started" | "in_progress" | "complete" | "placeholder"


class TradeInRequest(CamelModel):
    """WP-8 PR-5 (S-D18/ADR-064) — the one-step trade-in action. Not a
    plain PATCH field set: it reads vehicle-mdm (and, since KAN-189, creates
    no record and allocates no party), so it is its own endpoint (POST /v1/sales/offers/{id}/trade-in), same
    reasoning as reservation being its own endpoint rather than a PATCH.

    KAN-331: the VIN is normalised and validated as Stock's is (FR-V-15),
    so a lower-cased or spaced spelling resolves to the car vehicle-mdm
    already holds, and a malformed one is a 422 that writes nothing.
    KAN-746: a pre-1981 car's chassis number is taken as the purchase booking
    takes it (`NormalisedVinOrChassisNumber`); the service then needs the
    deal's trade-in configuration to carry it.
    """

    vin: NormalisedVinOrChassisNumber | None = Field(
        default=None,
        description=(
            "The trade-in car's VIN, or a pre-1981 car's chassis number (1-17 letters and digits). A chassis "
            "number needs the deal's trade-in configuration to carry it, with a first registration before 1981: "
            "422 `trade_in_chassis_number_requires_configuration` otherwise."
        ),
    )
    plate: str | None = None
    canton: str | None = None
    vehicle_label: str
    final_offer: DecimalStr | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=2,
        description=(
            "The final offer (CHF incl. MWST) the seller gives for a car without a valuation; stored as "
            "`tradeInValue` and taken off what the contact pays (KAN-1331). With a valuation attached, that "
            "valuation's own final offer stands and this is ignored. Null clears it; not sent, the same car "
            "keeps its figure."
        ),
    )
    # Deprecated (KAN-562; Anto, 2026-11-11, option A): still accepted —
    # removing it would break the contract — and checked (404 outside the
    # caller's group), otherwise ignored: the former owner of a bought
    # trade-in is the contract's contact (KAN-189). The SPA no longer sends it.
    contact_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "Deprecated: ignored apart from a 404 when the contact is outside the caller's group. "
            "The former owner of a bought trade-in is always the contract's contact."
        ),
        json_schema_extra={"deprecated": True},
    )


class AttachValuationRequest(CamelModel):
    valuation_id: uuid.UUID


class LeasingFiguresUpdate(CamelModel):
    """KAN-943 — the three leasing figures and their bounds, one declaration
    for both hosts that edit them: the offer's autosave PATCH and the pending
    contract's (ADR-083, never a second copy of a rule). Never negative
    (KAN-482); free inputs, never computed (S-D03)."""

    leasing_down_payment: DecimalStr | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    leasing_term_months: int | None = Field(default=None, ge=0)
    leasing_km_per_year: int | None = Field(default=None, ge=0)


class OfferCreateRequest(CamelModel):
    """KAN-1816: `/sales/offers/new` takes the user's own empty offer again. A caller that fills its offer at
    once leaves it out: the one it would get may be open in another tab."""

    reuse_empty: bool = False


class OfferUpdate(LeasingFiguresUpdate):
    """The container workspace's own autosave PATCH (FR-S-05) — every
    field optional, applied incrementally as the seller fills in whichever
    container they touch, in any order (S-D03/FR-S-05's "non-linear"
    contract) except pricing which needs a vehicle first.
    """

    contact_id: uuid.UUID | None = None
    # KAN-948: an explicit null takes the car off the deal (deal_editing._remove_vehicle).
    vehicle_source: str | None = None  # "stock" | "manual"
    stock_item_id: uuid.UUID | None = None
    vehicle_label: str | None = None
    manual_vehicle_condition: str | None = None
    # KAN-482 (Anto, 2026-10-28: no negatives): every pricing figure the
    # contract shares with the offer takes the contract's bounds
    # (ContractUpdate) — one pricing code, one rule (ADR-083); the
    # leasing figures come from LeasingFiguresUpdate, shared too (KAN-943).
    manual_base_price: DecimalStr | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    # C-F (KAN-10, FR-C-12): Path B's configuration, `build` mode only.
    # Setting it makes the container a configuration; null detaches it.
    configuration_id: uuid.UUID | None = None
    # WP-8 PR-3 — the seller's own input into pricing.build_up(); every
    # other pricing field is derived and not client-settable.
    discount_type: Literal["percent", "amount"] | None = None
    discount_value: DecimalStr | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    # KAN-200 (FR-A-37): the responsible seller — a user of the dealership,
    # or null for "unassigned" (the sales list's own queue).
    owner_user_id: uuid.UUID | None = None


class OfferRead(CamelModel):
    id: uuid.UUID
    offer_number: str | None = Field(
        description=(
            "Taken from the Betrieb's number range when the offer is generated (`finalize`), or when a contract is "
            "made straight from the draft. Null on a draft (KAN-1695)."
        ),
    )
    status: OfferStatus
    contact_id: uuid.UUID | None
    contact_label: str | None
    contact_locality: str | None
    # KAN-200: the responsible seller (three-column pattern, label denormalised).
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
    manual_base_price: Decimal | None
    leasing_down_payment: Decimal | None
    leasing_term_months: int | None
    leasing_km_per_year: int | None
    # WP-8 PR-3 — pricing.build_up()'s materialized result (base -> options
    # -> list -> accessories -> total -> discount -> price).
    base_price: Decimal | None
    options_total: Decimal | None
    list_price: Decimal | None
    accessories_total: Decimal | None
    total_before_discount: Decimal | None
    discount_type: str | None
    # The discount stands on the customer's offer: shown in Verkauf «ohne Preise» too (Anto, 24.12.2026, Q3 A).
    discount_value: Decimal | None
    discount_amount: Decimal | None
    gross_price: Decimal | None
    # ADR-049/029 — entity-private; never exposed via any group-scoped
    # endpoint (none exists for sales_offer/sales_deal at all).
    cost_basis: Annotated[Decimal | None, MARGIN_FIGURE]
    margin: Annotated[Decimal | None, MARGIN_FIGURE]
    vehicle_snapshot_frozen_at: dt.datetime | None
    # KAN-553 (ADR-115): «Fahrzeug im Lager geändert» — when Stock last
    # changed the car after the freeze, and which fields (listPrice,
    # effectivePrice, options, exteriorColour, odometerKm, configurationLabel).
    vehicle_changed_at: dt.datetime | None = None
    vehicle_changed_fields: list[str] | None = None
    # KAN-926: «Fahrzeug nicht mehr im Lager» — when the stock car was deleted in Stock. While it is
    # set, `vehicle-refresh`, its `dismiss` and a contract's confirmation are 409
    # `vehicle_removed_from_stock`; another car clears it.
    vehicle_removed_from_stock_at: dt.datetime | None = None
    trade_in_vehicle_id: uuid.UUID | None
    trade_in_label: str | None
    trade_in_vin: str | None
    trade_in_configuration_id: uuid.UUID | None = None
    trade_in_valuation_id: uuid.UUID | None
    trade_in_value: Decimal | None
    trade_in_purchase_price: Annotated[Decimal | None, SALES_FIGURE]
    payable: Decimal | None
    cancelled_reason: str | None
    copied_from_offer_id: uuid.UUID | None
    containers: list[OfferContainerState] = Field(default_factory=list)
    # WP-8 PR-8 — computed in _offer_read, never a stored column: a stock
    # vehicle's condition lives only inside the frozen vehicle_snapshot
    # JSON blob, and a manual configuration's lives on its own dedicated
    # column; the frontend (per-line discount suppression on used
    # vehicles) needs one place to read either.
    vehicle_condition: str | None = None
    # KAN-492 — computed in _offer_reads: the offer's contract that is not
    # cancelled (KAN-147 keeps it to one). While it exists the offer is
    # read-only (KAN-408), so a screen can disable an action, with the
    # contract named, before the click instead of after the 409.
    live_contract_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "The offer's contract that is not cancelled, if any. While there is one, the offer's PATCH, line "
            "items, trade-in, trade-in valuation, finalize, cancel and document generation are refused with 409 "
            "`offer_has_contract`."
        ),
    )
    live_contract_number: str | None = Field(default=None, description="That contract's number, for display.")
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime


class OfferCancelRequest(CamelModel):
    # KAN-1624: the column's length (cancelled_reason, String(500)): one more is 422, not a database failure.
    reason: str = Field(max_length=500)


class RecentDraftRead(CamelModel):
    """One draft the user may continue (KAN-1695). Without a contact or without a car, never without both."""

    id: uuid.UUID
    contact_label: str | None
    vehicle_label: str | None
    changed_at: dt.datetime


class RecentDraftList(CamelModel):
    items: list[RecentDraftRead]


class OfferPage(CamelModel):
    items: list[OfferRead]
    next_cursor: str | None
    total: int
    total_is_estimate: bool
