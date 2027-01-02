"""KAN-1872 test support: worktime rows written straight to the tables, and a Betrieb whose manager
calls the API."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit_model import AuditEvent
from app.core.auth import create_access_token
from app.core.base import utcnow
from app.core.person_day import DayPart
from app.core.relative_dates import day_in_session_zone
from app.platform.organisation.models.dealership import Location
from app.worktime.models.absence import AbsenceState, WorktimeAbsence
from app.worktime.models.break_history import WorktimeBreakMark, WorktimeBreakState
from app.worktime.models.category import AbsenceColour, WorktimeAbsenceCategory
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.models.pattern import WorktimePattern, WorktimePatternDay
from app.worktime.models.person import WorktimePerson
from app.worktime.models.presence import PresenceSource, WorktimePresence, WorktimePresenceCorrection
from app.worktime.models.template import WorktimeTemplate, WorktimeTemplateDay
from app.worktime.services.break_calendar import DatedBreak
from tests import setup_checklist_support as s
from tests.identity_support import create_dealership
from tests.token_support import dealer_group_of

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
    stamps: bool = True,
) -> WorktimePattern:
    """Monday to Thursday, 07:30-12:00 and 13:00-17:00, unless other weekdays are given."""

    pattern = WorktimePattern(
        tenant_id=person.tenant_id, person_id=person.id, valid_from=valid_from, stamps=stamps, two_weeks=False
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


LONG_AGO = dt.date(1900, 1, 1)


def break_state(row: WorktimeBreak, *, valid_from: dt.date = LONG_AGO, **fields) -> WorktimeBreakState:
    """Not added yet: how the break stands, as the migration wrote it."""

    content = ("name", "starts_at", "ends_at", "weekdays", "location_id", "counts_as_working_time", "version")
    return WorktimeBreakState(
        **{
            "tenant_id": row.tenant_id, "break_id": row.id, "valid_from": valid_from, "removed": False,
            **{name: getattr(row, name) for name in content}, **fields,
        }
    )


def add_break(
    db: Session, tenant_id: uuid.UUID, *, location_id: uuid.UUID | None = None, label: str | None = None, **fields
) -> WorktimeBreak:
    """Znüni, 09:00-09:20, Monday to Friday, on every day there is."""

    row = WorktimeBreak(
        tenant_id=tenant_id,
        location_id=location_id,
        location_label=label,
        location_label_refreshed_at=utcnow() if location_id is not None else None,
        **{
            "name": "Znüni", "starts_at": dt.time(9, 0), "ends_at": dt.time(9, 20), "weekdays": 0b0011111,
            "counts_as_working_time": False, **fields,
        },
    )
    db.add(row)
    db.flush()
    db.add(break_state(row))
    db.flush()
    return row


def break_mark(row: WorktimeBreak, person: WorktimePerson, day: dt.date, **fields) -> WorktimeBreakMark:
    """Not added yet: the person said themselves that they did not take the break."""

    return WorktimeBreakMark(
        **{
            "tenant_id": row.tenant_id, "person_id": person.id, "break_id": row.id, "day": day,
            "break_name": row.name, "taken": False, "marked_by": person.user_id, "marked_by_name": "Sandra Meier",
            "marked_at": utcnow(), **fields,
        },
    )


def fixed_break(name: str, starts: str, ends: str, *, weekdays=range(1, 8), paid: bool = False) -> DatedBreak:
    """A break as it stood on some day, for the pure arithmetic."""

    at = dt.time.fromisoformat
    return DatedBreak(uuid.uuid4(), name, frozenset(weekdays), at(starts), at(ends), paid)


def category(tenant_id: uuid.UUID, name: str = "Pikett", **fields) -> WorktimeAbsenceCategory:
    """Not added yet: «Pikett», the Betrieb's own, all four switches off."""

    return WorktimeAbsenceCategory(
        tenant_id=tenant_id,
        **{
            "name": name,
            "colour": AbsenceColour.VIOLET,
            "counts_as_working_time": False,
            "takes_holiday_days": False,
            "needs_approval": False,
            "visible_to_all": False,
            **fields,
        },
    )


def absence(
    kind: WorktimeAbsenceCategory, user_id: uuid.UUID, first: dt.date, last: dt.date | None = None, **fields
) -> WorktimeAbsence:
    """Not added yet: an approved one of whole days, entered by the person."""

    return WorktimeAbsence(
        tenant_id=kind.tenant_id,
        category_id=kind.id,
        user_id=user_id,
        **{
            "user_label": "Sandra Meier",
            "user_label_refreshed_at": utcnow(),
            "first_day": first,
            "last_day": last or first,
            "excluded_days": [],
            "part": DayPart.WHOLE,
            "state": AbsenceState.APPROVED,
            "entered_by": user_id,
            "entered_by_name": "Sandra Meier",
            "entered_at": utcnow(),
            **fields,
        },
    )


def presence(
    person: WorktimePerson, start: dt.datetime, end: dt.datetime | None = None, **fields
) -> WorktimePresence:
    """Not added yet: stamped on the PC at these instants, which may have seconds."""

    return WorktimePresence(
        tenant_id=person.tenant_id,
        person_id=person.id,
        **{
            "day": day_in_session_zone(start),
            "started_at": start.replace(second=0, microsecond=0),
            "ended_at": end.replace(second=0, microsecond=0) if end else None,
            "start_source": PresenceSource.DESKTOP,
            "end_source": PresenceSource.DESKTOP if end else None,
            "start_recorded_at": start,
            "end_recorded_at": end,
            **fields,
        },
    )


def presence_correction(row: WorktimePresence, *, by: uuid.UUID, **fields) -> WorktimePresenceCorrection:
    """Not added yet: somebody else changed the presence to the times it has."""

    return WorktimePresenceCorrection(
        tenant_id=row.tenant_id,
        presence_id=row.id,
        **{
            "old_started_at": row.started_at,
            "old_ended_at": row.ended_at,
            "new_started_at": row.started_at,
            "new_ended_at": row.ended_at,
            "reason": "Gehen vergessen",
            "by_the_person": False,
            "corrected_by": by,
            "corrected_by_name": "Boss",
            "corrected_at": utcnow(),
            **fields,
        },
    )


# --- the facts, as planning takes them -------------------------------------------------------------


def break_payload(break_id: uuid.UUID | None = None, version: int = 1, **fields) -> dict:
    """`worktime.break.changed` of a Znüni, 09:00-09:20, Monday to Friday, everywhere."""

    return {
        "breakId": str(break_id or uuid.uuid4()), "version": version, "removed": False, "name": "Znüni",
        "startsAt": "09:00:00", "endsAt": "09:20:00", "weekdays": [1, 2, 3, 4, 5], "locationId": None,
        "countsAsWorkingTime": False, **fields,
    }


def absence_payload(
    user_id: uuid.UUID, absence_id: uuid.UUID | None = None, version: int = 1, state: str = "approved", *,
    everyone: bool = True, **period,
) -> dict:
    """What planning reads of a fact `worktime.absence.*`: «Ferien» on 6 and 7 May 2027."""

    label = {"name": "Ferien", "nameTranslations": {"fr": "Vacances"}, "colour": "green"}
    return {
        "absenceId": str(absence_id or uuid.uuid4()), "userId": str(user_id), "version": version, "state": state,
        "categoryLabel": label, "everyoneLabel": label if everyone else None,
        "period": {
            "firstDay": "2027-05-06", "lastDay": "2027-05-07", "weekdays": None, "excludedDays": [], "part": "whole",
            "startsAt": None, "endsAt": None, **period,
        },
    }


# --- the API ------------------------------------------------------------------------------------

ZNUENI = {
    "name": "Znüni", "startsAt": "09:00", "endsAt": "09:20", "weekdays": [1, 2, 3, 4, 5], "locationId": None,
    "countsAsWorkingTime": False,
}
PIKETT = {
    "name": "Pikett Abschleppdienst", "nameTranslations": {"fr": "Piquet"}, "colour": "violet",
    "countsAsWorkingTime": True, "takesHolidayDays": False, "needsApproval": False, "visibleToAll": True,
    "isActive": True, "sortOrder": 11,
}
DAY_JSON = {"startsAt": "07:30", "endsAt": "12:00", "secondStartsAt": "13:00", "secondEndsAt": "17:00"}
FULL = {
    "name": "Werkstatt Vollzeit", "stamps": True, "twoWeeks": False, "isFullTime": True,
    "days": [{"weekday": weekday, **DAY_JSON} for weekday in range(1, 6)],
}


def headers_of(dealership_id, *, roles=frozenset(), manager=False, version=None, user_id=None) -> dict[str, str]:
    token = create_access_token(
        user_id=user_id or uuid.uuid4(),
        tenant_id=dealership_id,
        group_id=dealer_group_of(dealership_id),
        roles=frozenset(roles),
        is_dealer_manager=manager,
    )
    return {"Authorization": f"Bearer {token}", **({"If-Match": str(version)} if version is not None else {})}


class Betrieb:
    def __init__(self, client, db):
        self.client, self.db = client, db
        self.id = uuid.UUID(create_dealership(client))
        self.boss_id = uuid.UUID(s.manager(client, db, self.id)["id"])
        self.seat = db.scalar(select(Location.id).where(Location.tenant_id == self.id))

    def call(self, method, path, body=None, *, version=None, status=200, **headers):
        response = self.client.request(
            method, f"/v1/dealerships/{self.id}/worktime/{path}", json=body,
            headers={**headers_of(self.id, manager=True, version=version, user_id=self.boss_id), **headers},
        )
        assert response.status_code == status, response.text
        return response.json() if response.content else None

    def refused(self, method, path, body, status, reason, **kw):
        details = self.call(method, path, body, status=status, **kw)["error"]["details"]
        assert details["reason"] == reason
        return details

    def audits(self, entity_type):
        self.db.expire_all()
        return list(
            self.db.scalars(
                select(AuditEvent)
                .where(AuditEvent.tenant_id == self.id, AuditEvent.entity_type == entity_type)
                .order_by(AuditEvent.created_at, AuditEvent.id)
            )
        )

    def employee(self, first_name: str, last_name: str, **fields) -> uuid.UUID:
        user = s.manager(
            self.client, self.db, self.id, firstName=first_name, lastName=last_name, **{"isDealerManager": False, **fields}
        )
        return uuid.UUID(user["id"])
