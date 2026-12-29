"""A person's working patterns (FR-Z-12; KAN-1872).

A pattern holds from its first day until the next one starts. One that started before today is
never changed or removed: a different week is a new pattern from today or later. The very first
pattern may start on any day, because nothing was known before it.

Every write is made against the version of the person (`worktime_person`), under that row's lock,
audited, and stated as `worktime.pattern.changed` in the same transaction. The caller checks who
may read or write and commits.
"""

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.relative_dates import today_in_session_zone
from app.core.uuid7 import uuid7
from app.worktime.models.pattern import WorktimePattern, WorktimePatternDay
from app.worktime.models.person import WorktimePerson
from app.worktime.services.pattern_facts import publish_pattern_changed
from app.worktime.services.platform_refs import name_of_member, person_label_for
from app.worktime.services.rows import StoredPattern, audited_days, stored_patterns
from app.worktime.services.targets import Target, person_measure, target_of
from app.worktime.services.templates import template_or_422
from app.worktime.services.weeks import DayHours, check_days, shown_minutes

ENTITY_TYPE = "worktime_person"


@dataclass(frozen=True)
class PatternEntry:
    """What a manager enters. `template_id`: the template the days were filled from, if any."""

    valid_from: dt.date
    stamps: bool
    two_weeks: bool
    template_id: uuid.UUID | None
    days: Sequence[DayHours]


@dataclass(frozen=True)
class PatternView:
    row: WorktimePattern
    days: list[DayHours]
    # The day before the next pattern starts; None for the last.
    valid_to: dt.date | None
    target: Target
    may_change: bool


@dataclass(frozen=True)
class PersonPatterns:
    user_id: uuid.UUID
    user_label: str
    # 0 before the first write.
    version: int
    full_week_minutes: int | None
    current: PatternView | None
    # The next one first.
    upcoming: list[PatternView]
    # The latest first.
    earlier: list[PatternView]


def today() -> dt.date:
    return today_in_session_zone()[0]


# --- reading -------------------------------------------------------------------------------


def person_patterns(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> PersonPatterns:
    """404 for somebody who does not belong to the Betrieb and has no patterns in it."""

    person = db.scalar(
        select(WorktimePerson).where(WorktimePerson.tenant_id == dealership_id, WorktimePerson.user_id == user_id)
    )
    label = name_of_member(db, dealership_id=dealership_id, user_id=user_id)
    if label is None:
        if person is None:
            raise NotFoundError("The user was not found.")
        label = person.user_label

    now = today()
    measure = person_measure(db, dealership_id=dealership_id, user_id=user_id)
    stored = stored_patterns(db, [person.id])[person.id] if person is not None else []
    views = [
        PatternView(
            row=pattern.row,
            days=pattern.days,
            valid_to=following.row.valid_from - dt.timedelta(days=1) if following is not None else None,
            target=target_of(pattern.days, two_weeks=pattern.row.two_weeks, measure=measure),
            may_change=pattern.row.valid_from >= now,
        )
        for pattern, following in zip(stored, [*stored[1:], None], strict=False)
    ]
    started = [view for view in views if view.row.valid_from <= now]
    return PersonPatterns(
        user_id=user_id,
        user_label=label,
        version=person.version if person is not None else 0,
        full_week_minutes=shown_minutes(measure.full_week) if measure.full_week is not None else None,
        current=started[-1] if started else None,
        upcoming=views[len(started) :],
        earlier=started[-2::-1],
    )


# --- writing -------------------------------------------------------------------------------


def _lock_person(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> WorktimePerson | None:
    return db.scalar(
        select(WorktimePerson)
        .where(WorktimePerson.tenant_id == dealership_id, WorktimePerson.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _person_to_write(
    db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID, label: str, actor_id: uuid.UUID | None
) -> WorktimePerson:
    """The person's row, locked; made with version 0 when there is none. Two first writes at once
    wait on the unique key, and the later one then finds version 1 and is refused as stale."""

    insert = postgresql_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    now = utcnow()
    db.execute(
        insert(WorktimePerson)
        .values(
            id=uuid7(),
            tenant_id=dealership_id,
            user_id=user_id,
            user_label=label,
            user_label_refreshed_at=now,
            version=0,
            created_at=now,
            updated_at=now,
            created_by=actor_id,
            updated_by=actor_id,
        )
        .on_conflict_do_nothing(index_elements=["tenant_id", "user_id"])
    )
    person = _lock_person(db, dealership_id=dealership_id, user_id=user_id)
    if person is None:  # pragma: no cover - inserted or found above, and never deleted
        raise RuntimeError("The person's row is gone.")
    return person


def _pattern_or_404(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    pattern_id: uuid.UUID,
    expected_version: int,
) -> tuple[WorktimePerson, StoredPattern, list[StoredPattern]]:
    """The locked person at the version the caller saw, the pattern, still changeable, and the
    person's others."""

    person = _lock_person(db, dealership_id=dealership_id, user_id=user_id)
    stored = stored_patterns(db, [person.id])[person.id] if person is not None else []
    pattern = next((pattern for pattern in stored if pattern.row.id == pattern_id), None)
    if person is None or pattern is None:
        raise NotFoundError("The working pattern was not found.")
    check_version(person.version, expected_version, entity_name="Working patterns")
    if pattern.row.valid_from < today():
        raise ConflictError(
            "A working pattern that has started is not changed; add a new one from today or later.",
            details={"reason": "worktime_pattern_frozen", "validFrom": pattern.row.valid_from.isoformat()},
        )
    return person, pattern, [other for other in stored if other.row.id != pattern_id]


def _check_first_day(valid_from: dt.date, others: Sequence[StoredPattern]) -> None:
    if any(other.row.valid_from == valid_from for other in others):
        raise ConflictError(
            "Another working pattern starts on this day.",
            details={"reason": "worktime_pattern_date_taken", "validFrom": valid_from.isoformat()},
        )
    if others and valid_from < today():
        raise UnprocessableEntityError(
            "A further working pattern starts today or later.",
            details={"reason": "worktime_pattern_starts_before_today", "validFrom": valid_from.isoformat()},
        )


def _snapshot(person: WorktimePerson, row: WorktimePattern, days: Sequence[DayHours]) -> dict[str, Any]:
    return {
        "userId": str(person.user_id),
        "validFrom": row.valid_from.isoformat(),
        "stamps": row.stamps,
        "twoWeeks": row.two_weeks,
        "templateName": row.template_name,
        "templateAdapted": row.template_adapted,
        "days": audited_days(days),
    }


def _written(
    db: Session,
    person: WorktimePerson,
    action: str,
    actor_id: uuid.UUID | None,
    *,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    """What every write ends with: the person's new version, the audit row and the fact."""

    person.version += 1
    person.updated_by = actor_id
    db.flush()
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=person.id,
        tenant_id=person.tenant_id,
        action=action,
        actor_id=actor_id,
        before=before,
        after=after,
    )
    publish_pattern_changed(db, person)


def _set_template(
    db: Session, row: WorktimePattern, entry: PatternEntry, days: list[DayHours], *, stored: StoredPattern | None
) -> None:
    """The template's name is copied and whether the pattern differs from it. Without a template a
    changed pattern keeps the name it had, marked as adapted once its content differs."""

    content = (entry.stamps, entry.two_weeks, days)
    if entry.template_id is not None:
        template, template_days = template_or_422(db, dealership_id=row.tenant_id, template_id=entry.template_id)
        row.template_name = template.name
        row.template_adapted = content != (template.stamps, template.two_weeks, template_days)
    elif stored is not None and row.template_name is not None and content != (row.stamps, row.two_weeks, stored.days):
        row.template_adapted = True


def _write_days(db: Session, row: WorktimePattern, days: Sequence[DayHours]) -> None:
    db.execute(delete(WorktimePatternDay).where(WorktimePatternDay.pattern_id == row.id))
    db.add_all(
        WorktimePatternDay(
            tenant_id=row.tenant_id,
            pattern_id=row.id,
            week=day.week,
            weekday=day.weekday,
            starts_at=day.starts_at,
            ends_at=day.ends_at,
            second_starts_at=day.second_starts_at,
            second_ends_at=day.second_ends_at,
        )
        for day in days
    )
    db.flush()


def add_pattern(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
    entry: PatternEntry,
) -> None:
    days = check_days(entry.days, two_weeks=entry.two_weeks)
    label = person_label_for(db, dealership_id=dealership_id, user_id=user_id)
    person = _person_to_write(db, dealership_id=dealership_id, user_id=user_id, label=label, actor_id=actor_id)
    check_version(person.version, expected_version, entity_name="Working patterns")
    _check_first_day(entry.valid_from, stored_patterns(db, [person.id])[person.id])
    row = WorktimePattern(
        tenant_id=dealership_id,
        person_id=person.id,
        valid_from=entry.valid_from,
        stamps=entry.stamps,
        two_weeks=entry.two_weeks,
        template_adapted=False,
        created_by=actor_id,
        updated_by=actor_id,
    )
    _set_template(db, row, entry, days, stored=None)
    db.add(row)
    db.flush()
    _write_days(db, row, days)
    _written(db, person, "create", actor_id, after=_snapshot(person, row, days))


def change_pattern(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    pattern_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
    entry: PatternEntry,
) -> None:
    """Replaces the pattern as a whole; one that says what is stored writes nothing."""

    days = check_days(entry.days, two_weeks=entry.two_weeks)
    person, stored, others = _pattern_or_404(
        db, dealership_id=dealership_id, user_id=user_id, pattern_id=pattern_id, expected_version=expected_version
    )
    person_label_for(db, dealership_id=dealership_id, user_id=user_id)
    _check_first_day(entry.valid_from, others)
    row = stored.row
    before = _snapshot(person, row, stored.days)
    _set_template(db, row, entry, days, stored=stored)
    row.valid_from = entry.valid_from
    row.stamps = entry.stamps
    row.two_weeks = entry.two_weeks
    after = _snapshot(person, row, days)
    if after == before:
        return
    row.updated_by = actor_id
    db.flush()
    if days != stored.days:
        _write_days(db, row, days)
    _written(db, person, "update", actor_id, before=before, after=after)


def remove_pattern(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    pattern_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
) -> None:
    """The one before it, if any, then holds on. Allowed for somebody who has left, too."""

    person, stored, _ = _pattern_or_404(
        db, dealership_id=dealership_id, user_id=user_id, pattern_id=pattern_id, expected_version=expected_version
    )
    before = _snapshot(person, stored.row, stored.days)
    db.execute(delete(WorktimePatternDay).where(WorktimePatternDay.pattern_id == stored.row.id))
    db.delete(stored.row)
    db.flush()
    _written(db, person, "delete", actor_id, before=before)
