"""The car page's «Verlauf» (KAN-1265 PR 7): what happened to the car, oldest first, read from
Stock's own records (`services/stock_history.py`). The server sends what happened and its facts,
never a sentence: the SPA words each kind in the user's language. The audit row's raw before and
after never leave the server."""

import datetime as dt
import enum
import uuid
from decimal import Decimal
from typing import Annotated

from pydantic import Field

from app.core.permissions import MARGIN_FIGURE, STOCK_FIGURE
from app.core.schemas import CamelModel
from app.inventory.models.stock_item import DeleteBlocker, EarlierOdometerSource, StockItemCondition, TakeOverTyres


class StockItemHistoryKind(str, enum.Enum):
    """What an entry says happened. Closed: a new one is a contract change (the SPA words each)."""

    INTAKE = "intake"
    PURCHASE_BOOKED = "purchase_booked"
    PURCHASE_STORNO = "purchase_storno"
    CONDITION_CHANGED = "condition_changed"
    NOT_FOR_LISTING_MARKED = "not_for_listing_marked"
    NOT_FOR_LISTING_UNDONE = "not_for_listing_undone"
    NOT_FOR_LISTING_CLEARED = "not_for_listing_cleared"
    # PR 8a: the other changes Stock already audits (Anto, 23.12.2026, ruling (3)).
    VIN_CORRECTED = "vin_corrected"
    VIN_CORRECTED_AT_PURCHASE = "vin_corrected_at_purchase"
    CONFIGURATION_ATTACHED = "configuration_attached"
    SUPPLIER_VAT_STATUS_OVERRIDDEN = "supplier_vat_status_overridden"
    NOTIONAL_INPUT_TAX_OVERRIDE = "notional_input_tax_override"
    VEHICLE_MERGED = "vehicle_merged"
    # PR 8b: the writes Stock audits for the Verlauf.
    SALE_PRICE_CHANGED = "sale_price_changed"
    LISTING_PUBLISHED = "listing_published"
    LISTING_WITHDRAWN = "listing_withdrawn"
    WEBSITE_LISTED = "website_listed"
    WEBSITE_UNLISTED = "website_unlisted"
    PHOTOS_ADDED = "photos_added"
    PHOTOS_REMOVED = "photos_removed"
    PHOTOS_REORDERED = "photos_reordered"
    # PR 9a: «Bestellung erfassen» (Anto, 24.12.2026).
    ORDER_RECORDED = "order_recorded"
    ORDER_SUPPLIER_CHANGED = "order_supplier_changed"
    ORDER_DATE_CHANGED = "order_date_changed"
    ORDER_DELIVERY_CHANGED = "order_delivery_changed"
    # PR 12: «Technische Angaben» (Anto, 25.12.2026, rulings cc, dd).
    ODOMETER_BELOW_AT_PURCHASE = "odometer_below_at_purchase"
    KEY_COUNT_CHANGED = "key_count_changed"
    TYRES_CHANGED = "tyres_changed"
    TAKE_OVER_CONDITION_CHANGED = "take_over_condition_changed"
    # KAN-1265 PR 13a (Anto, 26.12.2026, ruling qq): «Entwurf verwerfen» — the one trace a purchase draft
    # leaves (a save is not audited; `services/purchase_draft.py`).
    PURCHASE_DRAFT_DISCARDED = "purchase_draft_discarded"
    # KAN-1694 (FR-I-02b): the contract a trade-in's car came from was cancelled and the car stays.
    ORIGIN_CONTRACT_CANCELLED = "origin_contract_cancelled"


class StockItemIntakeKind(str, enum.Enum):
    """How the car came onto Stock's books, as its `pipeline_ref` says: taken in at the Stock list
    (`manual`: through the configurator, the hand-typed form before KAN-463, or with a configuration
    attached later — the car's row does not tell them apart), a trade-in a contract's confirmation
    took in, or the car a contract's confirmation ordered."""

    MANUAL = "manual"
    TRADE_IN = "trade_in"
    CONTRACT = "contract"


class StockItemHistoryParams(CamelModel):
    """The facts of an entry, each null where its kind has none."""

    intake_kind: StockItemIntakeKind | None = Field(default=None, description="`intake`: how the car came in.")
    purchase_date: dt.date | None = Field(default=None, description="`purchase_booked`: the booked purchase date.")
    supplier_label: str | None = Field(
        default=None,
        description=(
            "`purchase_booked`: the supplier contact the booking named, as Contact names it now (never the copy made "
            "at the booking) — a stornoed booking's too; `order_recorded`, `order_supplier_changed`: the contact the "
            "order names after it, the same way. Null without one, or for a contact Contact no longer has."
        ),
    )
    from_supplier_label: str | None = Field(
        default=None,
        description="`order_supplier_changed`: the contact the order named before, as `supplierLabel` names it.",
    )
    supplier_removed: bool | None = Field(
        default=None,
        description=(
            "`order_supplier_changed`: true when the order names no contact after it (cleared) — never read from a "
            "missing `supplierLabel`, which is also null for a contact Contact no longer has."
        ),
    )
    order_date: dt.date | None = Field(
        default=None, description="`order_recorded`, `order_date_changed`: «Bestellt am» after it (null: none)."
    )
    from_order_date: dt.date | None = Field(default=None, description="`order_date_changed`: before (null: none).")
    expected_delivery: dt.date | None = Field(
        default=None, description="`order_recorded`, `order_delivery_changed`: «Liefertermin» after it (null: none)."
    )
    from_expected_delivery: dt.date | None = Field(
        default=None, description="`order_delivery_changed`: before (null: none)."
    )
    odometer_km: int | None = Field(
        default=None, description="`odometer_below_at_purchase`: the km the booking took the car over at."
    )
    earlier_odometer_km: int | None = Field(
        default=None, description="`odometer_below_at_purchase`: the higher km known before."
    )
    earlier_odometer_source: EarlierOdometerSource | None = Field(
        default=None,
        description="`odometer_below_at_purchase`: where that km came from (the valuation, else recorded before).",
    )
    key_count: int | None = Field(default=None, description="`key_count_changed`: «Anzahl Schlüssel» after it.")
    from_key_count: int | None = Field(default=None, description="`key_count_changed`: before (null: none).")
    tyres: TakeOverTyres | None = Field(default=None, description="`tyres_changed`: «Reifen dabei» after it (null: none).")
    from_tyres: TakeOverTyres | None = Field(default=None, description="`tyres_changed`: before (null: none).")
    cost_basis: Annotated[Decimal | None, MARGIN_FIGURE] = Field(
        default=None,
        description=(
            "`purchase_booked`: the booking's cost basis (KAN-1327: the purchase price, with its VAT from a "
            "supplier who charges it, + Nebenkosten, as booked); null while not known (as `StockItemRead.costBasis`) "
            "and for a reader without the figure."
        ),
    )
    reason: str | None = Field(
        default=None,
        description=(
            "`purchase_storno`, `condition_changed`, `notional_input_tax_override`, `vin_corrected`: the reason given."
        ),
    )
    from_condition: StockItemCondition | None = Field(default=None, description="`condition_changed`: before.")
    to_condition: StockItemCondition | None = Field(default=None, description="`condition_changed`: after.")
    channel: str | None = Field(
        default=None,
        description=(
            "`not_for_listing_cleared`: the channel the publish was on (`autoscout24`, `website`); "
            "`listing_published`, `listing_withdrawn`: the marketplace."
        ),
    )
    from_vin: str | None = Field(
        default=None, description="`vin_corrected`, `vin_corrected_at_purchase`, `vehicle_merged`: the VIN before."
    )
    to_vin: str | None = Field(
        default=None, description="`vin_corrected`, `vin_corrected_at_purchase`, `vehicle_merged`: the VIN after."
    )
    configuration_label: str | None = Field(
        default=None, description="`configuration_attached`: the configuration's name as it was attached."
    )
    supplier_is_vat_registered: bool | None = Field(
        default=None,
        description="`supplier_vat_status_overridden`: the seller's VAT status the booking recorded, against the contact's.",
    )
    from_price: Decimal | None = Field(
        default=None, description="`sale_price_changed`: the sale price before (null: none was set). Never withheld."
    )
    to_price: Decimal | None = Field(default=None, description="`sale_price_changed`: the sale price after.")
    published_on: list[str] | None = Field(
        default=None,
        description="`sale_price_changed`: the marketplaces the car was published on then (its listing took the price).",
    )
    photo_count: int | None = Field(
        default=None,
        description=(
            "`photos_added`, `photos_removed`, `photos_reordered`: how many such writes of one user on one day "
            "(Swiss time) the entry folds."
        ),
    )
    notional_input_tax_applicable: bool | None = Field(
        default=None,
        description=(
            "`notional_input_tax_override`: whether the car has a fiktiver Vorsteuerabzug after it (false: switched "
            "off). A fact, not a figure: sent to every reader."
        ),
    )
    notional_input_tax_amount: Annotated[Decimal | None, STOCK_FIGURE] = Field(
        default=None,
        description=(
            "`notional_input_tax_override`: the fiktiver Vorsteuerabzug the override set; null when it set none, "
            "or for a reader without the figure."
        ),
    )
    contract_number: str | None = Field(
        default=None, description="`origin_contract_cancelled`: the contract the trade-in came with, now cancelled."
    )
    kept_because: list[DeleteBlocker] | None = Field(
        default=None,
        description=(
            "`origin_contract_cancelled`: what kept the car in stock then — «Löschen»'s own reasons, at least one."
        ),
    )


class StockItemHistoryEntryRead(CamelModel):
    id: uuid.UUID = Field(description="The audit row's id; the intake's is the car's own.")
    occurred_at: dt.datetime
    kind: StockItemHistoryKind
    actor_id: uuid.UUID | None = Field(description="Null for a write no user made (the SPA says «System»).")
    actor_label: str | None = Field(
        description="The user's name, resolved on read; null without a user or for one not named here."
    )
    params: StockItemHistoryParams


class StockItemHistoryRead(CamelModel):
    items: list[StockItemHistoryEntryRead] = Field(description="Every entry, oldest first; never paged.")
