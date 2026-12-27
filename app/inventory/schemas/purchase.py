import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated

from pydantic import Field, field_validator

from app.core.permissions import STOCK_FIGURE
from app.core.schemas import CamelModel
from app.core.validators import DecimalStr, NormalisedVinOrChassisNumber, normalise_vin
from app.inventory.models.stock_item import TakeOverTyres


class RecordPurchaseRequest(CamelModel):
    """The purchase booking (`POST …/purchase`). KAN-1693 (Anto, 11.12.2026, KAN-929 Q3 option A): refused with 409
    `purchase_requires_vat_rate` (`stockItemId`) while the Betrieb has no VAT rate, whoever the supplier is, before
    anything is written — the fiktiver Vorsteuerabzug and the margin's cost basis need it. A rate of 0 is a rate."""

    supplier_contact_id: uuid.UUID = Field(
        description=(
            "KAN-465 (PRD-Stock: supplier = reference + label; Anto, 2026-11-21, option A): the supplier — a "
            "contact of this Betrieb's group, picked by contact search: a business holding the supplier role, or "
            "a private individual with any role or none (KAN-1262: a private seller stays a plain contact). Its "
            "name is copied beside it as `supplierLabel`. 422 `supplier_contact_unknown` for an id naming no "
            "contact of the group, `supplier_contact_merged` for a merged one (book with the contact it was "
            "merged into), `supplier_role_missing` for a business without the supplier role (give it the role "
            "first). Replaces "
            "the free-text `supplierName` (a breaking change, accepted: the SPA is the only client)."
        )
    )
    supplier_is_vat_registered: bool = Field(
        description=(
            "Whether the supplier is VAT-registered — it drives the notional input tax prefill (Art. 28a MWSTG). "
            "The dialog prefills it from the contact (a confirmed VAT status says it; an unconfirmed private "
            "individual is not registered; an unconfirmed business is the user's call). A value other than the "
            "contact's own (when the contact tells one) is audited as `supplier_vat_status_overridden` (KAN-465)."
        )
    )
    purchase_price: DecimalStr = Field(
        description=(
            "The Einstandspreis in CHF, as typed: without VAT when `supplierIsVatRegistered` (the supplier charges VAT; "
            "ADR-380 (3), KAN-1261), else the price paid. The margin's cost basis counts it with its VAT (KAN-1327). KAN-920: above "
            "zero (422 `price_not_positive`, `field: purchasePrice`)."
        )
    )
    purchase_date: dt.date
    purchase_invoice_ref: str | None = None
    additional_costs: DecimalStr | None = Field(
        default=None,
        description=(
            "KAN-920 (Anto, 2026-12-03, Q2 = B; ADR-254): «Nebenkosten» — Zoll, Transport and the like paid to "
            "acquire the car. Optional; booked as one Wagenbuch `landed_cost` line with the purchase (automatic, "
            "key `purchase:…`, reversed by «Einkauf stornieren»). Zero books nothing; below zero is 422 "
            "`amount_negative`. Replaces `landedCost`, the stock item's single landed-cost figure, which is "
            "retired: every Wagenbuch `landed_cost` line counts towards the margin's cost basis, as booked."
        ),
    )
    vin: NormalisedVinOrChassisNumber | None = Field(
        default=None,
        description=(
            "KAN-446 (ADR-045, FR-V-04): the car's VIN. Required to book the purchase of a pipeline item, "
            "which the booking promotes into stock with it (422 `purchase_requires_vin` without one; 409 "
            "`vin_already_in_stock` when another item of this dealership holds it in stock; a VIN typed for a car "
            "that had none, a factory order's, also when another held item carries it only on its record or its "
            "configuration, KAN-1558) — unless the item "
            "already carries its VIN (created with one, KAN-554; or stornoed, KAN-146): then it may be left out "
            "and, when sent, must be the item's own (422 `purchase_vin_mismatch`). One created with its VIN and "
            "never bought is the exception: when its configuration's VIN has changed since, the configuration's "
            "wins and the booking corrects the item's (audited `vin_corrected_at_purchase`, KAN-575). When the item's "
            "configuration carries a VIN, it must be that one (422 `configuration_vin_differs`, KAN-510; the "
            "VIN is corrected on the configuration). A trade-in whose configuration carries none is bought under "
            "the VIN its contract holds (the item's `tradeInVin`; 422 `trade_in_vin_differs`, KAN-536). On an item already in stock it may be sent and must be "
            "the item's own (422 `purchase_vin_mismatch`). KAN-535 (ADR-103 as amended): a car first registered before "
            "1981 may be bought under its chassis number (1 to 17 letters and digits) instead: its configuration "
            "must carry that number (422 `chassis_number_requires_configuration`), a first registration before "
            "1981 (422 `chassis_number_requires_pre_1981_registration`) and the make (422 "
            "`chassis_number_requires_make`); its vehicle-mdm record is the number together with the make."
        ),
    )

    # KAN-1265 PR 12 «Technische Angaben» (Anto, 25.12.2026, rulings bb–dd): the km and the keys are needed
    # to book, on every car (ruling bb; required since PR 12b, which sends them — ADR-432, addendum (6)).
    odometer_km: int = Field(
        ge=0,
        # The SPA's one mileage bound (`shared/mileage.ts::MAX_MILEAGE_KM`, the workshop's `stays.MAX_MILEAGE`).
        le=9_999_999,
        description=(
            "KAN-1265 PR 12: «Kilometerstand bei der Übernahme», required — the car's km, set on it with the "
            "booking (its inline edit later). Below the trade-in's valuation's km, else the one recorded before "
            "(the car's km, else its configuration's), it is booked and marked, never refused, on every car: the "
            "read's `odometerBelowEarlier` and the audit `odometer_below_at_purchase` (rulings cc, hh)."
        ),
    )
    key_count: int = Field(
        ge=0, le=20, description="KAN-1265 PR 12: «Anzahl Schlüssel» handed over (0 to 20), required."
    )
    tyres: TakeOverTyres | None = Field(default=None, description="KAN-1265 PR 12: «Reifen dabei».")
    take_over_condition: str | None = Field(
        default=None,
        max_length=2000,
        description="KAN-1265 PR 12: «Zustand bei der Übernahme», free text, internal; blank is none.",
    )


class NotionalInputTaxOverrideRequest(CamelModel):
    """FR-I-xx / Art. 28a MWSTG. `reason` is required — an override is
    always an audited entry naming the actor, the prefilled value, the
    chosen value and why (the car's audit log, `services/stock_item_audit.py`), never a
    silent overwrite.
    """

    applicable: bool
    rate: DecimalStr | None = None
    reason: str


class PurchaseStornoRequest(CamelModel):
    """FR-I-05 (KAN-146): «Einkauf stornieren» is audited with its reason —
    required, never empty."""

    reason: str = Field(min_length=1, max_length=500)
    returned_to_contact: bool = Field(
        default=False,
        description=(
            "KAN-572 (Anto, 2026-11-07, option C): the trade-in went back to the contact who traded it in, so "
            "the contact context reopens that contact as the car's owner and keeper. Only a trade-in's car "
            "(422 `storno_return_not_trade_in` otherwise); false — the default — leaves the contact's history "
            "as the purchase wrote it: the contact did hand the car over."
        ),
    )

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("reason must not be blank")
        return stripped


# KAN-1265 PR 13a (Anto, 26.12.2026, rulings oo, pp): the purchase a dealer left with «Später weitermachen».
# Every field is the form's state as typed and may be empty; the bounds are the booking's where a column needs
# them, and the booking judges the rest (a half-typed VIN, a price at zero) when it is pressed.
class PurchaseDraftWrite(CamelModel):
    """The whole draft, as the form holds it: a field left out is empty (a PUT replaces the draft)."""

    supplier_contact_id: uuid.UUID | None = Field(
        default=None,
        description="The supplier picked so far: a contact of the group (no supplier role needed until the booking).",
    )
    supplier_is_vat_registered: bool | None = None
    purchase_price: DecimalStr | None = Field(default=None, max_digits=12, decimal_places=2)
    purchase_date: dt.date | None = None
    purchase_invoice_ref: str | None = Field(default=None, max_length=120)
    additional_costs: DecimalStr | None = Field(default=None, max_digits=12, decimal_places=2)
    vin: str | None = Field(
        default=None,
        max_length=17,
        description="The VIN as typed so far, spaces dropped and upper-cased; a half-typed one is kept.",
    )
    odometer_km: int | None = Field(default=None, ge=0, le=9_999_999)
    key_count: int | None = Field(default=None, ge=0, le=20)
    tyres: TakeOverTyres | None = None
    take_over_condition: str | None = Field(default=None, max_length=2000)

    @field_validator("vin", mode="before")
    @classmethod
    def _vin_as_typed(cls, value: object) -> object:
        if isinstance(value, str):
            # The one spelling rule (KAN-244), the rest kept as typed: the booking judges it.
            return normalise_vin(value) or None
        return value

    @field_validator("purchase_invoice_ref", "take_over_condition")
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value if value.strip() else None


class PurchaseDraftRead(CamelModel):
    """`GET …/purchase-draft`: the draft as saved. Its prices follow the price rights as a booked price does
    (ruling oo): null for a reader of Bestand «ohne Preise» (`STOCK_FIGURE`)."""

    version: int = Field(description="The draft's own version: its `If-Match`, never the car's.")
    started_at: dt.datetime
    started_by: uuid.UUID | None
    started_by_label: str | None = Field(description="Who began it, the name as it stood then (never refreshed).")
    updated_at: dt.datetime
    updated_by: uuid.UUID | None
    supplier_contact_id: uuid.UUID | None = Field(
        description="The supplier picked; a contact merged since reads as the one it was merged into."
    )
    supplier_label: str | None = Field(description="The supplier's name as Contact gives it now.")
    supplier_is_vat_registered: bool | None
    purchase_price: Annotated[Decimal | None, STOCK_FIGURE]
    purchase_date: dt.date | None
    purchase_invoice_ref: str | None
    additional_costs: Annotated[Decimal | None, STOCK_FIGURE]
    vin: str | None
    odometer_km: int | None
    key_count: int | None
    tyres: TakeOverTyres | None
    take_over_condition: str | None
