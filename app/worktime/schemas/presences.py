"""The API shapes of stamping and of a person's days (KAN-1876)."""

import datetime as dt
import uuid
from enum import StrEnum

from pydantic import AwareDatetime, ConfigDict, Field

from app.core.person_day import DayPart
from app.core.schemas import CamelModel
from app.platform.public import NonWorkingKind
from app.worktime.models.presence import CORRECTION_REASON_LENGTH, PresenceSource
from app.worktime.schemas.absences import WorktimeAbsenceLabelRead
from app.worktime.services.stamps import Direction


class WorktimeStampDevice(StrEnum):
    """What a stamp may say of where it came from. It proves nothing and decides nothing."""

    DESKTOP = "desktop"
    PHONE = "phone"


class WorktimeStampWrite(CamelModel):
    """All there is to a stamp: its time is the server's, and no place of the phone is asked or taken."""

    model_config = ConfigDict(extra="forbid")

    direction: Direction
    source: WorktimeStampDevice
    # Which presence a «Gehen» ends, as the screen showed it.
    presence_id: uuid.UUID | None = None


class WorktimePresenceShort(CamelModel):
    id: uuid.UUID
    started_at: dt.datetime
    ended_at: dt.datetime | None


class WorktimeOpenPresence(CamelModel):
    id: uuid.UUID
    started_at: dt.datetime


class WorktimeMissingEnd(CamelModel):
    """«Gehen fehlt». `version`: the If-Match of its correction."""

    id: uuid.UUID
    day: dt.date
    started_at: dt.datetime
    version: int


class WorktimeHours(CamelModel):
    """Local times."""

    starts_at: dt.time
    ends_at: dt.time


class WorktimeStampState(CamelModel):
    # Whether «Kommen» is offered; an open presence is ended either way.
    stamps: bool
    open: WorktimeOpenPresence | None
    # The latest first.
    missing: list[WorktimeMissingEnd]
    # The notice on what a stamp records has not been closed yet.
    notice_due: bool
    # By the pattern; empty on a day off.
    hours_today: list[WorktimeHours]


class WorktimeStamped(CamelModel):
    # False: it stood already, and nothing was written.
    written: bool
    presence: WorktimePresenceShort
    state: WorktimeStampState


class WorktimePresenceWrite(CamelModel):
    """Both times, always; null: there is no end."""

    model_config = ConfigDict(extra="forbid")

    started_at: AwareDatetime
    ended_at: AwareDatetime | None
    reason: str | None = Field(default=None, max_length=CORRECTION_REASON_LENGTH)


class WorktimePresenceCorrectionRead(CamelModel):
    # Null: the presence was added by hand.
    old_started_at: dt.datetime | None
    old_ended_at: dt.datetime | None
    new_started_at: dt.datetime
    new_ended_at: dt.datetime | None
    reason: str | None
    by_name: str
    by_the_person: bool
    at: dt.datetime


class WorktimePresenceMay(CamelModel):
    """What the reader may do with it now, and whether they must say why."""

    correct: bool
    correct_needs_reason: bool
    # Give a missing «Gehen» its end, and change nothing else.
    complete: bool
    complete_needs_reason: bool


class WorktimePresenceRead(WorktimePresenceShort):
    start_source: PresenceSource
    end_source: PresenceSource | None
    # «Gehen fehlt»: it counts nothing until it has an end.
    end_missing: bool
    version: int
    corrections: list[WorktimePresenceCorrectionRead]
    may: WorktimePresenceMay


class WorktimeNonWorkingRead(CamelModel):
    """A public holiday, a free day or Betriebsferien."""

    kind: NonWorkingKind
    part: DayPart
    name: str
    # Of a public holiday, by language; empty for a day of the Betrieb's own.
    name_translations: dict[str, str]


class WorktimeDayAbsence(CamelModel):
    """An approved absence on the day."""

    label: WorktimeAbsenceLabelRead
    part: DayPart
    starts_at: dt.time | None
    ends_at: dt.time | None


class WorktimeBreakMarkWrite(CamelModel):
    """False: «Pause nicht gemacht»; true: it was taken after all."""

    model_config = ConfigDict(extra="forbid")

    taken: bool


class WorktimeBreakMarkRead(CamelModel):
    by_name: str
    at: dt.datetime


class WorktimeDayBreakMay(CamelModel):
    # Say that it was not taken, or take that back.
    mark: bool


class WorktimeDayBreak(CamelModel):
    """A fixed break of the day as it stood then, whether the person was present for it or not. Local times."""

    break_id: uuid.UUID
    name: str
    starts_at: dt.time
    ends_at: dt.time
    counts_as_working_time: bool
    # How much of it the person was present for; 0: it is still ahead, or they were not there.
    minutes: int
    taken: bool
    # The last word on it; null: nobody said anything, and it counts as taken.
    mark: WorktimeBreakMarkRead | None
    may: WorktimeDayBreakMay


class WorktimeShortBreak(CamelModel):
    """«Pause kürzer als gesetzlich vorgesehen» (ArG Art. 15): a hint, for which nothing is added or refused."""

    required_minutes: int
    rest_minutes: int


class WorktimeDayMay(CamelModel):
    add: bool
    add_needs_reason: bool


class WorktimeDayRead(CamelModel):
    day: dt.date
    # null: no pattern is in force.
    target_minutes: int | None
    # Today up to now; null on a day ahead.
    actual_minutes: int | None
    difference_minutes: int | None
    stamps: bool
    hours: list[WorktimeHours]
    non_working: list[WorktimeNonWorkingRead]
    absences: list[WorktimeDayAbsence]
    presences: list[WorktimePresenceRead]
    # In the order of the day.
    breaks: list[WorktimeDayBreak]
    # null: the day holds enough break, or somebody is still present.
    short_break: WorktimeShortBreak | None
    may: WorktimeDayMay


class WorktimeDaysTotal(CamelModel):
    """Of the days that are over and whose hours are known."""

    target_minutes: int
    actual_minutes: int
    difference_minutes: int
    # null: no day was counted.
    through_day: dt.date | None


class WorktimePersonDays(CamelModel):
    user_id: uuid.UUID
    user_label: str
    items: list[WorktimeDayRead]
    total: WorktimeDaysTotal
