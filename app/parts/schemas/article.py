"""The API shapes of the article (KAN-963; slice 2, section 3.1; T2, T3, T4)."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated

from pydantic import ConfigDict, Field

from app.core.money import PriceEntry
from app.core.permissions import WORKSHOP_FIGURE
from app.core.schemas import CamelModel
from app.core.validators import DecimalStr
from app.parts.models.article import (
    ARTICLE_NAME_LENGTH,
    MANUFACTURER_LENGTH,
    NUMBER_LENGTH,
    ArticleKind,
)
from app.parts.models.article_location import STORAGE_PLACE_LENGTH, PriceKind
from app.parts.models.master_data import NAME_LENGTH
from app.parts.services.article_prices import PriceSource

Number = Annotated[str, Field(max_length=NUMBER_LENGTH)]
# A quantity in the stock unit: a decimal string, three decimals at most (ADR-261 (1)); the
# rule for every field (`field_rules.check_quantity`) says the rest, with a reason.
Content = Annotated[DecimalStr, Field(max_digits=12, decimal_places=3)]
# A price per stock unit: a decimal string, four decimals at most, as typed (ADR-261 (2)).
Amount = Annotated[DecimalStr, Field(max_digits=12, decimal_places=4)]


class PartsArticleSupplierNumber(CamelModel):
    """A supplier's number for the article. The supplier is named by his contact."""

    model_config = ConfigDict(extra="forbid")

    supplier_contact_id: uuid.UUID
    number: Number


class PartsArticleSupplierNumberRead(CamelModel):
    supplier_contact_id: uuid.UUID
    # The supplier's name as Parts last read it (the three-column pattern on `parts_supplier`).
    supplier_name: str
    number: str


class PartsArticlePricesWrite(CamelModel):
    """The prices a request sets at one location. A price named is set — typed again as it
    stands it changes nothing; null takes it away; one not named is left as it is."""

    model_config = ConfigDict(extra="forbid")

    location_id: uuid.UUID
    # The side the list price and the price by hand were typed on, net or with VAT (P7, ruling
    # 189). A price typed on the other side than P7 at the location is kept on P7's side, worked
    # out with the Betrieb's VAT rate and rounded once to the Rappen (KAN-1268) — never relabelled.
    entered: PriceEntry | None = None
    # KAN-1268: the side of one price alone, where it differs from the other's; else `entered`.
    list_price_entered: PriceEntry | None = None
    manual_price_entered: PriceEntry | None = None
    # Always net.
    purchase_price: Amount | None = None
    list_price: Amount | None = None
    manual_price: Amount | None = None


class PartsArticleShelfWrite(CamelModel):
    """Where a stock article is kept at one location. A location named for the first time
    needs `storagePlace`; a field not named is left as it is (check 197); null clears a
    minimum, a target or the preferred supplier."""

    model_config = ConfigDict(extra="forbid")

    location_id: uuid.UUID
    storage_place: Annotated[str, Field(max_length=STORAGE_PLACE_LENGTH)] | None = None
    minimum: Content | None = None
    target: Content | None = None
    preferred_supplier_contact_id: uuid.UUID | None = None


class PartsArticlePriceRead(CamelModel):
    amount: Decimal
    # How a list price or a price by hand was typed; null for a purchase price (always net).
    entered: PriceEntry | None
    since: dt.datetime
    by_name: str | None


class PartsArticlePurchaseRead(CamelModel):
    """What only «see purchase prices and cost» shows (section 3.19)."""

    price: PartsArticlePriceRead | None


class PartsArticleSalesPriceRead(CamelModel):
    """What a new line would propose (ruling 69): the price by hand, else the list price, else
    the purchase price with the group's markup, to the Rappen."""

    amount: Decimal
    source: PriceSource
    # Whether `amount` is net or with VAT.
    entered: PriceEntry
    since: dt.datetime


class PartsPriceEntryRead(CamelModel):
    """The side a list price and a price by hand are kept on at a location (P7), as the article
    dialog needs it (KAN-914): the one value, never the settings store's area."""

    entered: PriceEntry


class PartsArticleShelfRead(CamelModel):
    storage_place: str
    minimum: Decimal | None
    target: Decimal | None
    preferred_supplier_contact_id: uuid.UUID | None
    preferred_supplier_name: str | None


class PartsArticleLocationRead(CamelModel):
    location_id: uuid.UUID
    location_name: str
    # Null: not kept on the shelf here.
    shelf: PartsArticleShelfRead | None
    # Null for a reader without «see purchase prices and cost».
    purchase: Annotated[PartsArticlePurchaseRead | None, WORKSHOP_FIGURE]
    list_price: PartsArticlePriceRead | None
    manual_price: PartsArticlePriceRead | None
    # The mark «list price old» (decision 122) at this location.
    list_price_old: bool
    # The price a new line proposes; null where there is none, and for a reader without «see
    # purchase prices and cost» where it is worked out from the purchase price.
    sales_price: PartsArticleSalesPriceRead | None


class PartsArticleSummary(CamelModel):
    """A row of the articles list: the fields of the grid schema."""

    id: uuid.UUID
    number: str
    name: str
    article_group_name: str | None
    kind: ArticleKind
    unit_name: str | None
    manufacturer: str | None
    manufacturer_number: str | None
    is_active: bool
    # «New, not checked» (decision 122).
    is_unchecked: bool
    # «In the house, is not ordered» (ruling 192).
    in_house: bool
    purchase_unit_name: str | None
    purchase_unit_content: Decimal | None
    # «List price old» (decision 122) at one of the Betrieb's locations.
    is_list_price_old: bool
    # «Replaced by» (decision 121): the successor's number; the article's read names it whole.
    replaced_by_number: str | None
    created_at: dt.datetime
    updated_at: dt.datetime


class PartsArticlePage(CamelModel):
    items: list[PartsArticleSummary]
    next_cursor: str | None
    # Exact below the count threshold, «at least total» above it (U-07), as every list counts.
    total: int
    total_is_estimate: bool


class PartsArticleChipCount(CamelModel):
    """How many articles a chip of T2 holds — exact below the count threshold, «at least count»
    above it (U-07), as the list's own total."""

    count: int
    is_estimate: bool


class PartsArticleChipCounts(CamelModel):
    """KAN-1076: what each chip of T2 holds in the Betrieb («Alle» and the four marks), whatever
    the search and the filters — the counts say what waits under each chip, as the Sales list's
    «Alle» does. A merged article is in none."""

    all: PartsArticleChipCount
    without_stock: PartsArticleChipCount
    unchecked: PartsArticleChipCount
    inactive: PartsArticleChipCount
    list_price_old: PartsArticleChipCount


class PartsArticleRefRead(CamelModel):
    """Another article an article names."""

    article_id: uuid.UUID
    number: str
    name: str
    is_active: bool


class PartsArticleRead(PartsArticleSummary):
    article_group_id: uuid.UUID
    unit_id: uuid.UUID
    # Whether a quantity of this article may be a fraction (the unit's tick).
    unit_takes_decimals: bool
    supplier_numbers: list[PartsArticleSupplierNumberRead]
    # Every location the article has a price or a place on the shelf at.
    locations: list[PartsArticleLocationRead]
    # Decision 121: the article that replaces this one, and the articles that stand in for it
    # (read both ways). Offered in the search; neither changes a line by itself.
    replaced_by: PartsArticleRefRead | None
    alternatives: list[PartsArticleRefRead]
    # Ruling 205: the article this one was merged into; a merged article is changed no more.
    merged_into: PartsArticleRefRead | None
    version: int


class PartsArticleCreate(CamelModel):
    # An unknown field is a schema 422, never silently dropped.
    model_config = ConfigDict(extra="forbid")

    number: Number
    name: Annotated[str, Field(max_length=ARTICLE_NAME_LENGTH)]
    # Both are named by the request. The dialog proposes the Betrieb's default article group
    # (rulings 213, 219); the API fills in neither.
    article_group_id: uuid.UUID
    unit_id: uuid.UUID
    manufacturer: Annotated[str, Field(max_length=MANUFACTURER_LENGTH)] | None = None
    manufacturer_number: Number | None = None
    in_house: bool = False
    # The purchase unit (decisions 135, 210): a typed name and its content in stock units.
    purchase_unit_name: Annotated[str, Field(max_length=NAME_LENGTH)] | None = None
    purchase_unit_content: Content | None = None
    supplier_numbers: list[PartsArticleSupplierNumber] = Field(default_factory=list, max_length=50)
    prices: list[PartsArticlePricesWrite] = Field(default_factory=list, max_length=50)
    # The answer to 409 `parts_article_double` (decision 94): both articles may exist.
    confirm_double: bool = False


class PartsStockArticleCreate(PartsArticleCreate):
    """A new article kept on the shelf (module Parts): at one location at least, each with its
    storage place."""

    locations: list[PartsArticleShelfWrite] = Field(min_length=1, max_length=50)


class PartsArticleStockKeeping(CamelModel):
    """«Keep on the shelf»: the locations named are where the article is kept afterwards, in
    addition to those it is kept at already."""

    model_config = ConfigDict(extra="forbid")

    locations: list[PartsArticleShelfWrite] = Field(default_factory=list, max_length=50)


class PartsArticleUpdate(CamelModel):
    """The fields named are saved; null or blank clears an optional one. `supplierNumbers`,
    when named, is the article's whole list afterwards."""

    model_config = ConfigDict(extra="forbid")

    number: Number | None = None
    name: Annotated[str, Field(max_length=ARTICLE_NAME_LENGTH)] | None = None
    article_group_id: uuid.UUID | None = None
    unit_id: uuid.UUID | None = None
    manufacturer: Annotated[str, Field(max_length=MANUFACTURER_LENGTH)] | None = None
    manufacturer_number: Number | None = None
    in_house: bool | None = None
    is_active: bool | None = None
    purchase_unit_name: Annotated[str, Field(max_length=NAME_LENGTH)] | None = None
    purchase_unit_content: Content | None = None
    supplier_numbers: Annotated[list[PartsArticleSupplierNumber], Field(max_length=50)] | None = None
    # «Replaced by» (decision 121): another article of the Betrieb; null takes it away.
    replaced_by_article_id: uuid.UUID | None = None
    # The alternatives (decision 121): the pairs this save makes and takes away. Never a whole
    # list: a pair made from the other article does not move this one's version, so a list read
    # before it would take it away unseen.
    add_alternative_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    remove_alternative_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    prices: list[PartsArticlePricesWrite] = Field(default_factory=list, max_length=50)
    confirm_double: bool = False
    # Takes «new, not checked» away (decision 122). It is never set here.
    checked: bool = False


class PartsArticlePriceHistoryRow(CamelModel):
    """One price as it was entered, newest first. `amount` null: the price was taken away."""

    location_id: uuid.UUID
    location_name: str
    kind: PriceKind
    amount: Decimal | None
    entered: PriceEntry | None
    since: dt.datetime
    by_name: str | None
    # Ruling 205: a row of an article merged into this one names that article.
    from_article_id: uuid.UUID | None
    from_article_number: str | None


class PartsArticleMerge(CamelModel):
    """Ruling 205: the article merged into the one the path names (the one that stays), with the
    version of it the user saw."""

    model_config = ConfigDict(extra="forbid")

    article_id: uuid.UUID
    article_version: int = Field(ge=1)


class PartsArticleListPriceConfirmation(CamelModel):
    """«Listenpreis bestätigen» (ruling 220): the location whose list price is still right."""

    model_config = ConfigDict(extra="forbid")

    location_id: uuid.UUID
