"""StockItem schemas (WP-7 PR-1).

`vin` is writable only when an item is created (`StockItemCreate`, a car
whose VIN is known before it is bought — it lands in pipeline carrying it,
KAN-554) and by the promotion path
(PR-2, ADR-045) — never by an update: `StockItemUpdate` omits it, matching
app.vehicle.schemas.vehicle_mdm's own rule that a vehicle's VIN is
corrected only through VehicleMdmUpdate.

On create the VIN is normalised and then validated exactly as vehicle-mdm
validates it (KAN-244, Anto's option A). The item gets no vehicle on create:
its vehicle-mdm record is resolved from the VIN at purchase booking, never
taken from the client (KAN-244 option C; KAN-554 option A, ADR-116).
Without a VIN there is no vehicle to name: a `vehicleId` sent without one is
refused (KAN-324, Anto's option A), never stored unverified.
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BeforeValidator, Field, ValidationInfo, computed_field, field_validator, model_validator
from pydantic.alias_generators import to_camel
from pydantic_core import PydanticCustomError

from app.core.permissions import MARGIN_FIGURE, STOCK_FIGURE, VALUATION_FIGURE
from app.core.schemas import CamelModel
from app.core.validators import DecimalStr, NormalisedVin, NormalisedVinOrChassisNumber
from app.inventory.models.stock_item import (
    AgeingBucket,
    DeleteBlocker,
    EarlierOdometerSource,
    LifecycleStatus,
    ReservationState,
    StockItemCondition,
    TakeOverTyres,
    condition_change_targets,
)

# KAN-1263 (Anto, 22.12.2026) — the used car's facts a Betrieb keeps on its stock item: «Letzte
# MFK», «Vorbesitzer», «Serviceheft lückenlos» and «Interne Bemerkung». One declaration for the
# create and the PATCH, so the two cannot drift. That the MFK date is not in the future needs
# the Swiss day and is the service's check (`services/stock_item.py::refuse_last_mfk_in_future`).
INTERNAL_NOTE_LENGTH = 1000
PREVIOUS_OWNER_MAXIMUM = 99


def _trimmed_or_none(value: Any) -> Any:
    # A note of spaces is no note: trimmed, and empty stored as null.
    if isinstance(value, str):
        return value.strip() or None
    return value


PreviousOwnerCount = Annotated[int, Field(ge=0, le=PREVIOUS_OWNER_MAXIMUM)]
InternalNote = Annotated[
    Annotated[str, Field(max_length=INTERNAL_NOTE_LENGTH)] | None, BeforeValidator(_trimmed_or_none)
]

_LAST_MFK_DATE = (
    "KAN-1263 «Letzte MFK»: the day of the car's last Motorfahrzeugkontrolle. Never in the future (the Swiss "
    "day decides): 422 `last_mfk_date_in_future`. Null when not recorded."
)
_PREVIOUS_OWNER_COUNT = "KAN-1263 «Vorbesitzer»: how many holders the car had before, 0 to 99. Null when not recorded."
_SERVICE_BOOK_COMPLETE = "KAN-1263 «Serviceheft lückenlos»: true, false, or null when it is not known."
_INTERNAL_NOTE = (
    f"KAN-1263 «Interne Bemerkung»: the business's own note on the car, at most {INTERNAL_NOTE_LENGTH} characters, "
    "trimmed; an empty one is stored as null. Private to the business: on no group read, listing, website or "
    "marketplace."
)


class StockItemCreate(CamelModel):
    vehicle_label: str
    condition: StockItemCondition
    location_id: uuid.UUID | None = None
    odometer_km: int | None = Field(default=None, ge=0)  # KAN-950: never negative
    list_price: DecimalStr | None = None
    effective_price: DecimalStr | None = None
    first_registration_date: dt.date | None = None
    last_mfk_date: dt.date | None = Field(default=None, description=_LAST_MFK_DATE)
    previous_owner_count: PreviousOwnerCount | None = Field(default=None, description=_PREVIOUS_OWNER_COUNT)
    service_book_complete: bool | None = Field(default=None, description=_SERVICE_BOOK_COMPLETE)
    internal_note: InternalNote = Field(default=None, description=_INTERNAL_NOTE)
    # KAN-244 (Anto, option C): with a VIN, a vehicleId the client sends is
    # ignored, not refused, so a client that sends one today keeps working;
    # since KAN-554 (option A) the item's vehicle is resolved from the VIN
    # at purchase booking, not on create. Without a VIN (a pipeline-style create)
    # a vehicleId is refused — 422 `vehicle_id_requires_vin`, the validator
    # below (KAN-324, Anto's option A): a pipeline item has no vehicle until
    # its VIN arrives, and one stored unverified named a record nobody had
    # checked exists, or another car's, until a promotion replaced it.
    vehicle_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "Ignored when `vin` is sent: the item's vehicle is the vehicle-mdm record its VIN resolves to "
            "(found, or created) when its purchase is booked. Without a `vin` it is refused (422 "
            "`vehicle_id_requires_vin`): a pipeline item has no vehicle until it is bought."
        ),
    )
    vin: NormalisedVin | None = Field(
        default=None,
        description=(
            "The car's VIN, when it is known before the car is bought. The item still lands in pipeline "
            "(`lifecycleStatus: pipeline`, ADR-103/ADR-116): only booking its purchase puts it in stock, under "
            "this VIN. Normalised first (upper-cased, all whitespace removed), then validated as vehicle-mdm "
            "validates a VIN: 17 characters, uppercase letters and digits, never I, O or Q — otherwise 422. A "
            "VIN another item of this dealership holds (in stock, or in pipeline with it) is 409 "
            "`vin_already_in_stock`."
        ),
    )
    # C-F (KAN-10, FR-C-13) — "add to pipeline" from the Stock list: the
    # configuration the configurator just produced, `build` for a factory
    # order or `record` for a car being bought in (both modes allowed).
    configuration_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _vehicle_id_requires_vin(self) -> "StockItemCreate":
        # On the schema, not in the service, so every writer that builds a
        # StockItemCreate (the route, the contract-confirmation consumer, a
        # script) meets the rule. A named type, as a VIN's own 422 carries
        # the validator's text, so a client can tell the two apart.
        if self.vehicle_id is not None and self.vin is None:
            raise PydanticCustomError(
                "vehicle_id_requires_vin",
                "vehicleId is only accepted with a vin: a pipeline item has no vehicle until its VIN arrives, "
                "and with a vin the vehicle is resolved from it.",
            )
        return self


class StockItemCreateRequest(StockItemCreate):
    """KAN-463 (Anto, 2026-10-26/28, option A): the body of
    `POST /v1/inventory/stock-items`. Every stock vehicle a user adds enters
    through the configurator, so the public endpoint refuses a car without
    the configuration it produced — the hand-typed intake, which created a
    label with no vehicle and no technical data, is gone. Enforced here, at
    the endpoint only (Anto, decision 1a): the contract-confirmation
    consumers (FR-I-02/02b) build a `StockItemCreate` of their own and do
    not pass this door."""

    configuration_id: uuid.UUID = Field(
        description=(
            "The configuration the configurator produced for this car (`build` for a factory order, `record` "
            "for a car being bought in). Required: without it the create is 422 `configuration_required`."
        ),
    )
    # ADR-117 (2), KAN-556: a configured car's name is its configuration's
    # label, derived server-side and refreshed with it — no longer the
    # client's free text. Optional, and ignored when sent, so a client that
    # still sends it keeps working.
    vehicle_label: str | None = Field(  # type: ignore[assignment]
        default=None,
        description=(
            "Ignored: the stock item's name (`vehicleLabel`) is its configuration's label, derived by the "
            "server and refreshed whenever the configuration changes (ADR-117)."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _configuration_required(cls, data: Any) -> Any:
        # A named type, as `vehicle_id_requires_vin`'s, so a client can tell
        # this refusal from a malformed id.
        if isinstance(data, dict) and data.get("configurationId", data.get("configuration_id")) is None:
            raise PydanticCustomError(
                "configuration_required",
                "configurationId is required: a stock vehicle is added through the configurator.",
            )
        return data


class StockItemConfigurationAttach(CamelModel):
    """KAN-463 — «Konfiguration zuordnen»: links the configuration the
    configurator produced to a stock item that has none (one created by the
    retired hand-typed intake). Refused when one is already linked."""

    configuration_id: uuid.UUID


class StockItemUpdate(CamelModel):
    vehicle_label: str | None = None
    condition: StockItemCondition | None = Field(
        default=None,
        description=(
            "Only the current condition may be resent (KAN-926): a different one is 422 "
            "`condition_change_needs_reason` — the condition changes through "
            "`POST …/condition` with a reason, along K-11's path."
        ),
    )
    location_id: uuid.UUID | None = None
    odometer_km: int | None = Field(default=None, ge=0)  # KAN-950: never negative
    exterior_colour: str | None = Field(
        default=None,
        description=(
            "On a car whose configuration names a colour, only that colour may be resent (KAN-1310): another one is "
            "422 `exterior_colour_follows_configuration` — change the configuration."
        ),
    )
    body_style: str | None = Field(
        default=None,
        description="As `exteriorColour`, for the configuration's body: 422 `body_style_follows_configuration`.",
    )
    list_price: DecimalStr | None = None
    effective_price: DecimalStr | None = None
    first_registration_date: dt.date | None = None
    last_mfk_date: dt.date | None = Field(default=None, description=_LAST_MFK_DATE)
    previous_owner_count: PreviousOwnerCount | None = Field(default=None, description=_PREVIOUS_OWNER_COUNT)
    service_book_complete: bool | None = Field(default=None, description=_SERVICE_BOOK_COMPLETE)
    internal_note: InternalNote = Field(default=None, description=_INTERNAL_NOTE)

    @field_validator("vehicle_label", "condition")
    @classmethod
    def _not_null_column_not_cleared(cls, value: Any, info: ValidationInfo) -> Any:
        # KAN-441 (KAN-394's pattern): both columns are NOT NULL on the
        # model. A field validator runs only for a key the body sends, so
        # `None` here is an explicit null — a malformed request (422 naming
        # the field), not a NotNullViolation at the flush (a 500). Leaving
        # the key out keeps the value.
        if value is None:
            raise ValueError(
                f"{to_camel(info.field_name or '')} cannot be cleared — send a value or leave the field out."
            )
        return value


class StockItemOrderUpdate(CamelModel):
    """KAN-1265 PR 9a «Bestellung erfassen» (Anto, 24.12.2026): the dealer's order of a car not yet
    bought. A field left out is kept; an explicit null clears it. No date is checked against another
    (Anto: no check)."""

    ordered_from_contact_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "«Bestellt bei»: a contact of the group, not merged (422 `supplier_contact_unknown`, "
            "`supplier_contact_merged`); no supplier role needed."
        ),
    )
    order_date: dt.date | None = Field(default=None, description="«Bestellt am».")
    expected_delivery: dt.date | None = Field(
        default=None, description="«Liefertermin»: a day; the screens show its calendar week."
    )


class StockItemTakeOverUpdate(CamelModel):
    """KAN-1265 PR 12 (Anto, 25.12.2026, ruling dd): the take-over facts of a bought car, changed in its
    «Einkauf» card — a key lost, the tyres swapped. A field left out is kept; `tyres` and
    `takeOverCondition` clear with an explicit null (a blank condition too), `keyCount` cannot."""

    key_count: int | None = Field(default=None, ge=0, le=20, description="«Anzahl Schlüssel» (0 to 20).")
    tyres: TakeOverTyres | None = Field(default=None, description="«Reifen dabei».")
    take_over_condition: str | None = Field(
        default=None, max_length=2000, description="«Zustand bei der Übernahme», free text, internal."
    )

    @field_validator("key_count")
    @classmethod
    def _key_count_not_cleared(cls, value: int | None) -> int | None:
        if value is None:
            raise ValueError("keyCount cannot be cleared — send a value or leave the field out.")
        return value


class EarlierOdometerRead(CamelModel):
    """KAN-1265 PR 12b (Anto, 25.12.2026, rulings ii, jj): the km known of the car before its booking, as the
    booking will compare it (`services/odometer_mark.py`) — the purchase's hint «Zuletzt erfasst: … km» and its
    amber line while a lower km is typed. Both null when none is known."""

    km: int | None = Field(description="The km known before: the trade-in's valuation's, else the one recorded.")
    source: EarlierOdometerSource | None = Field(description="Where it came from; null with no km.")


class OdometerBelowEarlierRead(CamelModel):
    """KAN-1265 PR 12 (ruling cc): the higher km the booking went below, while the car's km is below it."""

    earlier_km: int = Field(description="The km before: the valuation's, else the one recorded of the car.")
    source: EarlierOdometerSource


class PurchaseDraftSummaryRead(CamelModel):
    """KAN-1265 PR 13a (ruling rr): a car's purchase begun and left with «Später weitermachen» — who began it
    and when, for «Einkauf begonnen von {Name}, {Datum}.»; no figures (the draft itself is `…/purchase-draft`)."""

    version: int = Field(description="The draft's own version, the `If-Match` of its save and discard.")
    started_at: dt.datetime
    started_by: uuid.UUID | None
    started_by_label: str | None = Field(description="Who began it, the name as it stood then (never refreshed).")
    updated_at: dt.datetime


class BookedOnDeleteRead(CamelModel):
    """KAN-1727 (Anto, 27.12.2026): what is booked on a car never bought. «Löschen» names it first."""

    costs: Annotated[Decimal | None, STOCK_FIGURE] = Field(
        description="The Wagenbuch's cost lines, counter-entries netted out; null for a reader of Bestand without prices."
    )
    revenues: Annotated[Decimal | None, STOCK_FIGURE] = Field(description="Its revenue lines, likewise.")
    entry_count: int = Field(description="Every line, reversed ones and counter-entries included.")


class StockItemRead(CamelModel):
    id: uuid.UUID
    stock_number: str
    vehicle_id: uuid.UUID | None
    vin: str | None
    vehicle_label: str
    lifecycle_status: LifecycleStatus
    reservation_state: ReservationState
    reserved_by_contract_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "KAN-920: the Sales contract holding this car's reservation (Sales' id, rule 2). Null when the car is "
            "not reserved."
        ),
    )
    reserved_by_contract_number: str | None = Field(
        default=None,
        description=(
            "KAN-920: that contract's number, from Stock's own projection of Sales' contracts (ADR-145) — what the "
            "stock screen names when a price change is asked on a reserved car. Null when the car is not reserved, "
            "or while the projection has not learnt the number yet."
        ),
    )
    condition: StockItemCondition
    location_id: uuid.UUID | None
    # KAN-739: the location's name (rule 2's copy, platform's), «Standort».
    location_label: str | None
    plate: str | None = Field(
        default=None,
        description=(
            "KAN-1129 PR-4b (ADR-361): the car's Kontrollschild current on the Swiss day in the caller's group's "
            "register, read from Vehicle on every read and never stored here; null for a car without one or "
            "without a vehicle record (a pipeline car)."
        ),
    )
    odometer_km: int | None
    # KAN-1321 (Anto, 22.12.2026, KAN-1205): the car's facts the Stock list shows after «Kilometerstand».
    fuel_type: str | None = Field(
        default=None,
        description=(
            "KAN-1321: «Treibstoff», the canonical `fuel_type` reference code (ADR-044) of the car's configuration, "
            "else of its vehicle record's catalogue variant; read from Vehicle on every read, never stored here."
        ),
    )
    transmission: str | None = Field(
        default=None,
        description="KAN-1321: «Getriebe», the canonical `transmission` reference code, read as `fuelType` is.",
    )
    power_ps: int | None = Field(
        default=None,
        description=(
            "KAN-1321: «PS», the power of the whole car — the system power where the car has one, else the "
            "engine's (Anto, 24.12.2026) — read as `fuelType` is."
        ),
    )
    exterior_colour: str | None = Field(
        description=(
            "«Aussenfarbe» (KAN-1310): the configuration's own text on a configured car, which it follows; the stock "
            "item's own text on a car without a configuration, or while its configuration names none."
        ),
    )
    body_style: str | None = Field(
        description=(
            "«Karosserie» (KAN-1310): on a configured car the canonical `body_style` reference code (ADR-044) of its "
            "configuration, which it follows; else the stock item's own text."
        ),
    )
    list_price: Decimal | None
    effective_price: Decimal | None
    first_registration_date: dt.date | None
    # KAN-1263: the used car's facts, the Betrieb's own (not on the group read, ADR-055).
    last_mfk_date: dt.date | None = Field(default=None, description=_LAST_MFK_DATE)
    previous_owner_count: int | None = Field(default=None, description=_PREVIOUS_OWNER_COUNT)
    service_book_complete: bool | None = Field(default=None, description=_SERVICE_BOOK_COMPLETE)
    internal_note: str | None = Field(default=None, description=_INTERNAL_NOTE)
    pipeline_ref: str | None
    configuration_id: uuid.UUID | None = None
    configuration_label: str | None = None
    trade_in_vin: str | None = Field(
        default=None,
        description=(
            "KAN-536: the VIN the contract holds for a trade-in, kept on its pipeline item. «Einkauf buchen» "
            "prefills it, and the booking refuses another (422 `trade_in_vin_differs`) unless the item's "
            "configuration carries a VIN, which then decides (`configuration_vin_differs`). Null on every "
            "other item. It is not the item's `vin`, which stays empty until the purchase is booked."
        ),
    )
    trade_in_signed_at: dt.datetime | None = Field(
        default=None,
        description="KAN-461 (ADR-060): when the trade-in's contract was signed — a grid column. Null on every other item.",
    )
    trade_in_contact_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "KAN-465: the contact who traded the car in (KAN-632, from Sales' confirmation) — «Einkauf erfassen» "
            "opens with this contact preselected as the supplier, which the user can change (KAN-820). "
            "Null on every other item."
        ),
    )
    order_date: dt.date | None
    expected_delivery: dt.date | None
    ordered_from_contact_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "KAN-1265 PR 9a: the contact the dealer ordered the car from («Bestellt bei»), kept apart from the "
            "booking's `supplierContactId`: a storno leaves it. Null when no order names one."
        ),
    )
    ordered_from_label: str | None = Field(
        default=None, description="KAN-1265 PR 9a: that contact's name (rule 2's copy)."
    )
    in_stock_at: dt.datetime | None
    supplier_contact_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "KAN-465: the supplier contact the purchase booking named (contact context, a contact with the "
            "supplier role). Null before a booking and on one booked before KAN-465, which keeps only its label."
        ),
    )
    supplier_label: str | None = Field(
        default=None,
        description=(
            "KAN-465: the supplier's name beside `supplierContactId` (rule 2's copy, refreshed nightly); on a "
            "booking from before KAN-465, the name typed then."
        ),
    )
    supplier_is_vat_registered: bool | None
    purchase_date: dt.date | None
    purchase_price: Annotated[Decimal | None, STOCK_FIGURE]
    purchase_invoice_ref: str | None
    notional_input_tax_applicable: bool | None
    notional_input_tax_rate: Decimal | None
    notional_input_tax_amount: Annotated[Decimal | None, STOCK_FIGURE]
    notional_input_tax_overridden: bool
    is_invoiceable: bool
    left_stock_at: dt.datetime | None
    # KAN-1265 PR 6 (Anto, 22.12.2026): «Nicht inserieren» — one choice per car covering every
    # listing; publishing the car on any channel clears it. Who chose it: the id and the name as it
    # stood. All null while the car is not marked. Not on the group read (ADR-055: an enumerated
    # projection; nothing there needs it).
    not_for_listing_at: dt.datetime | None
    not_for_listing_by: uuid.UUID | None
    not_for_listing_by_label: str | None
    # KAN-1265 PR 12 (Anto, 25.12.2026, rulings cc, dd): the take-over facts the booking recorded,
    # internal (not on the group read); null before a booking and after its storno.
    key_count: int | None = None
    tyres: TakeOverTyres | None = None
    take_over_condition: str | None = None
    purchase_draft: PurchaseDraftSummaryRead | None = Field(
        default=None,
        description=(
            "KAN-1265 PR 13a (rulings oo, rr): the purchase begun on this car and left for later, while it is "
            "not booked; null when there is none. Not on the group read."
        ),
    )
    delete_blocked_by: list[DeleteBlocker] = Field(
        default_factory=list,
        description=(
            "KAN-926 (FR-I-04): why `DELETE …/stock-items/{id}` would refuse this car (409, the same codes, the "
            "first one as `details.reason`); empty for a car that can be deleted. Facts only, no figure. Computed "
            "on read from the rule the DELETE uses; not on the group read."
        ),
    )
    booked_on_delete: BookedOnDeleteRead | None = Field(
        default=None,
        description=(
            "KAN-1727: what the Wagenbuch holds of a car never bought, named before it is deleted; its "
            "`entryCount` goes with the DELETE as `bookedEntries`. Null with nothing booked, and for a car that "
            "was bought or left stock. Not on the group read."
        ),
    )
    odometer_below_earlier: OdometerBelowEarlierRead | None = Field(
        default=None,
        description=(
            "KAN-1265 PR 12 (rulings cc, gg, hh): the booking's km was below the one known before — a trade-in's "
            "valuation's, else the one recorded of the car (its intake's, a later edit's or an earlier booking's), "
            "on every car — shown while the car's `odometerKm` stays below it; null otherwise (computed on read)."
        ),
    )
    # WP-7 PR-9 (FR-I-22) — the base price a factory-option list adds to.
    base_price: Decimal | None
    # WP-7 PR-9 (ADR-066/ADR-048) — a denormalized pointer only; the
    # valuation module (WP-8) is the single writer of the real record.
    valuation_ref_id: uuid.UUID | None
    valuation_ref_amount: Annotated[Decimal | None, VALUATION_FIGURE]
    valuation_ref_valued_at: dt.datetime | None
    valuation_ref_source: str | None
    # Computed on read (PR-7), never stored — see
    # services/stock_item.py::compute_ageing_bucket. None until the model
    # is post-processed by the API layer; model_validate alone leaves it
    # at this default, same pattern as contact's own computed
    # projections (contact/api/contacts.py::_contact_read).
    ageing_bucket: AgeingBucket | None = None
    # KAN-926 (FR-I-14): whole days on the lot, to today or to the day the car
    # left stock; null for a pipeline car. Computed on read like `ageingBucket`
    # (services/stock_item.py::compute_days_in_stock).
    days_in_stock: int | None = None
    # KAN-1327 (ADR-291 (8); Anto, 24.12.2026): computed on read like `ageingBucket`
    # (services/margin.py, the one place), never stored; private figures, withheld from a reader of
    # Bestand or Verkauf «ohne Preise» (ADR-370). Not on the group read (ADR-029).
    cost_basis: Annotated[Decimal | None, MARGIN_FIGURE] = Field(
        default=None,
        description=(
            "The car's cost basis (KAN-1327): what was paid, VAT included — the purchase price, with its VAT at the "
            "Betrieb's rate where the supplier charges it, plus every Wagenbuch landed-cost line; the fiktiver "
            "Vorsteuerabzug does not lower it. Null for a car whose purchase is not booked, for a VAT-charging "
            "supplier's car while the Betrieb has no VAT rate, and for a reader without the figure."
        ),
    )
    margin: Annotated[Decimal | None, MARGIN_FIGURE] = Field(
        default=None,
        description=(
            "KAN-1327: the sale price (`effectivePrice`, incl. MWST) minus `costBasis`. Null without a cost basis or "
            "a sale price, and for a reader without the figure."
        ),
    )
    margin_percent: Annotated[Decimal | None, MARGIN_FIGURE] = Field(
        default=None,
        description="`margin` in percent of the sale price (incl. MWST), to one decimal; null with `margin`.",
    )
    # KAN-1265 PR 14b-1 (Anto, 27.12.2026, ruling yy): «Einkauf · intern»'s «Nebenkosten». Computed on read with the
    # cost basis (services/margin.py, one query), never stored (ADR-254: landed cost is Wagenbuch lines). A Bestand
    # figure, as the Wagenbuch's amounts and the purchase price. Not on the group read (ADR-029, ADR-055).
    landed_cost_total: Annotated[Decimal | None, STOCK_FIGURE] = Field(
        default=None,
        description=(
            "The sum of the car's Wagenbuch landed-cost lines as booked (the purchase's Nebenkosten and any booked by "
            "hand, counter-entries included): what `costBasis` adds to the purchase price. Null for a car whose "
            "purchase is not booked, and for a reader of Bestand without prices."
        ),
    )
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def condition_change_targets(self) -> list[StockItemCondition]:
        """KAN-926 (PRD-Stock K-11): the conditions «Zustand ändern» may set
        from the one the car has — the dialog offers only these."""

        return condition_change_targets(self.condition)


class StockItemMarginRead(CamelModel):
    """KAN-1265 PR 4: the price card's preview — the cost basis and the margin the car would make at
    a typed sale price (KAN-1327, computed where the stock read's is: `services/margin.py`). The same
    figures, withheld the same way, as on the stock read."""

    cost_basis: Annotated[Decimal | None, MARGIN_FIGURE] = Field(
        description="As `StockItemRead.costBasis`, null as there."
    )
    margin: Annotated[Decimal | None, MARGIN_FIGURE] = Field(
        description=(
            "The typed price (incl. MWST) minus `costBasis`; null without a cost basis, and for a reader without "
            "the figure."
        )
    )
    margin_percent: Annotated[Decimal | None, MARGIN_FIGURE] = Field(
        description="`margin` in percent of the typed price (incl. MWST), to one decimal; null with `margin`."
    )


class PurchaseStornoRead(StockItemRead):
    """What «Einkauf stornieren» answers: the car as every stock-item route
    returns it, plus the channels it stays listed on. KAN-1264 (Anto,
    2026-12-22, option 1; ADR-380 (6)): a car not bought may be listed, so the
    storno leaves every listing as it is (it replaces KAN-766's withdrawal and
    its `withdrawnFrom`/`stillShownOn`) and the screen says the car stays listed."""

    listed_on: list[str] = Field(
        description=(
            "The channels the car stays listed on after the storno, in this order: each marketplace it is "
            "published on (its channel code, e.g. `autoscout24`), then `website` when it is shown on the "
            "Betrieb's own website. Empty when it is listed nowhere."
        ),
    )


class StockItemConditionChange(CamelModel):
    """FR-I-21 «Zustand ändern» (KAN-926): the target condition — on K-11's
    path only (`models/stock_item.py::CONDITION_CHANGES`) — and the reason,
    required (FR-I-21 rule 1) and kept in the audit row. Before KAN-926 the
    request had no reason: a newly required field, the explicit contract
    change the ticket's exit criterion asks for."""

    condition: StockItemCondition
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("reason must not be blank")
        return stripped


class StockItemVinCorrectionRequest(CamelModel):
    """KAN-557 «VIN korrigieren» (ADR-116 (2)-(3)): the corrected VIN —
    normalised and validated as vehicle-mdm does (KAN-244, 422 otherwise) —
    and the reason, required, audited on every record the correction
    rewrites. KAN-535 (Anto, 2026-11-14, option B): on a pre-1981 car bought
    under its chassis number the corrected value may be a chassis number
    (1–17 letters and digits); whether a value fits the car is decided by
    the service, against its record (a VIN record keeps a VIN: 422
    `invalid_vin`)."""

    new_vin: NormalisedVinOrChassisNumber = Field(
        description=(
            "The car's corrected VIN — or, for a car first registered before 1981 bought under its chassis number, "
            "its corrected chassis number. It replaces the value on the stock item, on its vehicle-mdm record and "
            "on its configuration together (KAN-557, KAN-535)."
        )
    )
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("reason must not be blank")
        return stripped


class StockFiguresRead(CamelModel):
    """The key figures above the stock list (KAN-1205, UIR-02): over every car the list's search and
    filters hold, not a page. «Lagerwert» is withheld from a role reading Bestand «ohne Preise»."""

    vehicles: int
    stock_value: Annotated[Decimal | None, STOCK_FIGURE] = Field(description="Sum of purchase prices (CHF).")
    prices: Decimal = Field(description="Sum of sale prices, `effectivePrice` (CHF, incl. MWST).")
    average_days_in_stock: int | None = Field(description="Whole days on the lot, averaged; null when no car is.")
    over_red_days: int = Field(description="Cars on the lot from day 121 on (PRD-Stock's red bucket).")
    margin: Annotated[Decimal | None, MARGIN_FIGURE] = Field(
        description=(
            "KAN-1322: the sum of the cars' `margin` (each as the list shows it; a car without one counts nothing), "
            "CHF; null when no car has one, and for a role reading Bestand or Verkauf «ohne Preise»."
        ),
    )
    margin_percent: Annotated[Decimal | None, MARGIN_FIGURE] = Field(
        description="`margin` in percent of the same cars' sale prices (incl. MWST), to one decimal; null with `margin`.",
    )


class StockHoldingRead(CamelModel):
    """KAN-1263: a car the Betrieb already holds in stock, named so a screen
    can link to its page. No price, cost or purchase fact."""

    stock_item_id: uuid.UUID
    stock_number: str
    vehicle_label: str
    vin: str | None = Field(description="The VIN stored on the stock item; null while only its configuration holds it.")
    vehicle_id: uuid.UUID | None
    created_at: dt.datetime
    lifecycle_status: LifecycleStatus


class StockHoldingList(CamelModel):
    items: list[StockHoldingRead]


class StockItemPage(CamelModel):
    items: list[StockItemRead]
    next_cursor: str | None
    total: int
    total_is_estimate: bool
