"""KAN-1876 test support: Marco and his superior in January 2027, on a clock the test sets, over the API."""

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.core.auth import AccessRole
from app.worktime.models.presence import WorktimePresence, WorktimePresenceCorrection
from app.worktime.services import clock
from tests.worktime_absence_support import Garage
from tests.worktime_support import add_pattern, add_person, headers_of

MONDAY = dt.date(2027, 1, 4)
TUESDAY = MONDAY + dt.timedelta(days=1)


def at(text: str, day: dt.date = MONDAY) -> dt.datetime:
    return dt.datetime.combine(day, dt.time.fromisoformat(text), tzinfo=ZoneInfo("Europe/Zurich"))


def instant(value: str | None) -> dt.datetime | None:
    return dt.datetime.fromisoformat(value) if value is not None else None


class Workshop(Garage):
    """Everybody works Monday to Thursday, 07:30-12:00 and 13:00-17:00, and stamps, from 1 January 2027."""

    def __init__(self, client, db, monkeypatch):
        super().__init__(client, db)
        self.monkeypatch = monkeypatch
        self.persons = {}
        for who, name in ((self.marco, "Marco Rossi"), (self.sandra, "Sandra Meier"), (self.boss, "Boss")):
            self.persons[who] = add_person(db, self.id, who.user_id, name)
            add_pattern(db, self.persons[who])
        db.commit()
        self.it_is("07:28")

    def it_is(self, text: str, day: dt.date = MONDAY) -> None:
        self.monkeypatch.setattr(clock, "now", lambda: at(text, day))

    def ask(self, who, method, path, json=None, *, status=200, reason=None, version=None, role=AccessRole.TECHNICIAN, **kw):
        params = kw.pop("params", None)
        response = self.client.request(
            method, f"/v1/dealerships/{self.id}/worktime/{path}", json=json, params=params,
            headers={
                **headers_of(self.id, roles={role}, manager=who.is_manager, version=version, user_id=who.user_id), **kw
            },
        )
        assert response.status_code == status, response.text
        answer = response.json()
        if reason is not None:
            assert answer["error"]["details"]["reason"] == reason
        return answer

    def stamp(self, who, direction, *, source="desktop", presence_id=None, status=201, **kw):
        body = {"direction": direction, "source": source, "presenceId": presence_id}
        return self.ask(who, "POST", "my-stamp", body, status=status, **kw)

    def times(self, start, end=None, *, day=MONDAY, end_day=None, reason=None) -> dict:
        return {
            "startedAt": at(start, day).isoformat(),
            "endedAt": at(end, end_day or day).isoformat() if end else None,
            "reason": reason,
        }

    def add(self, by, start, end=None, *, of=None, status=201, refusal=None, **times):
        path = f"people/{(of or by).user_id}/presences"
        return self.ask(by, "POST", path, self.times(start, end, **times), status=status, reason=refusal)

    def correct(self, by, presence_id, start, end=None, *, version, status=200, refusal=None, **times):
        path = f"presences/{presence_id}/corrections"
        return self.ask(by, "POST", path, self.times(start, end, **times), version=version, status=status, reason=refusal)

    def days(self, by, first=MONDAY, last=None, *, of=None, **kw):
        params = {"from": first.isoformat(), "to": (last or first).isoformat()}
        return self.ask(by, "GET", f"people/{(of or by).user_id}/days", params=params, **kw)

    def presences(self) -> list[WorktimePresence]:
        self.db.expire_all()
        return list(self.db.scalars(select(WorktimePresence).order_by(WorktimePresence.started_at)))

    def corrections(self) -> list[WorktimePresenceCorrection]:
        self.db.expire_all()
        return list(self.db.scalars(select(WorktimePresenceCorrection).order_by(WorktimePresenceCorrection.id)))


@pytest.fixture()
def workshop(client, db_session, monkeypatch):
    return Workshop(client, db_session, monkeypatch)


