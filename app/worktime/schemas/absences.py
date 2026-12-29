"""The absences' API shapes (KAN-1873).

`WorktimeAbsenceRead` is the whole absence, for the person, the superior and a manager. Everybody else is
told of it through `WorktimeAbsenceLabelRead`, which is empty when the category is not theirs to know
(Z-D-11). `tests/cross_context/test_kan1873_category_is_withheld.py` holds which route answers which.
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated

from pydantic import BeforeValidator, ConfigDict, Field

from app.core.person_day import DayPart
from app.core.schemas import CamelModel
from app.worktime.models.absence import (
    MAX_SPAN_DAYS,
    NOTE_LENGTH,
    REFUSAL_REASON_LENGTH,
    AbsenceOccasion,
    AbsenceState,
)
from app.worktime.models.category import AbsenceColour
from app.worktime.services.counting import CountHint, SkipReason


def _trimmed(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


class WorktimeAbsencePeriodWrite(CamelModel):
    """The whole period; every field is required, for one left out would be a silent change."""

    model_config = ConfigDict(extra="forbid")

    first_day: dt.date
    last_day: dt.date
    # ISO: 1 = Monday … 7 = Sunday, a series on these weekdays; null: every day.
    weekdays: list[int] | None = Field(max_length=7)
    # Days taken out of it.
    excluded_days: list[dt.date] = Field(max_length=MAX_SPAN_DAYS)
    part: DayPart
    # Local, to the minute; of `hours` both, else null.
    starts_at: dt.time | None
    ends_at: dt.time | None


class WorktimeAbsenceWrite(WorktimeAbsencePeriodWrite):
    """The whole absence, on create and on change."""

    category_id: uuid.UUID
    # Nothing about health belongs here; the screen says so.
    note: Annotated[str, BeforeValidator(_trimmed), Field(max_length=NOTE_LENGTH)] | None


class WorktimeAbsenceRefusal(CamelModel):
    model_config = ConfigDict(extra="forbid")

    reason: Annotated[str, BeforeValidator(_trimmed), Field(max_length=REFUSAL_REASON_LENGTH)]


class WorktimeAbsenceChangeRequest(CamelModel):
    """What the person asks to become of an approved absence. null: that it falls away."""

    model_config = ConfigDict(extra="forbid")

    period: WorktimeAbsencePeriodWrite | None


class WorktimeAbsencePeriodRead(CamelModel):
    first_day: dt.date
    last_day: dt.date
    weekdays: list[int] | None
    excluded_days: list[dt.date]
    part: DayPart
    starts_at: dt.time | None
    ends_at: dt.time | None


class WorktimeAbsenceKind(CamelModel):
    """The category of an absence, for who may open it."""

    id: uuid.UUID
    name: str
    name_translations: dict[str, str]
    colour: AbsenceColour
    is_active: bool


class WorktimeAbsenceOpenChange(CamelModel):
    # null: the absence is to fall away.
    period: WorktimeAbsencePeriodRead | None
    days: Decimal | None
    asked_by_name: str
    asked_at: dt.datetime


class WorktimeAbsenceAskedChange(CamelModel):
    state: AbsenceState
    cancels: bool
    period: WorktimeAbsencePeriodRead | None


class WorktimeAbsenceCategoryThen(CamelModel):
    """What the category was called when it happened: a later rename changes no history."""

    name: str
    name_translations: dict[str, str]


class WorktimeAbsenceHistoryDetails(CamelModel):
    """The absence as it stood after it."""

    category: WorktimeAbsenceCategoryThen
    # It was given another category.
    category_changed: bool = False
    state: AbsenceState
    period: WorktimeAbsencePeriodRead
    note_changed: bool = False
    # Of an entry about a change that was asked for.
    change: WorktimeAbsenceAskedChange | None = None
    refusal_reason: str | None = None


class WorktimeAbsenceHistoryRead(CamelModel):
    occasion: AbsenceOccasion
    happened_at: dt.datetime
    actor_name: str
    details: WorktimeAbsenceHistoryDetails


class WorktimeAbsenceMay(CamelModel):
    """What the reader may do with it now. The screen offers exactly these."""

    change: bool
    # Take a request back, or cancel an approved absence.
    withdraw: bool
    ask_change: bool
    ask_cancellation: bool
    withdraw_change: bool
    # Approve, or refuse with a reason.
    decide: bool
    decide_change: bool


class WorktimeAbsenceRead(WorktimeAbsencePeriodRead):
    id: uuid.UUID
    user_id: uuid.UUID
    user_label: str
    category: WorktimeAbsenceKind
    state: AbsenceState
    # null: not known, `hint` says why.
    days: Decimal | None
    hint: CountHint | None
    note: str | None
    entered_by_name: str
    entered_at: dt.datetime
    # All null while it waits, and where nobody had to decide.
    decided_by_name: str | None
    decided_at: dt.datetime | None
    refusal_reason: str | None
    open_change: WorktimeAbsenceOpenChange | None
    history: list[WorktimeAbsenceHistoryRead]
    may: WorktimeAbsenceMay
    version: int


class WorktimeAbsenceList(CamelModel):
    items: list[WorktimeAbsenceRead]


class WorktimeAbsenceChoice(CamelModel):
    """A category that is offered. It says nothing about a person."""

    id: uuid.UUID
    name: str
    name_translations: dict[str, str]
    colour: AbsenceColour
    needs_approval: bool
    takes_holiday_days: bool
    # The one «Krank melden» reports with; on none when the Betrieb no longer offers it.
    is_sickness: bool


class WorktimeAbsenceChoiceList(CamelModel):
    items: list[WorktimeAbsenceChoice]


class WorktimeLedPerson(CamelModel):
    user_id: uuid.UUID
    user_label: str


class WorktimeLedPeople(CamelModel):
    items: list[WorktimeLedPerson]
    # A manager's: everybody of the Betrieb but themselves.
    all: bool


class WorktimeAbsenceLabelRead(CamelModel):
    """What an absence is called to this reader. All null: they may know that the person is away, not why."""

    name: str | None
    name_translations: dict[str, str] | None
    colour: AbsenceColour | None


class WorktimeAwayColleague(CamelModel):
    user_label: str
    label: WorktimeAbsenceLabelRead


class WorktimeSkippedDay(CamelModel):
    """A day, or half of one, that does not count."""

    day: dt.date
    part: DayPart
    cause: SkipReason
    # Of a public holiday or a free day.
    name: str | None
    name_translations: dict[str, str]


class WorktimeAbsenceInTheWay(CamelModel):
    first_day: dt.date
    last_day: dt.date


class WorktimeAbsencePreview(CamelModel):
    days: Decimal | None
    hint: CountHint | None
    # Of the category asked about, also of one that is no longer offered: the days are days of holiday.
    takes_holiday_days: bool
    skipped: list[WorktimeSkippedDay]
    # The person's; null: nobody can be named in `away_colleagues`.
    department: str | None
    away_colleagues: list[WorktimeAwayColleague]
    resulting_state: AbsenceState
    # Who decides, by name; empty when nobody has to.
    goes_to: list[str]
    # The person's own absence that takes the same time: sending it would be refused.
    overlaps: WorktimeAbsenceInTheWay | None


class WorktimeAwayDay(CamelModel):
    day: dt.date
    part: DayPart
    starts_at: dt.time | None
    ends_at: dt.time | None
    # «Beantragt» is told to the person, the superior, a manager and who plans the person only.
    state: AbsenceState
    label: WorktimeAbsenceLabelRead


class WorktimeAwayPerson(CamelModel):
    user_id: uuid.UUID
    user_label: str
    department: str | None
    days: list[WorktimeAwayDay]


class WorktimeAwayList(CamelModel):
    items: list[WorktimeAwayPerson]
