"""The facts of an absence (ADR-522 (4); KAN-1873): `worktime.absence.requested`, `.approved`, `.changed`
and `.cancelled`.

Stated through the outbox in the write's own transaction, aggregate `absence`, tenant the Betrieb. The
payload is the whole absence after the write, so a consumer needs no earlier fact and a repeated or late
one is told by `version`:

- `absenceId`, `userId`, `personLabel`, `version`, `state`, `period` (`absence_periods.stated_period`);
- `categoryLabel` (`name`, `nameTranslations`, `colour`) for who may see it, and `everyoneLabel`, the
  same or null: null when only «Abwesend» may be shown to everybody else (Z-D-11);
- `enteredBy`, `enteredByName`, `decidedBy`, `decidedByName`: ids and names, the last two may be null;
- `occasion`: what happened, with `actorId` and `actorName`, who did it, both null when only the category
  changed or the fact is stated again, and `changeCancels`: whether the change that is asked for or decided is that the absence falls
  away, null when the fact is about no such change. A consumer of the state reads none of them; they say
  whom to tell, and what.

Neither the note nor the reason of a refusal is stated.
"""

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.outbox import OutboxEvent, publish
from app.core.relative_dates import today_in_session_zone
from app.worktime.models.absence import AbsenceOccasion, AbsenceState, WorktimeAbsence
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.services.absence_periods import period_of, stated_period

ABSENCE_REQUESTED_EVENT = "worktime.absence.requested"
ABSENCE_APPROVED_EVENT = "worktime.absence.approved"
ABSENCE_CHANGED_EVENT = "worktime.absence.changed"
ABSENCE_CANCELLED_EVENT = "worktime.absence.cancelled"

# The occasion of a fact that states a category's new name, colour or visibility. Nothing happened to
# the absence, so its history does not have it.
LABEL_CHANGED = "label_changed"
# The occasion of a fact stated again at the version it has (`services/restating.py`).
RESTATED = "restated"

LIVE_STATES = (AbsenceState.REQUESTED, AbsenceState.APPROVED)
# How long after its last day an absence still follows its category.
_FOLLOWS_FOR = dt.timedelta(days=31)

_EVENT_OF = {
    AbsenceOccasion.REQUESTED: ABSENCE_REQUESTED_EVENT,
    AbsenceOccasion.REPORTED: ABSENCE_APPROVED_EVENT,
    AbsenceOccasion.ENTERED: ABSENCE_APPROVED_EVENT,
    AbsenceOccasion.APPROVED: ABSENCE_APPROVED_EVENT,
    AbsenceOccasion.WITHDRAWN: ABSENCE_CANCELLED_EVENT,
    AbsenceOccasion.CANCELLED: ABSENCE_CANCELLED_EVENT,
}


@dataclass(frozen=True)
class Act:
    """Who did what to the absence. Without a person nobody touched it: its category changed, or its fact is
    stated again."""

    occasion: str
    actor_id: uuid.UUID | None = None
    actor_name: str | None = None
    change_cancels: bool | None = None


def category_label(category: WorktimeAbsenceCategory) -> dict[str, Any]:
    """What the fact calls `categoryLabel`."""

    return {
        "name": category.name,
        "nameTranslations": dict(category.name_translations or {}),
        "colour": category.colour.value,
    }


def everyone_label(category: WorktimeAbsenceCategory) -> dict[str, Any] | None:
    """What the fact calls `everyoneLabel`."""

    return category_label(category) if category.visible_to_all else None


def _payload(absence: WorktimeAbsence, category: WorktimeAbsenceCategory, act: Act) -> dict[str, Any]:
    return {
        "absenceId": str(absence.id),
        "userId": str(absence.user_id),
        "personLabel": absence.user_label,
        "version": absence.version,
        "state": absence.state.value,
        "occasion": act.occasion,
        "actorId": str(act.actor_id) if act.actor_id is not None else None,
        "actorName": act.actor_name,
        "changeCancels": act.change_cancels,
        "categoryLabel": category_label(category),
        "everyoneLabel": everyone_label(category),
        "period": stated_period(period_of(absence)),
        "enteredBy": str(absence.entered_by),
        "enteredByName": absence.entered_by_name,
        "decidedBy": str(absence.decided_by) if absence.decided_by is not None else None,
        "decidedByName": absence.decided_by_name,
    }


def _publish(
    db: Session, event_type: str, absence: WorktimeAbsence, category: WorktimeAbsenceCategory, act: Act
) -> None:
    publish(
        db,
        OutboxEvent(
            event_type=event_type,
            tenant_id=absence.tenant_id,
            producer="worktime",
            aggregate_type="absence",
            aggregate_id=absence.id,
            payload=_payload(absence, category, act),
        ),
    )


def publish_absence(
    db: Session,
    absence: WorktimeAbsence,
    category: WorktimeAbsenceCategory,
    occasion: AbsenceOccasion,
    *,
    actor_id: uuid.UUID,
    actor_name: str,
    change_cancels: bool | None = None,
) -> None:
    """Adds and flushes; the caller's commit makes the write and its fact land together."""

    if occasion is AbsenceOccasion.CHANGE_APPROVED and absence.state is AbsenceState.WITHDRAWN:
        event_type = ABSENCE_CANCELLED_EVENT
    else:
        event_type = _EVENT_OF.get(occasion, ABSENCE_CHANGED_EVENT)
    _publish(db, event_type, absence, category, Act(occasion.value, actor_id, actor_name, change_cancels))


def restate_absences_of(db: Session, category: WorktimeAbsenceCategory) -> int:
    """States every absence of the category that is still of use, at a new version: whoever keeps a copy
    must not go on showing a name that has just been closed. How many. The caller holds the Betrieb's lock
    and has flushed the category."""

    rows = db.scalars(
        select(WorktimeAbsence)
        .where(
            WorktimeAbsence.tenant_id == category.tenant_id,
            WorktimeAbsence.category_id == category.id,
            WorktimeAbsence.state.in_(LIVE_STATES),
            WorktimeAbsence.last_day >= today_in_session_zone()[0] - _FOLLOWS_FOR,
        )
        .order_by(WorktimeAbsence.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    for row in rows:
        row.version += 1
    db.flush()
    for row in rows:
        _publish(db, ABSENCE_CHANGED_EVENT, row, category, Act(LABEL_CHANGED))
    return len(rows)


def restate_recent_absences(db: Session, *, dealership_id: uuid.UUID) -> int:
    """States the Betrieb's absences that have not ended over a month ago once more, each at the version it has.
    A refused or withdrawn one as well: a copy may still hold it as approved. How many. The caller holds the
    Betrieb's lock."""

    rows = db.execute(
        select(WorktimeAbsence, WorktimeAbsenceCategory)
        .join(WorktimeAbsenceCategory, WorktimeAbsenceCategory.id == WorktimeAbsence.category_id)
        .where(
            WorktimeAbsence.tenant_id == dealership_id,
            WorktimeAbsence.last_day >= today_in_session_zone()[0] - _FOLLOWS_FOR,
        )
        .order_by(WorktimeAbsence.id)
        .execution_options(populate_existing=True)
    ).all()
    for absence, category in rows:
        _publish(db, ABSENCE_CHANGED_EVENT, absence, category, Act(RESTATED))
    return len(rows)
