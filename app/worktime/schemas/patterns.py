"""The API shapes of a person's working patterns (KAN-1872)."""

import datetime as dt
import uuid

from pydantic import ConfigDict

from app.core.schemas import CamelModel
from app.worktime.schemas.weeks import Days, WorktimeDay


class WorktimePatternWrite(CamelModel):
    """The whole pattern, on create and on change."""

    model_config = ConfigDict(extra="forbid")

    valid_from: dt.date
    # «Stempelt Kommen und Gehen».
    stamps: bool
    two_weeks: bool = False
    # The template the days were filled from: its name is kept with the pattern. null on a change
    # keeps the name the pattern has.
    template_id: uuid.UUID | None = None
    # None at all: the person does not work.
    days: Days


class WorktimePatternDayRead(WorktimeDay):
    # Less the unpaid breaks.
    target_minutes: int


class WorktimePatternRead(CamelModel):
    id: uuid.UUID
    valid_from: dt.date
    # The day before the next pattern starts; null for the last.
    valid_to: dt.date | None
    stamps: bool
    two_weeks: bool
    # The Monday week 1 starts on.
    week_one_starts_on: dt.date
    template_name: str | None
    template_adapted: bool
    days: list[WorktimePatternDayRead]
    # The average of a two-week rhythm.
    week_minutes: int
    # Of the Betrieb's full week, the template marked «Vollzeit»; null without one.
    percent: int | None
    # The unpaid breaks that take something off these days, by name.
    breaks_taken_off: list[str]
    # False once it started before today.
    may_change: bool


class WorktimePersonPatternsRead(CamelModel):
    user_id: uuid.UUID
    user_label: str
    # For If-Match, of every write of this person's patterns; 0 before the first.
    version: int
    full_week_minutes: int | None
    # null: no pattern has started, the hours are unknown.
    current: WorktimePatternRead | None
    upcoming: list[WorktimePatternRead]
    earlier: list[WorktimePatternRead]
