"""The Betrieb's fixed breaks (FR-Z-08; KAN-1872).

A break holds on some weekdays, at one location or at all of them. Two breaks may carry one name
(«Mittag» at two locations) and may overlap: what is taken off a person counts once.

The caller checks the role and the Betrieb and commits. Every write takes the Betrieb's settings lock
first, is audited, keeps how the break stands from today on (`services/break_calendar.py`) and states
`worktime.break.changed` (`services/break_facts.py`). Everything read here is the break as it stands now.
"""

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import NotFoundError, UnprocessableEntityError
from app.core.person_day import weekday_mask
from app.core.text_collation import TextSortKey
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.services.break_calendar import keep_state
from app.worktime.services.break_facts import publish_break_changed, weekdays_of
from app.worktime.services.locks import lock_settings
from app.worktime.services.platform_refs import location_label_for
from app.worktime.services.weeks import UnpaidBreak, minutes_of, on_the_minute

ENTITY_TYPE = "worktime_break"


@dataclass(frozen=True)
class BreakEntry:
    """What a manager enters. `location_id` None: every location."""

    name: str
    starts_at: dt.time
    ends_at: dt.time
    weekdays: Sequence[int]
    location_id: uuid.UUID | None
    counts_as_working_time: bool


def minutes_of_break(row: WorktimeBreak) -> int:
    return minutes_of(row.ends_at) - minutes_of(row.starts_at)


def _invalid(message: str) -> UnprocessableEntityError:
    return UnprocessableEntityError(message, details={"reason": "worktime_break_invalid"})


def _checked_weekdays(entry: BreakEntry) -> int:
    """The bit mask of the weekdays, or 422 `worktime_break_invalid`."""

    if not (on_the_minute(entry.starts_at) and on_the_minute(entry.ends_at)):
        raise _invalid("A break's times are local times to the minute.")
    if entry.starts_at >= entry.ends_at:
        raise _invalid("A break ends after it starts.")
    try:
        return weekday_mask(entry.weekdays)
    except ValueError:
        raise _invalid("A break holds on at least one weekday, 1 (Monday) to 7 (Sunday), each named once.") from None


def list_breaks(db: Session, *, dealership_id: uuid.UUID) -> list[WorktimeBreak]:
    """In the order of the day, without those removed."""

    return list(
        db.scalars(
            select(WorktimeBreak)
            .where(WorktimeBreak.tenant_id == dealership_id, WorktimeBreak.removed_at.is_(None))
            .order_by(WorktimeBreak.starts_at, WorktimeBreak.ends_at, TextSortKey(WorktimeBreak.name), WorktimeBreak.id)
        )
    )


def unpaid_breaks_at(db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID | None) -> list[UnpaidBreak]:
    """The breaks taken off somebody of `location_id`: those that hold everywhere and those of the
    location. None: only those that hold everywhere, as for a template."""

    return [
        UnpaidBreak(row.name, frozenset(weekdays_of(row.weekdays)), row.starts_at, row.ends_at)
        for row in list_breaks(db, dealership_id=dealership_id)
        if row.location_id in (None, location_id) and not row.counts_as_working_time
    ]


def _locked_or_404(db: Session, *, dealership_id: uuid.UUID, break_id: uuid.UUID) -> WorktimeBreak:
    row = db.scalar(
        select(WorktimeBreak)
        .where(
            WorktimeBreak.id == break_id,
            WorktimeBreak.tenant_id == dealership_id,
            WorktimeBreak.removed_at.is_(None),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise NotFoundError("The break was not found.")
    return row


def _snapshot(row: WorktimeBreak) -> dict[str, Any]:
    return {
        "name": row.name,
        "startsAt": row.starts_at.strftime("%H:%M"),
        "endsAt": row.ends_at.strftime("%H:%M"),
        "weekdays": weekdays_of(row.weekdays),
        "locationId": str(row.location_id) if row.location_id else None,
        "countsAsWorkingTime": row.counts_as_working_time,
    }


def _audit(db: Session, row: WorktimeBreak, action: str, actor_id: uuid.UUID | None, **values: Any) -> None:
    record_audit_event(
        db, entity_type=ENTITY_TYPE, entity_id=row.id, tenant_id=row.tenant_id, action=action, actor_id=actor_id, **values
    )


def _set_location(db: Session, row: WorktimeBreak, location_id: uuid.UUID | None) -> None:
    if location_id == row.location_id:
        return
    row.location_label = (
        location_label_for(db, dealership_id=row.tenant_id, location_id=location_id) if location_id else None
    )
    row.location_label_refreshed_at = utcnow() if location_id else None
    row.location_id = location_id


def _apply(db: Session, row: WorktimeBreak, entry: BreakEntry) -> None:
    row.weekdays = _checked_weekdays(entry)
    row.name = entry.name
    row.starts_at = entry.starts_at
    row.ends_at = entry.ends_at
    row.counts_as_working_time = entry.counts_as_working_time
    _set_location(db, row, entry.location_id)


def create_break(
    db: Session, *, dealership_id: uuid.UUID, actor_id: uuid.UUID | None, entry: BreakEntry
) -> WorktimeBreak:
    row = WorktimeBreak(tenant_id=dealership_id, created_by=actor_id, updated_by=actor_id)
    _apply(db, row, entry)
    lock_settings(db, dealership_id)
    db.add(row)
    db.flush()
    _audit(db, row, "create", actor_id, after=_snapshot(row))
    keep_state(db, row)
    publish_break_changed(db, row)
    return row


def change_break(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    break_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
    entry: BreakEntry,
) -> WorktimeBreak:
    """Replaces the break; one that says what is stored writes nothing."""

    lock_settings(db, dealership_id)
    row = _locked_or_404(db, dealership_id=dealership_id, break_id=break_id)
    check_version(row.version, expected_version, entity_name="Break")
    before = _snapshot(row)
    _apply(db, row, entry)
    after = _snapshot(row)
    if after == before:
        return row
    row.version += 1
    row.updated_by = actor_id
    db.flush()
    _audit(db, row, "update", actor_id, before=before, after=after)
    keep_state(db, row)
    publish_break_changed(db, row)
    return row


def delete_break(
    db: Session, *, dealership_id: uuid.UUID, break_id: uuid.UUID, expected_version: int, actor_id: uuid.UUID | None
) -> None:
    """It goes from every list and from today on from every day; its row stays for the days before."""

    lock_settings(db, dealership_id)
    row = _locked_or_404(db, dealership_id=dealership_id, break_id=break_id)
    check_version(row.version, expected_version, entity_name="Break")
    row.removed_at = utcnow()
    row.version += 1
    row.updated_by = actor_id
    db.flush()
    _audit(db, row, "delete", actor_id, before=_snapshot(row))
    keep_state(db, row)
    publish_break_changed(db, row)
