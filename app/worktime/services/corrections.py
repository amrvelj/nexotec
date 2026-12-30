"""Times of a presence written by hand (FR-Z-05, FR-Z-06, Z-RULE-1; KAN-1876): a correction, a presence that was
never stamped, and the end of one whose «Gehen» is missing. Who may: `presence_rights.py`.

Every write leaves a `WorktimePresenceCorrection` with the times before and after, who and when, in the same
transaction; the nightly check reports times without one. A corrected stamp keeps where and when it was
tapped. Nothing is ever removed: a stamp made by mistake is set to the same start and end, and counts nothing.

What a new time must be: not ahead, on the presence's own day, less than 24 hours from start to end, and in
the way of no other presence of the person. An end that is there may move and never goes away. Only today's
presence is added without an end («Kommen» forgotten).

The person's row is locked first and the clock read after it, as for a stamp. The audit row holds the times,
never the reason. What somebody else writes is stated as `worktime.day.corrected`, so the person is told. The
caller has checked the Betrieb, the reader and the role, and commits.
"""

import datetime as dt
import uuid

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.concurrency import check_version
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableEntityError
from app.core.relative_dates import day_in_session_zone
from app.worktime.models.person import WorktimePerson
from app.worktime.models.presence import PresenceSource, WorktimePresence, WorktimePresenceCorrection
from app.worktime.services import clock
from app.worktime.services.absences import name_of
from app.worktime.services.day_facts import DayCorrection, publish_day_corrected
from app.worktime.services.day_math import is_end_missing
from app.worktime.services.intervals import Span, intersect
from app.worktime.services.locks import lock_person
from app.worktime.services.person_hours import person_hours
from app.worktime.services.presence_rights import rights_of
from app.worktime.services.viewers import Viewer

ENTITY_TYPE = "worktime_presence"
REASON_MIN_LENGTH = 5

_EARLIEST = dt.datetime(2000, 1, 1, tzinfo=dt.UTC)
_MINUTE, _DAY = dt.timedelta(minutes=1), dt.timedelta(days=1)


def person_of_presence(db: Session, *, dealership_id: uuid.UUID, presence_id: uuid.UUID) -> uuid.UUID | None:
    """Whose presence it is, by the user's id."""

    return db.scalar(
        select(WorktimePerson.user_id)
        .join(WorktimePresence, WorktimePresence.person_id == WorktimePerson.id)
        .where(WorktimePresence.id == presence_id, WorktimePresence.tenant_id == dealership_id)
    )


def _not_yours() -> ForbiddenError:
    return ForbiddenError(
        "An earlier day is corrected by the superior or a manager.",
        details={"reason": "worktime_correction_not_yours"},
    )


def _invalid(message: str, field: str) -> UnprocessableEntityError:
    return UnprocessableEntityError(message, details={"reason": "worktime_presence_period_invalid", "field": field})


def _checked_reason(reason: str | None, *, needed: bool) -> str | None:
    why = (reason or "").strip()
    if needed and len(why) < REASON_MIN_LENGTH:
        raise UnprocessableEntityError(
            f"A correction says why, in at least {REASON_MIN_LENGTH} characters.",
            details={"reason": "worktime_reason_too_short", "minLength": REASON_MIN_LENGTH},
        )
    return why or None


def _checked_minute(at: dt.datetime, field: str, *, now: dt.datetime) -> dt.datetime:
    if not _EARLIEST <= at <= now:
        raise _invalid("A time of a presence is not ahead.", field)
    return clock.to_the_minute(at)


def _checked_times(
    started_at: dt.datetime, ended_at: dt.datetime | None, *, now: dt.datetime
) -> tuple[dt.datetime, dt.datetime | None]:
    start = _checked_minute(started_at, "startedAt", now=now)
    end = _checked_minute(ended_at, "endedAt", now=now) if ended_at is not None else None
    if end is not None and not start <= end < start + _DAY:
        raise _invalid("A presence ends after it starts and lasts less than 24 hours.", "endedAt")
    return start, end


def _occupied(day: dt.date, start: dt.datetime, end: dt.datetime | None, *, now: dt.datetime) -> Span:
    """What nobody else may take: an open presence of today everything from its start; one whose end is missing
    its first minute, for nobody knows how long it lasted."""

    if end is None:
        end = start + _MINUTE if is_end_missing(day, end, today=day_in_session_zone(now)) else now + _DAY
    return start, end


def _refuse_overlap(
    db: Session,
    person: WorktimePerson,
    *,
    day: dt.date,
    start: dt.datetime,
    end: dt.datetime | None,
    now: dt.datetime,
    other_than: uuid.UUID | None = None,
) -> None:
    """Sought by the instants, never by the day: a presence that started the evening before the 23-hour day may
    end on the day after it."""

    mine = _occupied(day, start, end, now=now)
    others = db.scalars(
        select(WorktimePresence)
        .where(
            WorktimePresence.person_id == person.id,
            WorktimePresence.started_at < mine[1],
            or_(WorktimePresence.ended_at.is_(None), WorktimePresence.ended_at > mine[0]),
        )
        .order_by(WorktimePresence.started_at)
        .execution_options(populate_existing=True)
    ).all()
    for other in others:
        if other.id != other_than and intersect(
            [mine], [_occupied(other.day, other.started_at, other.ended_at, now=now)]
        ):
            raise ConflictError(
                "The person has another presence at this time.",
                details={
                    "reason": "worktime_presence_overlaps",
                    "startedAt": other.started_at.isoformat(),
                    "endedAt": other.ended_at.isoformat() if other.ended_at is not None else None,
                },
            )


def _times(start: dt.datetime, end: dt.datetime | None) -> dict[str, str | None]:
    return {"startedAt": start.isoformat(), "endedAt": end.isoformat() if end is not None else None}


def _keep(
    db: Session,
    presence: WorktimePresence,
    *,
    user_id: uuid.UUID,
    before: tuple[dt.datetime, dt.datetime | None] | None,
    reason: str | None,
    actor: Viewer,
    is_self: bool,
    now: dt.datetime,
) -> None:
    db.flush()
    actor_name = name_of(db, actor.user_id)
    db.add(
        WorktimePresenceCorrection(
            tenant_id=presence.tenant_id,
            presence_id=presence.id,
            old_started_at=before[0] if before is not None else None,
            old_ended_at=before[1] if before is not None else None,
            new_started_at=presence.started_at,
            new_ended_at=presence.ended_at,
            reason=reason,
            by_the_person=is_self,
            corrected_by=actor.user_id,
            corrected_by_name=actor_name,
            corrected_at=now,
        )
    )
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=presence.id,
        tenant_id=presence.tenant_id,
        action="create" if before is None else "correct",
        actor_id=actor.user_id,
        before=_times(*before) if before is not None else None,
        after=_times(presence.started_at, presence.ended_at),
    )
    if not is_self:
        publish_day_corrected(
            db,
            presence,
            DayCorrection.ADDED if before is None else DayCorrection.TIMES,
            user_id=user_id,
            corrected_by=actor.user_id,
            corrected_by_name=actor_name,
        )
    db.flush()


def correct(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    presence_id: uuid.UUID,
    expected_version: int,
    actor: Viewer,
    started_at: dt.datetime,
    ended_at: dt.datetime | None,
    reason: str | None,
) -> WorktimePresence:
    """`user_id`: whose presence it is (`person_of_presence`). Times that stand already write nothing."""

    person = lock_person(db, dealership_id=dealership_id, user_id=user_id)
    presence = db.scalar(
        select(WorktimePresence)
        .where(WorktimePresence.id == presence_id, WorktimePresence.tenant_id == dealership_id)
        .execution_options(populate_existing=True)
    )
    if person is None or presence is None or presence.person_id != person.id:
        raise NotFoundError("The presence was not found.")
    now = clock.now()
    today = day_in_session_zone(now)
    rights = rights_of(actor, user_id)

    completes = (
        is_end_missing(presence.day, presence.ended_at, today=today)
        and ended_at is not None
        and started_at == presence.started_at
    )
    if completes:
        allowed, needs_reason = rights.may_complete, rights.completion_needs_reason
    else:
        allowed = rights.may_change(presence.day, today=today)
        needs_reason = rights.change_needs_reason(presence.day, today=today)
    if not allowed:
        raise _not_yours()
    check_version(presence.version, expected_version, entity_name="Presence")

    start, end = _checked_times(started_at, ended_at, now=now)
    if day_in_session_zone(start) != presence.day:
        raise _invalid("A presence stays on its day.", "startedAt")
    if end is None and presence.ended_at is not None:
        raise _invalid("An end may move and does not go away.", "endedAt")
    before = (presence.started_at, presence.ended_at)
    if (start, end) == before:
        return presence
    why = _checked_reason(reason, needed=needs_reason)
    _refuse_overlap(db, person, day=presence.day, start=start, end=end, now=now, other_than=presence.id)

    presence.started_at, presence.ended_at = start, end
    if before[1] is None and end is not None:
        presence.end_source, presence.end_recorded_at = PresenceSource.ENTERED, now
    presence.version += 1
    presence.updated_by = actor.user_id
    _keep(db, presence, user_id=user_id, before=before, reason=why, actor=actor, is_self=rights.is_self, now=now)
    return presence


def add(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    actor: Viewer,
    started_at: dt.datetime,
    ended_at: dt.datetime | None,
    reason: str | None,
) -> WorktimePresence:
    """A presence nobody stamped. Only on a day whose pattern says that the person stamps: on any other the
    working time is the pattern's, and an entry would count nothing."""

    person = lock_person(db, dealership_id=dealership_id, user_id=user_id)
    now = clock.now()
    today = day_in_session_zone(now)
    start, end = _checked_times(started_at, ended_at, now=now)
    day = day_in_session_zone(start)
    rights = rights_of(actor, user_id)
    if not rights.may_change(day, today=today):
        raise _not_yours()
    if person is None or not person_hours(db, dealership_id=dealership_id, user_id=user_id).stamps_on(day):
        raise ConflictError(
            "This person does not stamp on this day.", details={"reason": "worktime_person_does_not_stamp"}
        )
    if end is None and day != today:
        raise _invalid("A presence of an earlier day needs its end.", "endedAt")
    why = _checked_reason(reason, needed=rights.change_needs_reason(day, today=today))
    _refuse_overlap(db, person, day=day, start=start, end=end, now=now)

    presence = WorktimePresence(
        tenant_id=dealership_id,
        person_id=person.id,
        day=day,
        started_at=start,
        ended_at=end,
        start_source=PresenceSource.ENTERED,
        end_source=PresenceSource.ENTERED if end is not None else None,
        start_recorded_at=now,
        end_recorded_at=now if end is not None else None,
        created_by=actor.user_id,
        updated_by=actor.user_id,
    )
    db.add(presence)
    _keep(db, presence, user_id=user_id, before=None, reason=why, actor=actor, is_self=rights.is_self, now=now)
    return presence
