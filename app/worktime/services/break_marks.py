"""«Pause nicht gemacht», and that word taken back (FR-Z-10; KAN-1878): one break of one day of one person.

Who may: as for a time of the day (`presence_rights.py`), the person today, the superior and a manager on any day,
without a reason. Which break: one the person was present for, in whole or in part, so none that is still ahead;
a mark that stands is taken back whatever the times have become since. Each word is a row of its own with who and
when, and the last one holds; the same word again writes nothing.

The person's row is locked first and the clock read after it, as for every write of their time. What somebody else
says is stated as `worktime.day.corrected`. The caller has checked the Betrieb, the reader and the role, and commits.
"""

import datetime as dt
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.errors import ConflictError, NotFoundError
from app.core.relative_dates import day_in_session_zone
from app.platform.public import get_primary_location_id
from app.worktime.models.break_history import WorktimeBreakMark
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.services import clock
from app.worktime.services.absences import name_of
from app.worktime.services.day_facts import DayCorrection, publish_day_corrected
from app.worktime.services.day_math import DayBreak
from app.worktime.services.days import person_records
from app.worktime.services.locks import lock_person
from app.worktime.services.presence_rights import PresenceRights, not_yours, rights_of
from app.worktime.services.viewers import Viewer

ENTITY_TYPE = "worktime_break_mark"


def may_mark(rest: DayBreak, rights: PresenceRights | None, *, day: dt.date, today: dt.date) -> bool:
    """`rights` None: a reader whose role writes nothing."""

    return rights is not None and rights.may_change(day, today=today) and (rest.minutes > 0 or not rest.taken)


def mark(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    day: dt.date,
    break_id: uuid.UUID,
    taken: bool,
    actor: Viewer,
) -> None:
    person = lock_person(db, dealership_id=dealership_id, user_id=user_id)
    if (
        db.scalar(
            select(WorktimeBreak.id).where(WorktimeBreak.id == break_id, WorktimeBreak.tenant_id == dealership_id)
        )
        is None
    ):
        raise NotFoundError("The break was not found.")
    now = clock.now()
    today = day_in_session_zone(now)
    rights = rights_of(actor, user_id)
    if day <= today and not rights.may_change(day, today=today):
        raise not_yours()

    record = person_records(
        db,
        dealership_id=dealership_id,
        primary_location_of={user_id: get_primary_location_id(db, dealership_id=dealership_id, user_id=user_id)},
        first_day=day,
        last_day=day,
    )[user_id]
    rest = next((rest for rest in record.breaks_on(day, now=now) if rest.id == break_id), None)
    if rest is not None and rest.taken is taken:
        return
    if person is None or rest is None or not may_mark(rest, rights, day=day, today=today):
        raise ConflictError(
            "The person was not present during this break on this day.",
            details={"reason": "worktime_break_not_in_day"},
        )

    row = WorktimeBreakMark(
        tenant_id=dealership_id,
        person_id=person.id,
        day=day,
        break_id=break_id,
        break_name=rest.name,
        taken=taken,
        marked_by=actor.user_id,
        marked_by_name=name_of(db, actor.user_id),
        marked_at=now,
    )
    db.add(row)
    db.flush()
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=row.id,
        tenant_id=dealership_id,
        action="create",
        actor_id=actor.user_id,
        after={"day": day.isoformat(), "breakId": str(break_id), "breakName": rest.name, "taken": taken},
    )
    if not rights.is_self:
        publish_day_corrected(
            db,
            row,
            DayCorrection.BREAK,
            user_id=user_id,
            corrected_by=actor.user_id,
            corrected_by_name=row.marked_by_name,
        )
    db.flush()
