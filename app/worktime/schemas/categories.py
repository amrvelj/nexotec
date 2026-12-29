"""The absence categories' API shapes (KAN-1873)."""

import uuid
from typing import Annotated

from pydantic import AfterValidator, BeforeValidator, ConfigDict, Field

from app.core.i18n import SwissLanguage
from app.core.schemas import CamelModel
from app.worktime.models.category import CATEGORY_NAME_LENGTH, AbsenceColour
from app.worktime.schemas.weeks import cleaned

CategoryName = Annotated[str, BeforeValidator(cleaned), Field(min_length=1, max_length=CATEGORY_NAME_LENGTH)]


def _translated_only(names: dict[SwissLanguage, str]) -> dict[SwissLanguage, str]:
    return {language: name for language, name in names.items() if name}


# Only the languages translated (ruling 176): an empty text drops the language.
CategoryNameTranslations = Annotated[
    dict[SwissLanguage, Annotated[str, BeforeValidator(cleaned), Field(max_length=CATEGORY_NAME_LENGTH)]],
    AfterValidator(_translated_only),
]


class WorktimeAbsenceCategoryWrite(CamelModel):
    """The whole category, on create and on change. Every field is required: one left out would be a
    silent change."""

    model_config = ConfigDict(extra="forbid")

    name: CategoryName
    name_translations: CategoryNameTranslations
    colour: AbsenceColour
    counts_as_working_time: bool
    takes_holiday_days: bool
    # False: an absence of this category is approved at once.
    needs_approval: bool
    # «Für alle sichtbar». False: colleagues read that the person is away, never why.
    visible_to_all: bool
    # False: offered for no new absence; those entered keep it.
    is_active: bool
    sort_order: int = Field(ge=0, le=9999)


class WorktimeAbsenceCategoryRead(CamelModel):
    id: uuid.UUID
    name: str
    name_translations: dict[str, str]
    colour: AbsenceColour
    counts_as_working_time: bool
    takes_holiday_days: bool
    needs_approval: bool
    visible_to_all: bool
    is_active: bool
    # From Nexotec's starting set, neither changed nor confirmed yet (ADR-222).
    is_sample: bool
    # An absence names it: it can be deactivated, not deleted.
    in_use: bool
    sort_order: int
    version: int


class WorktimeAbsenceCategoryList(CamelModel):
    items: list[WorktimeAbsenceCategoryRead]
