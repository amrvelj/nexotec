"""The nightly refresh of worktime's copies of platform's names (rule 2's three-column pattern):
the user's name on a person and on an absence (`worktime.person_labels`) and a break's location name
(`worktime.break_locations`), read through `app.platform.public` and committed per batch.

The shared rules of the label refreshes (`.claude/rules/events-worker.md`): no `version` bump (no
client writes the label, and an open form must not go stale); a current label is only restamped,
`updated_at` held; a deactivated user keeps the name they had; an id naming nothing, or another
Betrieb's location, is left alone, label and stamp, and reported; batches in id order, each read
FOR NO KEY UPDATE SKIP LOCKED, so a row a writer holds waits for the next night.
"""

import datetime as dt
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.platform.public import get_location_labels, get_user_display_labels
from app.worktime.models.absence import WorktimeAbsence
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.models.person import LABEL_LENGTH, WorktimePerson

_BATCH = 500


@dataclass
class RefreshReport:
    # (row id, the label it had, the label it has now)
    changed: list[tuple[uuid.UUID, str | None, str]] = field(default_factory=list)
    restamped: int = 0
    # (row id, the platform id it names): an id naming nothing, or another Betrieb's location.
    unresolved: list[tuple[uuid.UUID, uuid.UUID]] = field(default_factory=list)


@dataclass(frozen=True)
class _Current:
    """The name platform has now; `keep` for a deactivated user, whose copy stays as it is."""

    label: str
    keep: bool = False


def refresh_person_labels(db: Session, *, commit: Callable[[], None] | None = None) -> RefreshReport:
    """People first, then absences; one report for both. An absence's fact is not stated again: whoever
    copied it refreshes the names of its people itself."""

    def current(
        db: Session, rows: Sequence[WorktimePerson] | Sequence[WorktimeAbsence]
    ) -> dict[uuid.UUID, _Current]:
        labels = get_user_display_labels(db, {row.user_id for row in rows})
        return {
            row.id: _Current(found.label, keep=found.deactivated)
            for row in rows
            if (found := labels.get(row.user_id)) is not None
        }

    finish = commit or db.commit
    report = _refresh(db, WorktimePerson, "user", current, finish)
    absences = _refresh(db, WorktimeAbsence, "user", current, finish)
    return RefreshReport(
        changed=report.changed + absences.changed,
        restamped=report.restamped + absences.restamped,
        unresolved=report.unresolved + absences.unresolved,
    )


# A removed break is on no screen, so its label may grow old.
_SHOWN = WorktimeBreak.removed_at.is_(None)


def refresh_break_location_labels(db: Session, *, commit: Callable[[], None] | None = None) -> RefreshReport:
    def current(db: Session, breaks: list[WorktimeBreak]) -> dict[uuid.UUID, _Current]:
        labels = get_location_labels(db, {row.location_id for row in breaks if row.location_id is not None})
        return {
            row.id: _Current(found.label)
            for row in breaks
            if row.location_id is not None
            and (found := labels.get(row.location_id)) is not None
            and found.dealership_id == row.tenant_id
        }

    return _refresh(db, WorktimeBreak, "location", current, commit or db.commit, _SHOWN)


def _refresh[Row: (WorktimePerson, WorktimeAbsence, WorktimeBreak)](
    db: Session,
    model: type[Row],
    of: str,
    current: Callable[[Session, list[Row]], dict[uuid.UUID, _Current]],
    finish: Callable[[], None],
    *only: ColumnElement[bool],
) -> RefreshReport:
    """`of` names the triple: `<of>_id`, `<of>_label`, `<of>_label_refreshed_at`; `only`: of which rows."""

    id_attr, label_attr, stamp_attr = f"{of}_id", f"{of}_label", f"{of}_label_refreshed_at"
    report = RefreshReport()
    last_id: uuid.UUID | None = None
    while True:
        stmt = (
            select(model)
            .where(getattr(model, id_attr).is_not(None), *only)
            .order_by(model.id)
            .limit(_BATCH)
            .with_for_update(key_share=True, skip_locked=True)
        )
        if last_id is not None:
            stmt = stmt.where(model.id > last_id)
        batch = list(db.scalars(stmt).all())
        if not batch:
            return report
        last_id = batch[-1].id

        names = current(db, batch)
        now = utcnow()
        stamp_only: list[uuid.UUID] = []
        for row in batch:
            name = names.get(row.id)
            if name is None:
                report.unresolved.append((row.id, getattr(row, id_attr)))
                continue
            held, label = getattr(row, label_attr), name.label[:LABEL_LENGTH]
            if name.keep or label == held:
                stamp_only.append(row.id)
                continue
            report.changed.append((row.id, held, label))
            setattr(row, label_attr, label)
            setattr(row, stamp_attr, now)
        db.flush()
        if stamp_only:
            db.execute(
                update(model)
                .where(model.id.in_(stamp_only))
                .values({stamp_attr: now, "updated_at": model.updated_at})
                .execution_options(synchronize_session=False)
            )
            report.restamped += len(stamp_only)
        finish()


def oldest_person_label_age_seconds(db: Session) -> float | None:
    """The gauge `dms.label.age_seconds{label="worktime.person"}` (rule 10). Well past a day: the
    job stopped, or a user id names no user. The stalest of people and absences; None without either."""

    stamps = [
        stamp
        for model in (WorktimePerson, WorktimeAbsence)
        if (stamp := db.scalar(select(func.min(model.user_label_refreshed_at)))) is not None
    ]
    return _age(min(stamps, default=None))


def oldest_break_location_label_age_seconds(db: Session) -> float | None:
    """The gauge `dms.label.age_seconds{label="worktime.break_location"}`. None when no break
    names a location."""

    return _age(db.scalar(select(func.min(WorktimeBreak.location_label_refreshed_at)).where(_SHOWN)))


def _age(stamp: dt.datetime | None) -> float | None:
    if stamp is None:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=dt.UTC)
    return (utcnow() - stamp).total_seconds()
