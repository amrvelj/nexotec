"""The pattern templates' API shapes (KAN-1872)."""

import uuid

from pydantic import ConfigDict

from app.core.schemas import CamelModel
from app.worktime.schemas.weeks import Days, Name, WorktimeDay


class WorktimeTemplateWrite(CamelModel):
    """The whole template, on create and on change. Every field is required: one left out would be a
    silent change."""

    model_config = ConfigDict(extra="forbid")

    name: Name
    # «Stempelt Kommen und Gehen».
    stamps: bool
    two_weeks: bool
    # The full week a percent is measured against. True takes it off the template that had it.
    is_full_time: bool
    days: Days


class WorktimeTemplateRead(CamelModel):
    id: uuid.UUID
    name: str
    stamps: bool
    two_weeks: bool
    is_full_time: bool
    days: list[WorktimeDay]
    # Less the unpaid breaks that hold at every location; the average of a two-week rhythm.
    week_minutes: int
    version: int


class WorktimeTemplateList(CamelModel):
    items: list[WorktimeTemplateRead]
