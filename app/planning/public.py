"""What other contexts and the composition roots may use of planning.

KAN-808 PR-1a: the exporter the composition root registers. PR-1b: the
nightly refreshes of a resource's user and location names, and their ages,
for the worker's daily jobs and heartbeat. PR-1c: the bookings — functions,
frozen dataclasses of plain values and enums only, never a mapped class
(ADR-162). Callers: the contexts above planning (ADR-131 as amended by
KAN-804); planning itself calls platform, and worktime only from its
consumer (the fact's name) and its reconciliation (one read), never in a request.

The writes — `book`, `move`, `release`, `block` — each commit their own
transaction (ADR-047 pattern B) and take an idempotency key: a key seen
before returns the booking as it now stands and writes nothing again. A
caller calls them outside its own transaction (rule 12) and compensates on
its side. Each takes the Betrieb's booking lock first and judges the
booking with the one rule service (ADR-221 (1), (2)):

- refused, 409 with `bookingIds`: `planning_car_at_another_workplace`,
  `planning_workplace_taken` (check 16), `planning_person_twice_on_job`
  (check 17);
- warned, 422 `planning_warnings_unconfirmed` listing each warning
  (`{code, resourceId, againstBookingId}`), until the caller re-sends with
  `confirmed_warnings` holding each of them as a `ConfirmedWarning` —
  confirmation is per warning, never per code, so a warning that appears
  between the two calls refuses again, whatever its code:
  `outside_working_hours` (check 18), `person_absent`, `before_drop_off`,
  `after_pick_up`, `resource_blocked`. A booking made against a warning keeps it, with the
  name and the time (`BookingRecord.overruled_warnings`) and an audit row.

Every change raises an outbox event: `planning.booking.booked`, `.moved`,
`.released`, `.marked_for_replanning`, one payload shape
(`services/booking_facts.py`). `bookings_of_reference` and `vehicle_ids_on_bookings` (KAN-1036) are reads.
`register_settings` declares O6 and O7 with platform's settings store; the
composition root `app/setting_registry.py` calls it.

KAN-812: the first caller of `book`, `move` and `release` from another
context is Aftersales (the order's slots and work, and its releases), each
on a session of its own; its nightly reconciliation checks the booking ids
it holds through `booking_reference_check` and `booking_starts_elsewhere`
(builders, ADR-221 T6). Each fact's `resources` carry their label.

KAN-814: `person_of_user`, a read — Aftersales' clock takes the counted-time
factor of the technician's type when a clock starts (ruling 46). Part 2b: the
two writes that never refuse, `follow_work_start` (decision 43) and
`end_work_of_job` (decision 85), `services/work_follow.py`.

KAN-1389 (AS6-01, ADR-517): the planner lists as Aftersales names them in what a job needs —
`list_entries_of` and `all_list_entries` (frozen `ListEntryRecord`s: list, name, rank), the
reconciliation predicate `list_entry_not_of_dealership`, and `grid_minutes_or_none` (O6 at a
location, for the hours to plan of a job with none, section 3.1).

KAN-1873: `planned_user_ids`, a read: worktime, which sits below planning, shows a planner the kind of
absence of the people he plans. The composition root `app/planned_people_registry.py` hands it over.

KAN-1336: `planner_resources_checklist_item`, planning's item on the setup
checklist, registered by the composition root `app/checklist_registry.py`.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Sequence

from sqlalchemy.orm import Session

from app.planning.models.booking import (
    BlockReason,
    BookingChange,
    BookingKind,
    BookingStatus,
    OverruleBasis,
    ReplanCause,
    WarningCode,
)
from app.planning.models.resource import ResourceKind
from app.planning.services import bookings as _bookings
from app.planning.services.booking_facts import (
    BOOKING_BOOKED_EVENT,
    BOOKING_MARKED_FOR_REPLANNING_EVENT,
    BOOKING_MOVED_EVENT,
    BOOKING_RELEASED_EVENT,
)
from app.planning.services.booking_records import (
    BookedResource,
    BookingOutcome,
    BookingRecord,
    ConfirmedWarning,
    LabelledId,
    LabelledJob,
    OverruledWarningRecord,
    Reference,
    ReplanMark,
)
from app.planning.services.data_export import PlanningExporter
from app.planning.services.labels import (
    oldest_location_label_age_seconds,
    oldest_person_label_age_seconds,
    refresh_location_labels,
    refresh_person_labels,
)
from app.planning.services.list_records import (
    ListEntryRecord,
    PlannerList,
    all_list_entries,
    list_entries_of,
    list_entry_not_of_dealership,
)
from app.planning.services.person_records import PersonRecord, planned_user_ids
from app.planning.services.person_records import person_of_user as _person_of_user
from app.planning.services.planner_settings import grid_minutes_or_none as _grid_minutes_or_none
from app.planning.services.planner_settings import register_settings as _register_settings
from app.planning.services.reconciliation_targets import booking_reference_check, booking_starts_elsewhere
from app.planning.services.setup_checklist import planner_resources_checklist_item
from app.planning.services.work_follow import (
    NotPlannedBecause,
    WorkEndOutcome,
    WorkStartOutcome,
    WorkStartResult,
)
from app.planning.services.work_follow import end_work_of_job as _end_work_of_job
from app.planning.services.work_follow import follow_work_start as _follow_work_start


def book(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID,
    kind: BookingKind,
    starts_at: dt.datetime,
    ends_at: dt.datetime | None,
    resource_ids: Sequence[uuid.UUID],
    reference: Reference,
    job: LabelledJob | LabelledId | None = None,
    vehicle: LabelledId | None = None,
    confirmed_warnings: Collection[ConfirmedWarning] = (),
    idempotency_key: str,
) -> BookingOutcome:
    """Books work (one workplace and any people, for `job` on `vehicle`; a `LabelledJob` also
    carries an addition job's number, KAN-1104) or a
    drop-off or pick-up slot (any one or more resources; `ends_at` None — it
    is O7 long) for `reference`. Commits."""

    return _bookings.book(
        db,
        dealership_id=dealership_id,
        actor_id=actor_id,
        kind=kind,
        starts_at=starts_at,
        ends_at=ends_at,
        resource_ids=resource_ids,
        reference=reference,
        job=job,
        vehicle=vehicle,
        confirmed_warnings=confirmed_warnings,
        idempotency_key=idempotency_key,
    )


def move(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID,
    booking_id: uuid.UUID,
    expected_version: int,
    starts_at: dt.datetime,
    ends_at: dt.datetime | None = None,
    resource_ids: Sequence[uuid.UUID] | None = None,
    confirmed_warnings: Collection[ConfirmedWarning] = (),
    idempotency_key: str,
) -> BookingOutcome:
    """Moves a booking in time and/or onto other resources (None: the same
    ones). Without `ends_at` a slot is O7 long, work and a block keep their
    length. Clears «neu einplanen». Commits."""

    return _bookings.move(
        db,
        dealership_id=dealership_id,
        actor_id=actor_id,
        booking_id=booking_id,
        expected_version=expected_version,
        starts_at=starts_at,
        ends_at=ends_at,
        resource_ids=resource_ids,
        confirmed_warnings=confirmed_warnings,
        idempotency_key=idempotency_key,
    )


def release(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    booking_id: uuid.UUID,
    expected_version: int,
    idempotency_key: str,
) -> BookingRecord:
    """Releases a booking (it holds nothing and is kept). Commits."""

    return _bookings.release(
        db,
        dealership_id=dealership_id,
        actor_id=actor_id,
        booking_id=booking_id,
        expected_version=expected_version,
        idempotency_key=idempotency_key,
    )


def block(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID,
    resource_ids: Sequence[uuid.UUID],
    starts_at: dt.datetime,
    ends_at: dt.datetime,
    note: str | None = None,
    reason: BlockReason = BlockReason.OTHER,
    idempotency_key: str,
) -> BookingOutcome:
    """Blocks one or more resources, on any minute, for a reason of the fixed
    list (ADR-518; «Sonstiges» when none is named) with an optional note (at
    most 200 characters). Always possible; the bookings it hits are marked
    «neu einplanen». Commits."""

    return _bookings.block(
        db,
        dealership_id=dealership_id,
        actor_id=actor_id,
        resource_ids=resource_ids,
        starts_at=starts_at,
        ends_at=ends_at,
        note=note,
        reason=reason,
        idempotency_key=idempotency_key,
    )


def bookings_of_reference(
    db: Session, *, dealership_id: uuid.UUID, reference_id: uuid.UUID, include_released: bool = False
) -> list[BookingRecord]:
    """Reference R's bookings in the Betrieb, by start. A read."""

    return _bookings.bookings_of_reference(
        db, dealership_id=dealership_id, reference_id=reference_id, include_released=include_released
    )


def person_of_user(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> PersonRecord | None:
    """KAN-814: the user's planner person in the Betrieb with its technician type's
    counted-time factor (ruling 46), or None. A read."""

    return _person_of_user(db, dealership_id=dealership_id, user_id=user_id)


def follow_work_start(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    reference: Reference,
    job: LabelledJob | LabelledId,
    vehicle: LabelledId,
    started_at: dt.datetime,
    offered_minutes_left: int,
    idempotency_key: str,
) -> WorkStartOutcome:
    """KAN-814 (decision 43): a technician started work on `job` at `started_at` — his booking of
    today moves to the real start, he is split out of a shared one, or he is put into the plan at
    the car's workplace for the offered time left; nothing when the car has no workplace that
    day. Never refuses: what would be refused is marked «neu einplanen», a warning is overruled by
    the clock start. Commits.

    The key and the body go together: a retry sends the same `started_at` and
    `offered_minutes_left` under the same key — the caller derives both from its own record of
    the start (the clock entry), never recomputes them — or the idempotency store refuses it."""

    return _follow_work_start(
        db, dealership_id=dealership_id, user_id=user_id, reference=reference, job=job, vehicle=vehicle,
        started_at=started_at, offered_minutes_left=offered_minutes_left, idempotency_key=idempotency_key,
    )


def end_work_of_job(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    reference_id: uuid.UUID,
    job_id: uuid.UUID,
    at: dt.datetime,
    idempotency_key: str,
) -> WorkEndOutcome:
    """KAN-814 (decision 85): the job's last labour position was done at `at` — its work running
    then ends, work not started is released. Never refuses. Commits."""

    return _end_work_of_job(
        db, dealership_id=dealership_id, actor_id=actor_id, reference_id=reference_id, job_id=job_id, at=at,
        idempotency_key=idempotency_key,
    )


def move_bookings_of_merged_vehicle(db: Session, *, from_vehicle_id: uuid.UUID, to_vehicle_id: uuid.UUID) -> int:
    """KAN-939: every booking carrying the merged record `from_vehicle_id` now carries
    `to_vehicle_id`, the record the car lives on (the caller resolves it). Flushes only: the
    consumer's harness commits. Returns the bookings moved."""

    return _bookings.move_bookings_of_merged_vehicle(db, from_vehicle_id=from_vehicle_id, to_vehicle_id=to_vehicle_id)


def vehicle_ids_on_bookings(db: Session) -> set[uuid.UUID]:
    """KAN-1036: every car id a booking carries, in every Betrieb. A read for the nightly repair
    of bookings left on a merged vehicle record (`app/planning_vehicle_merge.py`)."""

    return _bookings.vehicle_ids_on_bookings(db)


def grid_minutes_or_none(db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID) -> int | None:
    """O6 `planning.grid_minutes` at the location (its own value, else the Betrieb's); None while not set."""

    return _grid_minutes_or_none(db, dealership_id=dealership_id, location_id=location_id)


def register_settings() -> None:
    """Declares O6 `planning.grid_minutes` and O7 `planning.slot_minutes`."""

    _register_settings()


__all__ = [
    "BOOKING_BOOKED_EVENT",
    "BOOKING_MARKED_FOR_REPLANNING_EVENT",
    "BOOKING_MOVED_EVENT",
    "BOOKING_RELEASED_EVENT",
    "BlockReason",
    "BookedResource",
    "BookingChange",
    "BookingKind",
    "BookingOutcome",
    "BookingRecord",
    "BookingStatus",
    "ConfirmedWarning",
    "LabelledId",
    "LabelledJob",
    "ListEntryRecord",
    "NotPlannedBecause",
    "OverruleBasis",
    "OverruledWarningRecord",
    "PersonRecord",
    "PlannerList",
    "PlanningExporter",
    "Reference",
    "ReplanCause",
    "ReplanMark",
    "ResourceKind",
    "WarningCode",
    "WorkEndOutcome",
    "WorkStartOutcome",
    "WorkStartResult",
    "all_list_entries",
    "block",
    "book",
    "booking_reference_check",
    "booking_starts_elsewhere",
    "bookings_of_reference",
    "end_work_of_job",
    "follow_work_start",
    "grid_minutes_or_none",
    "list_entries_of",
    "list_entry_not_of_dealership",
    "move",
    "move_bookings_of_merged_vehicle",
    "oldest_location_label_age_seconds",
    "oldest_person_label_age_seconds",
    "person_of_user",
    "planned_user_ids",
    "planner_resources_checklist_item",
    "refresh_location_labels",
    "refresh_person_labels",
    "register_settings",
    "release",
    "vehicle_ids_on_bookings",
]
