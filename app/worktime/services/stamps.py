"""«Kommen» and «Gehen» (FR-Z-01 to FR-Z-07; KAN-1876).

| Tap | Result |
| --- | --- |
| Kommen, nobody present today | A presence from this minute |
| Kommen, present already | The presence there is; nothing is written. Two taps in a row, on one device or two, are one «Kommen» |
| Gehen | Ends the presence it names, or today's open one |
| Gehen again, naming the same one | Its first end stands; nothing is written |
| Gehen, nothing open today | 409 `worktime_not_present`. An open one of an earlier day is not ended by a tap: its end is asked for (`missing`) |

Who stamps: whoever has a pattern in force today that says so; anybody else is refused with 409
`worktime_person_does_not_stamp`. Whether the pattern has hours now does not matter: a day off, a holiday,
an absence or the middle of the night refuses nothing. An open presence can always be ended, whatever
the pattern says since.

Every stamp takes the lock of the person's row first and reads the clock after it, so of two at once the
later one sees what the earlier wrote. It moves no version of the person: an open pattern form does not
go stale. A stamp writes no audit row; the presence itself, which the database does not let anybody
remove, is the record of who came when. The caller says whose stamp it is, from the token, and commits.
"""

import datetime as dt
import uuid
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.core.person_day import Interval
from app.core.relative_dates import day_in_session_zone
from app.worktime.models.person import WorktimePerson
from app.worktime.models.presence import PresenceSource, WorktimePresence
from app.worktime.services import clock
from app.worktime.services.locks import lock_person
from app.worktime.services.person_hours import person_hours


class Direction(StrEnum):
    COME = "come"
    GO = "go"


@dataclass(frozen=True)
class Stamped:
    presence: WorktimePresence
    # False: it stood already, and nothing was written.
    written: bool


@dataclass(frozen=True)
class StampState:
    # Whether «Kommen» is offered; an open presence is ended either way.
    stamps: bool
    open: WorktimePresence | None
    # Those of an earlier day without an end, the latest first.
    missing: list[WorktimePresence]
    # The person stamps and has not closed the notice on what is recorded.
    notice_due: bool
    # Today's hours by the pattern; empty on a day off.
    hours_today: list[Interval]


def _not_present() -> ConflictError:
    return ConflictError("Nobody is stamped in who could stamp out.", details={"reason": "worktime_not_present"})


def _open_ones(db: Session, person: WorktimePerson) -> list[WorktimePresence]:
    """The latest first."""

    return list(
        db.scalars(
            select(WorktimePresence)
            .where(WorktimePresence.person_id == person.id, WorktimePresence.ended_at.is_(None))
            .order_by(WorktimePresence.day.desc())
            .execution_options(populate_existing=True)
        )
    )


def _open_on(db: Session, person: WorktimePerson, day: dt.date) -> WorktimePresence | None:
    return next((presence for presence in _open_ones(db, person) if presence.day == day), None)


def stamp(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    direction: Direction,
    source: PresenceSource,
    presence_id: uuid.UUID | None = None,
) -> Stamped:
    """`presence_id`: which one a «Gehen» ends, as the screen showed it."""

    if source is PresenceSource.ENTERED:
        raise ValueError("A time entered by hand is no stamp.")
    person = lock_person(db, dealership_id=dealership_id, user_id=user_id)
    if direction is Direction.COME:
        return _come(db, person, source)
    return _go(db, person, source, presence_id)


def _come(db: Session, person: WorktimePerson | None, source: PresenceSource) -> Stamped:
    now = clock.now()
    today = day_in_session_zone(now)
    if person is not None and (present := _open_on(db, person, today)) is not None:
        return Stamped(present, written=False)
    if person is None or not person_hours(db, dealership_id=person.tenant_id, user_id=person.user_id).stamps_on(today):
        raise ConflictError(
            "This person does not stamp.", details={"reason": "worktime_person_does_not_stamp"}
        )
    presence = WorktimePresence(
        tenant_id=person.tenant_id,
        person_id=person.id,
        day=today,
        started_at=clock.to_the_minute(now),
        start_source=source,
        start_recorded_at=now,
        created_by=person.user_id,
        updated_by=person.user_id,
    )
    db.add(presence)
    db.flush()
    return Stamped(presence, written=True)


def _go(
    db: Session, person: WorktimePerson | None, source: PresenceSource, presence_id: uuid.UUID | None
) -> Stamped:
    now = clock.now()
    today = day_in_session_zone(now)
    if presence_id is None:
        presence = _open_on(db, person, today) if person is not None else None
    else:
        presence = (
            db.scalar(
                select(WorktimePresence)
                .where(WorktimePresence.id == presence_id, WorktimePresence.person_id == person.id)
                .execution_options(populate_existing=True)
            )
            if person is not None
            else None
        )
        if presence is None:
            raise NotFoundError("The presence was not found.")
        if presence.ended_at is not None:
            return Stamped(presence, written=False)
    if person is None or presence is None or presence.day != today:
        raise _not_present()
    # Another server's clock may be a moment behind the one that wrote the start.
    recorded = max(now, presence.started_at)
    presence.ended_at = clock.to_the_minute(recorded)
    presence.end_source = source
    presence.end_recorded_at = recorded
    presence.version += 1
    presence.updated_by = person.user_id
    db.flush()
    return Stamped(presence, written=True)


def _person(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> WorktimePerson | None:
    return db.scalar(
        select(WorktimePerson).where(WorktimePerson.tenant_id == dealership_id, WorktimePerson.user_id == user_id)
    )


def state_of(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> StampState:
    """What the button shows. Somebody without a pattern does not stamp; that is no error."""

    person = _person(db, dealership_id=dealership_id, user_id=user_id)
    if person is None:
        return StampState(stamps=False, open=None, missing=[], notice_due=False, hours_today=[])
    today = clock.today()
    hours = person_hours(db, dealership_id=dealership_id, user_id=user_id)
    without_end = _open_ones(db, person)
    stamps = hours.stamps_on(today)
    return StampState(
        stamps=stamps,
        open=next((presence for presence in without_end if presence.day == today), None),
        missing=[presence for presence in without_end if presence.day < today],
        notice_due=stamps and person.stamp_notice_seen_at is None,
        hours_today=hours.intervals_on(today),
    )


def notice_seen(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """The person closed the notice; the first time is kept."""

    person = lock_person(db, dealership_id=dealership_id, user_id=user_id)
    if person is not None and person.stamp_notice_seen_at is None:
        person.stamp_notice_seen_at = clock.now()
        db.flush()
