"""The fixed breaks' API shapes (KAN-1872)."""

import datetime as dt
import uuid

from pydantic import ConfigDict, Field

from app.core.schemas import CamelModel
from app.worktime.schemas.weeks import Name


class WorktimeBreakWrite(CamelModel):
    """The whole break, on create and on change. Every field is required: one left out would be a silent change."""

    model_config = ConfigDict(extra="forbid")

    name: Name
    starts_at: dt.time
    ends_at: dt.time
    # ISO: 1 = Monday … 7 = Sunday.
    weekdays: list[int] = Field(max_length=7)
    # null: every location.
    location_id: uuid.UUID | None
    # False: the break is taken off the working time (the PRD's value as shipped).
    counts_as_working_time: bool


class WorktimeBreakRead(CamelModel):
    id: uuid.UUID
    name: str
    starts_at: dt.time
    ends_at: dt.time
    minutes: int
    weekdays: list[int]
    location_id: uuid.UUID | None
    location_label: str | None
    counts_as_working_time: bool
    version: int


class WorktimeBreakList(CamelModel):
    items: list[WorktimeBreakRead]
