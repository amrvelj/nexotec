"""The shapes a template and a person's pattern share (KAN-1872)."""

import datetime as dt
from typing import Annotated

from pydantic import AfterValidator, ConfigDict, Field

from app.core.schemas import CamelModel
from app.worktime.models.template import NAME_LENGTH
from app.worktime.services.weeks import DayHours


def _a_name(value: str) -> str:
    cleaned = " ".join(value.split())
    if not cleaned:
        raise ValueError("a name is not blank.")
    return cleaned


Name = Annotated[str, Field(min_length=1, max_length=NAME_LENGTH), AfterValidator(_a_name)]


class WorktimeDay(CamelModel):
    """One working weekday (ISO: 1 = Monday … 7 = Sunday) of week 1, or of week 2 of a two-week
    rhythm; local times to the minute. A weekday that is not listed is not worked."""

    model_config = ConfigDict(extra="forbid")

    week: int = 1
    weekday: int
    starts_at: dt.time
    ends_at: dt.time
    second_starts_at: dt.time | None = None
    second_ends_at: dt.time | None = None


# Two weeks of seven days.
Days = Annotated[list[WorktimeDay], Field(max_length=14)]


def hours_of(days: list[WorktimeDay]) -> list[DayHours]:
    return [DayHours(**day.model_dump()) for day in days]
