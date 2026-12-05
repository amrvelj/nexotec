"""The API shapes of the article (KAN-963; slice 2, section 3.1; T2, T3, T4)."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated

from pydantic import ConfigDict, Field

from app.core.schemas import CamelModel
from app.core.validators import DecimalStr
from app.parts.models.article import (
    ARTICLE_NAME_LENGTH,
    MANUFACTURER_LENGTH,
    NUMBER_LENGTH,
    ArticleKind,
)
from app.parts.models.master_data import NAME_LENGTH

Number = Annotated[str, Field(max_length=NUMBER_LENGTH)]
# A quantity in the stock unit: a decimal string, three decimals at most (ADR-261 (1)); the
# rule for every field (`field_rules.check_quantity`) says the rest, with a reason.
Content = Annotated[DecimalStr, Field(max_digits=12, decimal_places=3)]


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
    created_at: dt.datetime
    updated_at: dt.datetime


class PartsArticlePage(CamelModel):
    items: list[PartsArticleSummary]
    next_cursor: str | None
    # Exact below the count threshold, «at least total» above it (U-07), as every list counts.
    total: int
    total_is_estimate: bool


class PartsArticleRead(PartsArticleSummary):
    article_group_id: uuid.UUID
    unit_id: uuid.UUID
    # Whether a quantity of this article may be a fraction (the unit's tick).
    unit_takes_decimals: bool
    supplier_numbers: list[PartsArticleSupplierNumberRead]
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
    # The answer to 409 `parts_article_double` (decision 94): both articles may exist.
    confirm_double: bool = False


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
    confirm_double: bool = False
    # Takes «new, not checked» away (decision 122). It is never set here.
    checked: bool = False
