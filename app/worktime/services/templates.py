"""The Betrieb's pattern templates («Arbeitszeitmodelle», FR-Z-13; KAN-1872).

A template is copied into a person's pattern, so changing or deleting one never touches a person.
At most one carries «Vollzeit», the full week a percent is measured against: giving it to a
template takes it off the one that had it, whose version moves and whose change is audited too.

The caller checks the role and the Betrieb and commits. Every write is audited and takes the
Betrieb's settings lock first.
"""

import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.concurrency import check_version
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.text_collation import TextSortKey
from app.core.text_fold import fold_name
from app.worktime.models.template import WorktimeTemplate, WorktimeTemplateDay
from app.worktime.services.breaks import unpaid_breaks_at
from app.worktime.services.locks import lock_settings
from app.worktime.services.rows import audited_days, day_hours_of
from app.worktime.services.weeks import DayHours, check_days, shown_minutes, week_minutes

ENTITY_TYPE = "worktime_template"


@dataclass(frozen=True)
class TemplateEntry:
    name: str
    stamps: bool
    two_weeks: bool
    is_full_time: bool
    days: Sequence[DayHours]


@dataclass(frozen=True)
class TemplateView:
    """A template with its days and what its week comes to."""

    row: WorktimeTemplate
    days: list[DayHours]
    week_minutes: int


def _days_of(db: Session, template_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, list[DayHours]]:
    found: dict[uuid.UUID, list[DayHours]] = defaultdict(list)
    for day in db.scalars(
        select(WorktimeTemplateDay)
        .where(WorktimeTemplateDay.template_id.in_(template_ids))
        .order_by(WorktimeTemplateDay.week, WorktimeTemplateDay.weekday)
    ):
        found[day.template_id].append(day_hours_of(day))
    return found


def _views(db: Session, dealership_id: uuid.UUID, rows: Sequence[WorktimeTemplate]) -> list[TemplateView]:
    days = _days_of(db, [row.id for row in rows])
    breaks = unpaid_breaks_at(db, dealership_id=dealership_id, location_id=None)
    return [
        TemplateView(
            row, days[row.id], shown_minutes(week_minutes(days[row.id], two_weeks=row.two_weeks, breaks=breaks))
        )
        for row in rows
    ]


def list_templates(db: Session, *, dealership_id: uuid.UUID) -> list[TemplateView]:
    """The full week first, the others by name."""

    rows = db.scalars(
        select(WorktimeTemplate)
        .where(WorktimeTemplate.tenant_id == dealership_id)
        .order_by(WorktimeTemplate.is_full_time.desc(), TextSortKey(WorktimeTemplate.name), WorktimeTemplate.id)
    ).all()
    return _views(db, dealership_id, rows)


def template_view(db: Session, row: WorktimeTemplate) -> TemplateView:
    return _views(db, row.tenant_id, [row])[0]


def template_or_422(db: Session, *, dealership_id: uuid.UUID, template_id: uuid.UUID) -> tuple[WorktimeTemplate, list[DayHours]]:
    """The template a pattern is copied from; 422 `worktime_template_unknown` when it is gone or
    another Betrieb's."""

    row = db.scalar(
        select(WorktimeTemplate).where(WorktimeTemplate.id == template_id, WorktimeTemplate.tenant_id == dealership_id)
    )
    if row is None:
        raise UnprocessableEntityError(
            "The template is not one of this business's.", details={"reason": "worktime_template_unknown"}
        )
    return row, _days_of(db, [row.id])[row.id]


def full_week_template(db: Session, *, dealership_id: uuid.UUID) -> tuple[WorktimeTemplate, list[DayHours]] | None:
    """The template marked «Vollzeit», or None."""

    row = db.scalar(
        select(WorktimeTemplate).where(
            WorktimeTemplate.tenant_id == dealership_id, WorktimeTemplate.is_full_time.is_(True)
        )
    )
    return (row, _days_of(db, [row.id])[row.id]) if row is not None else None


def _locked_or_404(db: Session, *, dealership_id: uuid.UUID, template_id: uuid.UUID) -> WorktimeTemplate:
    row = db.scalar(
        select(WorktimeTemplate)
        .where(WorktimeTemplate.id == template_id, WorktimeTemplate.tenant_id == dealership_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise NotFoundError("The template was not found.")
    return row


def _snapshot(row: WorktimeTemplate, days: Sequence[DayHours]) -> dict[str, Any]:
    return {
        "name": row.name,
        "stamps": row.stamps,
        "twoWeeks": row.two_weeks,
        "isFullTime": row.is_full_time,
        "days": audited_days(days),
    }


def _audit(db: Session, row: WorktimeTemplate, action: str, actor_id: uuid.UUID | None, **values: Any) -> None:
    record_audit_event(
        db, entity_type=ENTITY_TYPE, entity_id=row.id, tenant_id=row.tenant_id, action=action, actor_id=actor_id, **values
    )


def _checked_days(entry: TemplateEntry) -> list[DayHours]:
    days = check_days(entry.days, two_weeks=entry.two_weeks)
    if entry.is_full_time and not days:
        raise UnprocessableEntityError(
            "The full week needs at least one working day.", details={"reason": "worktime_full_week_empty"}
        )
    return days


def _refuse_taken_name(
    db: Session, dealership_id: uuid.UUID, name: str, *, other_than: uuid.UUID | None = None
) -> None:
    stmt = select(WorktimeTemplate.id).where(
        WorktimeTemplate.tenant_id == dealership_id, WorktimeTemplate.name_key == fold_name(name)
    )
    if other_than is not None:
        stmt = stmt.where(WorktimeTemplate.id != other_than)
    if db.scalar(stmt) is not None:
        raise ConflictError("A template of this name exists already.", details={"reason": "worktime_name_taken"})


def _take_full_time_off_the_other(
    db: Session, dealership_id: uuid.UUID, actor_id: uuid.UUID | None, *, other_than: uuid.UUID | None = None
) -> None:
    """Flushed before the new holder is written: the partial unique index is judged row by row."""

    stmt = select(WorktimeTemplate).where(
        WorktimeTemplate.tenant_id == dealership_id, WorktimeTemplate.is_full_time.is_(True)
    )
    if other_than is not None:
        stmt = stmt.where(WorktimeTemplate.id != other_than)
    holder = db.scalar(stmt.with_for_update().execution_options(populate_existing=True))
    if holder is None:
        return
    days = _days_of(db, [holder.id])[holder.id]
    before = _snapshot(holder, days)
    holder.is_full_time = False
    holder.version += 1
    holder.updated_by = actor_id
    db.flush()
    _audit(db, holder, "update", actor_id, before=before, after=_snapshot(holder, days))


def _write_days(db: Session, row: WorktimeTemplate, days: Sequence[DayHours]) -> None:
    db.execute(delete(WorktimeTemplateDay).where(WorktimeTemplateDay.template_id == row.id))
    db.add_all(
        WorktimeTemplateDay(
            tenant_id=row.tenant_id,
            template_id=row.id,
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


def create_template(
    db: Session, *, dealership_id: uuid.UUID, actor_id: uuid.UUID | None, entry: TemplateEntry
) -> WorktimeTemplate:
    days = _checked_days(entry)
    lock_settings(db, dealership_id)
    _refuse_taken_name(db, dealership_id, entry.name)
    if entry.is_full_time:
        _take_full_time_off_the_other(db, dealership_id, actor_id)
    row = WorktimeTemplate(
        tenant_id=dealership_id,
        name=entry.name,
        stamps=entry.stamps,
        two_weeks=entry.two_weeks,
        is_full_time=entry.is_full_time,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(row)
    db.flush()
    _write_days(db, row, days)
    _audit(db, row, "create", actor_id, after=_snapshot(row, days))
    return row


def change_template(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    template_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
    entry: TemplateEntry,
) -> WorktimeTemplate:
    """Replaces the template as a whole; one that says what is stored writes nothing."""

    days = _checked_days(entry)
    lock_settings(db, dealership_id)
    row = _locked_or_404(db, dealership_id=dealership_id, template_id=template_id)
    check_version(row.version, expected_version, entity_name="Template")
    stored_days = _days_of(db, [row.id])[row.id]
    before = _snapshot(row, stored_days)
    _refuse_taken_name(db, dealership_id, entry.name, other_than=row.id)
    if entry.is_full_time and not row.is_full_time:
        _take_full_time_off_the_other(db, dealership_id, actor_id, other_than=row.id)
    row.name = entry.name
    row.stamps = entry.stamps
    row.two_weeks = entry.two_weeks
    row.is_full_time = entry.is_full_time
    after = _snapshot(row, days)
    if after == before:
        return row
    row.version += 1
    row.updated_by = actor_id
    db.flush()
    if days != stored_days:
        _write_days(db, row, days)
    _audit(db, row, "update", actor_id, before=before, after=after)
    return row


def delete_template(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    template_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
) -> None:
    """Never refused for being used: a person's pattern is a copy and keeps the name."""

    lock_settings(db, dealership_id)
    row = _locked_or_404(db, dealership_id=dealership_id, template_id=template_id)
    check_version(row.version, expected_version, entity_name="Template")
    _audit(db, row, "delete", actor_id, before=_snapshot(row, _days_of(db, [row.id])[row.id]))
    db.execute(delete(WorktimeTemplateDay).where(WorktimeTemplateDay.template_id == row.id))
    db.delete(row)
    db.flush()
