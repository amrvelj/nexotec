"""A person's absences as who may open them reads them (FR-Z-04, FR-Z-19; KAN-1873): with the days they
take, the change that waits for a decision, their history and what the reader may do.

For the person, the superior and a manager only. The caller has asked `absence_views.may_open`; what
everybody else is told of an absence is `away.py`'s.
"""

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.person_day import Period
from app.worktime.models.absence import (
    WorktimeAbsence,
    WorktimeAbsenceChange,
    WorktimeAbsenceHistory,
)
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.services.absence_facts import LIVE_STATES
from app.worktime.services.absence_periods import asked_period_of, period_of
from app.worktime.services.absence_rights import Actor, Rights, rights_on, standing_of
from app.worktime.services.absences import open_changes_of
from app.worktime.services.counting import Counted, counted_days


@dataclass(frozen=True)
class OpenChange:
    row: WorktimeAbsenceChange
    # Both None: the absence is to fall away.
    period: Period | None
    counted: Counted | None


@dataclass(frozen=True)
class AbsenceView:
    row: WorktimeAbsence
    category: WorktimeAbsenceCategory
    counted: Counted
    open_change: OpenChange | None
    # In the order it happened.
    history: Sequence[WorktimeAbsenceHistory]
    may: Rights


def absence_of(db: Session, *, dealership_id: uuid.UUID, absence_id: uuid.UUID) -> WorktimeAbsence | None:
    return db.scalar(
        select(WorktimeAbsence).where(WorktimeAbsence.id == absence_id, WorktimeAbsence.tenant_id == dealership_id)
    )


def person_absences(
    db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID, first_day: dt.date, last_day: dt.date
) -> list[WorktimeAbsence]:
    """Those that touch these days, whatever became of them, the latest first."""

    return list(
        db.scalars(
            select(WorktimeAbsence)
            .where(
                WorktimeAbsence.tenant_id == dealership_id,
                WorktimeAbsence.user_id == user_id,
                WorktimeAbsence.first_day <= last_day,
                WorktimeAbsence.last_day >= first_day,
            )
            .order_by(WorktimeAbsence.first_day.desc(), WorktimeAbsence.id.desc())
        )
    )


def live_singles(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    periods: Sequence[Period],
    other_than: uuid.UUID | None = None,
) -> list[Period]:
    """The person's live absences that are no series, on the days of the series among `periods`: there a
    series counts nothing (`counting.counted_days`)."""

    series = [period for period in periods if period.weekdays is not None]
    if not series:
        return []
    stmt = select(WorktimeAbsence).where(
        WorktimeAbsence.tenant_id == dealership_id,
        WorktimeAbsence.user_id == user_id,
        WorktimeAbsence.state.in_(LIVE_STATES),
        WorktimeAbsence.weekdays.is_(None),
        WorktimeAbsence.first_day <= max(period.last_day for period in series),
        WorktimeAbsence.last_day >= min(period.first_day for period in series),
    )
    if other_than is not None:
        stmt = stmt.where(WorktimeAbsence.id != other_than)
    return [period_of(row) for row in db.scalars(stmt)]


def absence_views(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    rows: Sequence[WorktimeAbsence],
    actor: Actor | None,
    today: dt.date,
) -> list[AbsenceView]:
    """`rows`, all of this person, in the order given. `actor` None: a reader whose role writes nothing."""

    if not rows:
        return []
    ids = [row.id for row in rows]
    categories = {
        category.id: category
        for category in db.scalars(
            select(WorktimeAbsenceCategory).where(WorktimeAbsenceCategory.id.in_({row.category_id for row in rows}))
        )
    }
    history: dict[uuid.UUID, list[WorktimeAbsenceHistory]] = defaultdict(list)
    for entry in db.scalars(
        select(WorktimeAbsenceHistory)
        .where(WorktimeAbsenceHistory.absence_id.in_(ids))
        .order_by(WorktimeAbsenceHistory.happened_at, WorktimeAbsenceHistory.id)
    ):
        history[entry.absence_id].append(entry)
    changes = open_changes_of(db, dealership_id=dealership_id, absence_ids=ids)
    asked = {absence_id: asked_period_of(change) for absence_id, change in changes.items()}

    # One count for all of them: the person's hours and holidays are read once.
    counting = {(row.id, False): period_of(row) for row in rows}
    counting |= {(absence_id, True): period for absence_id, period in asked.items() if period is not None}
    periods = list(counting.values())
    singles = live_singles(db, dealership_id=dealership_id, user_id=user_id, periods=periods)
    counted = dict(
        zip(
            counting,
            counted_days(db, dealership_id=dealership_id, user_id=user_id, periods=periods, singles=singles),
            strict=True,
        )
    )
    standing = (
        standing_of(db, dealership_id=dealership_id, actor=actor, user_id=user_id) if actor is not None else None
    )
    return [
        AbsenceView(
            row=row,
            category=categories[row.category_id],
            counted=counted[row.id, False],
            open_change=(
                OpenChange(changes[row.id], asked[row.id], counted.get((row.id, True))) if row.id in changes else None
            ),
            history=history[row.id],
            may=(
                rights_on(
                    state=row.state,
                    period=period_of(row),
                    needs_approval=categories[row.category_id].needs_approval,
                    has_open_change=row.id in changes,
                    standing=standing,
                    today=today,
                )
                if standing is not None
                else Rights()
            ),
        )
        for row in rows
    ]
