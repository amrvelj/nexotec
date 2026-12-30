"""The planner page's API (KAN-809; slice 1, section 3.8; PL1, PL2, PL4).

A booking as the page reads it, the day of one location, and the three writes
the page makes: change a booking (move), release it, block resources. Work and
the drop-off and pick-up slots are booked from the order (KAN-812; Anto,
2026-11-26), never here.
"""

import datetime as dt
import uuid

from pydantic import ConfigDict, Field

from app.core.schemas import CamelModel
from app.planning.models.booking import (
    NOTE_LENGTH,
    BlockReason,
    BookingChange,
    BookingKind,
    BookingStatus,
    OverruleBasis,
    ReplanCause,
    WarningCode,
)
from app.planning.models.person_absence import CopiedAbsenceState
from app.planning.models.resource import ResourceKind


class BookedResourceRead(CamelModel):
    resource_id: uuid.UUID
    kind: ResourceKind
    label: str


class ReferenceRead(CamelModel):
    # The owning context and entity, e.g. `aftersales.order`.
    type: str
    id: uuid.UUID
    label: str


class LabelledIdRead(CamelModel):
    id: uuid.UUID
    label: str


class BookedJobRead(LabelledIdRead):
    """The job of a work booking. `additionNumber`: n of an addition job «Ergänzung n»
    (ADR-332), else null; the planner composes «Ergänzung n: <label>» in the user's language
    (KAN-1104, ADR-345). Null too for a booking written before this change was deployed (no
    backfill; additions exist since 2026-12-09)."""

    addition_number: int | None


class ReplanMarkRead(CamelModel):
    """«Neu einplanen»: why, since when, and what caused it."""

    cause: ReplanCause
    since: dt.datetime
    caused_by_booking_id: uuid.UUID | None
    caused_by_resource_id: uuid.UUID | None


class OverruledWarningRead(CamelModel):
    """A warning booked against: kept with the name and the time (decision 22)."""

    code: WarningCode
    resource_id: uuid.UUID | None
    against_booking_id: uuid.UUID | None
    change: BookingChange
    booked_starts_at: dt.datetime
    booked_ends_at: dt.datetime
    overruled_by: uuid.UUID
    overruled_by_name: str
    overruled_at: dt.datetime
    # KAN-814 part 2b: confirmed by a person, or overruled by a technician's clock start.
    basis: OverruleBasis


class BookingRead(CamelModel):
    id: uuid.UUID
    kind: BookingKind
    status: BookingStatus
    starts_at: dt.datetime
    ends_at: dt.datetime
    resources: list[BookedResourceRead]
    reference: ReferenceRead | None
    job: BookedJobRead | None
    vehicle: LabelledIdRead | None
    note: str | None
    # A block's reason (ADR-518); null for every other kind.
    block_reason: BlockReason | None
    replan: ReplanMarkRead | None
    overruled_warnings: list[OverruledWarningRead]
    version: int


class BookingOutcomeRead(CamelModel):
    """A booking written, and the bookings the write marked «neu einplanen»."""

    booking: BookingRead
    marked_for_replanning: list[BookingRead]


class WorkIntervalRead(CamelModel):
    starts_at: dt.datetime
    ends_at: dt.datetime


class PlannerBreakRead(CamelModel):
    """A fixed break of the location on that weekday. One that does not count as working time is not plannable."""

    starts_at: dt.datetime
    ends_at: dt.datetime
    name: str
    counts_as_working_time: bool


class PlannerAbsenceLabelRead(CamelModel):
    """Why somebody is away. All null: not for this reader, who is shown «Abwesend»."""

    name: str | None
    name_translations: dict[str, str] | None
    colour: str | None


class PlannerAbsenceRead(CamelModel):
    """What an absence covers of the day. Only an approved one takes the time; a requested one is a hint, listed
    for who may write the planner."""

    starts_at: dt.datetime
    ends_at: dt.datetime
    state: CopiedAbsenceState
    label: PlannerAbsenceLabelRead


class PersonDayRead(CamelModel):
    """A person resource on the day shown: working hours, breaks and absences (worktime owns them).
    `hoursKnown` false: nothing is known for that date, so nothing is outside.
    True without an interval: the person does not work that day, and no break is listed.
    `plannableMinutes`: the hours less the unpaid breaks less the approved absences, null while the
    hours are unknown. Bookings, public holidays and closures are not taken off (KAN-1769)."""

    resource_id: uuid.UUID
    hours_known: bool
    intervals: list[WorkIntervalRead]
    breaks: list[PlannerBreakRead]
    absences: list[PlannerAbsenceRead]
    plannable_minutes: int | None


class PlannerDayRead(CamelModel):
    """One day of one location: its bookings in the Europe/Zurich day
    `[starts_at, ends_at)` — every booking not released that holds a resource
    of the location and overlaps the day —, its people on that date with
    their hours, breaks and absences, and the grid of setting O6 there (null while it is not set)."""

    date: dt.date
    location_id: uuid.UUID
    starts_at: dt.datetime
    ends_at: dt.datetime
    grid_minutes: int | None
    people: list[PersonDayRead]
    bookings: list[BookingRead]


class PlannerCandidateRead(CamelModel):
    """Somebody who can be booked at the time asked for. `requestedAbsence`: an absence not decided yet takes some
    of it; null for who may not write the planner. `plannableMinutes`: as in the planner's day, of the day
    the time starts on."""

    resource_id: uuid.UUID
    label: str
    requested_absence: bool | None
    plannable_minutes: int | None


class PlannerCandidatesRead(CamelModel):
    items: list[PlannerCandidateRead]


class ConfirmedWarningWrite(CamelModel):
    """A warning the page showed and the user books against, exactly as the
    422 `planning_warnings_unconfirmed` listed it."""

    model_config = ConfigDict(extra="forbid")

    code: WarningCode
    resource_id: uuid.UUID | None = None
    against_booking_id: uuid.UUID | None = None


class BookingMove(CamelModel):
    """Change a booking: its time, its resources, or both. Without `endsAt` a
    slot is O7 long and work or a block keeps its length; without
    `resourceIds` it keeps its resources."""

    model_config = ConfigDict(extra="forbid")

    starts_at: dt.datetime
    ends_at: dt.datetime | None = None
    resource_ids: list[uuid.UUID] | None = Field(default=None, min_length=1)
    confirmed_warnings: list[ConfirmedWarningWrite] = Field(default_factory=list)


class BlockCreate(CamelModel):
    """Block people and/or workplaces, for a reason of the fixed list (ADR-518)
    with an optional note (Anto, 2026-11-25). Without `blockReason` the reason
    is «Sonstiges»: the field is not required, so a caller written before it
    existed is not broken (a newly required field is a contract change)."""

    model_config = ConfigDict(extra="forbid")

    resource_ids: list[uuid.UUID] = Field(min_length=1)
    starts_at: dt.datetime
    ends_at: dt.datetime
    note: str | None = Field(default=None, max_length=NOTE_LENGTH)
    block_reason: BlockReason = BlockReason.OTHER
