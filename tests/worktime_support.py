"""KAN-1872 test support: worktime rows written straight to the tables."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable

from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.models.pattern import WorktimePattern, WorktimePatternDay
from app.worktime.models.person import WorktimePerson
from app.worktime.models.template import WorktimeTemplate, WorktimeTemplateDay

HOURS = {
    "week": 1,
    "starts_at": dt.time(7, 30),
    "ends_at": dt.time(12, 0),
    "second_starts_at": dt.time(13, 0),
    "second_ends_at": dt.time(17, 0),
}


def add_person(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, label: str = "Sandra Meier") -> WorktimePerson:
    person = WorktimePerson(tenant_id=tenant_id, user_id=user_id, user_label=label, user_label_refreshed_at=utcnow())
    db.add(person)
    db.flush()
    return person


def add_pattern(
    db: Session,
    person: WorktimePerson,
    *,
    valid_from: dt.date = dt.date(2027, 1, 1),
    weekdays: Iterable[int] = range(1, 5),
) -> WorktimePattern:
    """Monday to Thursday, 07:30-12:00 and 13:00-17:00, unless other weekdays are given."""

    pattern = WorktimePattern(
        tenant_id=person.tenant_id, person_id=person.id, valid_from=valid_from, stamps=True, two_weeks=False
    )
    db.add(pattern)
    db.flush()
    db.add_all(
        WorktimePatternDay(tenant_id=person.tenant_id, pattern_id=pattern.id, weekday=weekday, **HOURS)
        for weekday in weekdays
    )
    db.flush()
    return pattern


def add_template(
    db: Session, tenant_id: uuid.UUID, name: str = "Vollzeit", *, is_full_time: bool = True
) -> WorktimeTemplate:
    template = WorktimeTemplate(
        tenant_id=tenant_id, name=name, stamps=True, two_weeks=False, is_full_time=is_full_time
    )
    db.add(template)
    db.flush()
    db.add_all(
        WorktimeTemplateDay(tenant_id=tenant_id, template_id=template.id, weekday=weekday, **HOURS)
        for weekday in range(1, 6)
    )
    db.flush()
    return template


def add_break(
    db: Session, tenant_id: uuid.UUID, *, location_id: uuid.UUID | None = None, label: str | None = None
) -> WorktimeBreak:
    """Znüni, 09:00-09:20, Monday to Friday."""

    row = WorktimeBreak(
        tenant_id=tenant_id,
        name="Znüni",
        starts_at=dt.time(9, 0),
        ends_at=dt.time(9, 20),
        weekdays=0b0011111,
        location_id=location_id,
        location_label=label,
        location_label_refreshed_at=utcnow() if location_id is not None else None,
    )
    db.add(row)
    db.flush()
    return row
