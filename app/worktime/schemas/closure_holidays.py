"""The holidays of a closure in the API (KAN-1882): a manager's list, never a colleague's."""

import datetime as dt
import uuid
from decimal import Decimal

from pydantic import ConfigDict, Field

from app.core.schemas import CamelModel
from app.worktime.schemas.absences import WorktimeAbsenceChoice
from app.worktime.services.closure_holidays import ClosureHolidayState


class WorktimeClosurePerson(CamelModel):
    user_id: uuid.UUID
    user_label: str
    # The holiday days the closure takes of them; null: their hours are unknown.
    days: Decimal | None
    state: ClosureHolidayState
    # What was entered from this closure.
    absence_id: uuid.UUID | None


class WorktimeClosureHolidays(CamelModel):
    closure_id: uuid.UUID
    name: str
    first_day: dt.date
    last_day: dt.date
    location_label: str
    # The one of `categories` to propose; null: the Betrieb has no active category that takes holiday days.
    category_id: uuid.UUID | None
    categories: list[WorktimeAbsenceChoice]
    people: list[WorktimeClosurePerson]


class WorktimeClosureHolidaysWrite(CamelModel):
    model_config = ConfigDict(extra="forbid")

    category_id: uuid.UUID
    user_ids: list[uuid.UUID] = Field(min_length=1, max_length=2000)


class WorktimeClosurePersonLeft(CamelModel):
    user_id: uuid.UUID
    user_label: str


class WorktimeClosureHolidaysWithdrawn(CamelModel):
    withdrawn: int
    # Whose holidays stay: a change of them waits for a decision.
    left: list[WorktimeClosurePersonLeft]
