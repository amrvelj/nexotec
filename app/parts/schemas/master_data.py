"""The API shapes of Parts' master data (KAN-963; slice 2, section 5)."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, ConfigDict, Field

from app.core.i18n import SwissLanguage
from app.core.schemas import CamelModel
from app.core.validators import DecimalStr
from app.parts.models.master_data import MARKUP_MAXIMUM, NAME_LENGTH, PartsReasonKind


def _a_name(value: str) -> str:
    cleaned = " ".join(value.split())
    if not cleaned:
        raise ValueError("a name is not blank.")
    return cleaned


Name = Annotated[str, Field(min_length=1, max_length=NAME_LENGTH), AfterValidator(_a_name)]
# Only the languages translated (ruling 176); an empty text drops the language.
NameTranslations = dict[SwissLanguage, Annotated[str, Field(max_length=NAME_LENGTH)]]
SortOrder = Annotated[int, Field(ge=0, le=9999)]
# A markup in percent on the purchase price: 0 to 9999.99, two decimals, a decimal string.
MarkupPercent = Annotated[DecimalStr, Field(ge=0, le=MARKUP_MAXIMUM, max_digits=6, decimal_places=2)]


class _EntryRead(CamelModel):
    id: uuid.UUID
    name: str
    name_translations: dict[str, str]
    sort_order: int
    version: int
    created_at: dt.datetime


class _EntryCreate(CamelModel):
    # An unknown field is a schema 422, never silently dropped.
    model_config = ConfigDict(extra="forbid")

    name: Name
    name_translations: NameTranslations | None = None
    sort_order: SortOrder = 0


class _EntryUpdate(CamelModel):
    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    # null clears every translation.
    name_translations: NameTranslations | None = None
    sort_order: SortOrder | None = None


# --- units ------------------------------------------------------------------------------------


class PartsUnitRead(_EntryRead):
    # Whether a quantity in this unit may be a fraction (decision 189).
    takes_decimals: bool
    # Set on a unit that came with Nexotec's starting set (ruling 196); nothing depends on it.
    seed_code: str | None
    # Nexotec's sample until the manager changes or confirms it (ruling 174).
    is_sample: bool


class PartsUnitList(CamelModel):
    items: list[PartsUnitRead]


class PartsUnitCreate(_EntryCreate):
    takes_decimals: bool = False


class PartsUnitUpdate(_EntryUpdate):
    takes_decimals: bool | None = None


# --- article groups ---------------------------------------------------------------------------


class PartsArticleGroupRead(_EntryRead):
    # In percent, on the purchase price. None: no markup — that source of a price is skipped.
    markup_percent: Decimal | None
    # Ruling 85: an article of this group may be added to accepted work without a new answer.
    may_add_without_asking: bool
    # Decision 215: fitted in pairs.
    pairwise: bool
    # The group a new article proposes (rulings 213, 219): one per Betrieb.
    is_default: bool
    # Set on a group that came with Nexotec's starting set (ruling 219); nothing depends on it.
    seed_code: str | None
    # Nexotec's sample until the manager changes or confirms it (ruling 174).
    is_sample: bool


class PartsArticleGroupList(CamelModel):
    items: list[PartsArticleGroupRead]


class PartsArticleGroupCreate(_EntryCreate):
    markup_percent: MarkupPercent | None = None
    may_add_without_asking: bool = False
    pairwise: bool = False


class PartsArticleGroupUpdate(_EntryUpdate):
    # null clears the markup.
    markup_percent: MarkupPercent | None = None
    may_add_without_asking: bool | None = None
    pairwise: bool | None = None


# --- reasons ----------------------------------------------------------------------------------


class PartsReasonRead(_EntryRead):
    kind: PartsReasonKind


class PartsReasonList(CamelModel):
    items: list[PartsReasonRead]


class PartsReasonCreate(_EntryCreate):
    kind: PartsReasonKind


class PartsReasonUpdate(_EntryUpdate):
    pass
