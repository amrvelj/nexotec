"""KAN-1876 (Z-RULE-1, ADR-172): the person is told when somebody else wrote their working time by hand, and only then.
Over the API, with platform's registered consumers behind it."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.outbox_model import OutboxMessage
from app.core.outbox_transport import InProcessTransport
from app.platform.identity.models.notification import Notification
from app.platform.identity.models.user import User, UserStatus
from app.worker import register_handlers
from tests.worktime_presence_support import MONDAY, TUESDAY, Workshop
from tests.worktime_support import add_break

WHY = "Stau auf der A1"


class Told(Workshop):
    """A workshop whose facts are delivered: `news()` answers what each new one told, and whom."""

    def __init__(self, client, db, monkeypatch, engine):
        super().__init__(client, db, monkeypatch)
        self.seen: set[uuid.UUID] = set()
        self.transport = InProcessTransport(
            sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
        )
        register_handlers(self.transport)

    def facts(self) -> list[OutboxMessage]:
        self.db.expire_all()
        return list(
            self.db.scalars(
                select(OutboxMessage)
                .where(OutboxMessage.tenant_id == self.id, OutboxMessage.event_type == "worktime.day.corrected")
                .order_by(OutboxMessage.id)
            )
        )

    def news(self) -> list[Notification]:
        for fact in self.facts():
            self.transport.deliver(fact)
        self.db.expire_all()
        rows = self.db.scalars(
            select(Notification).where(Notification.subject_type.in_(("presence", "break_mark"))).order_by(Notification.id)
        ).all()
        new = [row for row in rows if row.id not in self.seen]
        self.seen.update(row.id for row in new)
        return new


@pytest.fixture()
def told(client, db_session, monkeypatch, engine):
    """Marco was here on Monday, 07:28 to 17:05; it is Tuesday, 08:00."""

    w = Told(client, db_session, monkeypatch, engine)
    w.stamp(w.marco, "come")
    w.it_is("17:05")
    w.monday = w.stamp(w.marco, "go")["presence"]["id"]
    w.it_is("08:00", TUESDAY)
    return w


def test_the_person_is_told_who_corrected_which_day(told):
    told.correct(told.sandra, told.monday, "07:10", "17:05", version=2, reason=WHY)
    [fact] = told.facts()
    assert (fact.aggregate_type, str(fact.aggregate_id), fact.producer) == ("presence", told.monday, "worktime")
    assert fact.payload == {
        "presenceId": told.monday, "breakMarkId": None, "userId": str(told.marco.user_id), "day": "2027-01-04", "kind": "times",
        "correctedBy": str(told.sandra.user_id), "correctedByName": "Sandra Meier",
    }
    [notice] = told.news()
    assert (notice.user_id, notice.dealership_id) == (told.marco.user_id, told.id)
    assert (notice.event_code, notice.link) == ("assignment.worktime_corrected", "/time?day=2027-01-04")
    # Neither the times nor the reason: a notification is read on a locked phone.
    assert notice.params == {"kind": "times", "day": "04.01.2027", "actorName": "Sandra Meier"}
    assert str(notice.subject_id) == told.monday and notice.delivered_at is not None


def test_each_correction_is_told_and_a_repeated_fact_once(told):
    told.correct(told.sandra, told.monday, "07:10", "17:05", version=2, reason=WHY)
    assert len(told.news()) == 1
    assert told.news() == []
    told.correct(told.boss, told.monday, "07:20", "17:05", version=3, reason=WHY)
    [notice] = told.news()
    assert notice.user_id == told.marco.user_id and notice.params["actorName"] != "Sandra Meier"


def test_a_presence_added_for_the_person_and_a_missing_end_given_are_told(told):
    # A night: the day is the one it started on, whatever day it ends.
    told.add(told.sandra, "22:00", "02:00", end_day=TUESDAY, of=told.marco, reason=WHY)
    [notice] = told.news()
    assert notice.params == {"kind": "added", "day": "04.01.2027", "actorName": "Sandra Meier"}

    open_one = told.stamp(told.marco, "come")["presence"]["id"]
    told.it_is("08:00", TUESDAY.replace(day=6))
    told.correct(told.sandra, open_one, "08:00", "17:00", day=TUESDAY, version=1, reason=WHY)
    [notice] = told.news()
    assert (notice.params["kind"], notice.params["day"]) == ("times", "05.01.2027")


def test_a_break_marked_by_the_superior_is_told_and_by_the_person_is_not(told):
    """KAN-1878: neither the fact nor the notification names the break, and a word said again tells nobody."""

    rest = add_break(told.db, told.id)
    told.db.commit()
    path = f"people/{told.marco.user_id}/days/2027-01-04/breaks/{rest.id}"
    for _ in range(2):
        told.ask(told.sandra, "PUT", path, {"taken": False})
    [fact] = told.facts()
    mark_id = str(fact.aggregate_id)
    assert (fact.aggregate_type, fact.payload) == ("break_mark", {
        "presenceId": None, "breakMarkId": mark_id, "userId": str(told.marco.user_id), "day": "2027-01-04",
        "kind": "break", "correctedBy": str(told.sandra.user_id), "correctedByName": "Sandra Meier",
    })
    [notice] = told.news()
    assert (notice.user_id, notice.subject_type, str(notice.subject_id)) == (told.marco.user_id, "break_mark", mark_id)
    assert notice.params == {"kind": "break", "day": "04.01.2027", "actorName": "Sandra Meier"}
    told.ask(told.sandra, "PUT", path, {"taken": True})
    assert len(told.news()) == 1

    told.stamp(told.marco, "come")
    told.it_is("10:00", TUESDAY)
    told.ask(told.marco, "PUT", path.replace("01-04", "01-05"), {"taken": False})
    assert len(told.facts()) == 2


def test_nobody_is_told_of_their_own_times(told):
    today = told.stamp(told.marco, "come")["presence"]["id"]
    told.correct(told.marco, today, "07:45", day=TUESDAY, version=1)
    told.add(told.marco, "06:00", "06:30", day=TUESDAY)
    # A manager's own earlier day is theirs too.
    told.add(told.boss, "07:30", "12:00", reason=WHY)
    assert len(told.corrections()) == 3
    assert told.facts() == [] and told.news() == []


def test_what_writes_nothing_states_nothing(told):
    told.correct(told.sandra, told.monday, "07:28", "17:05", version=2)
    told.correct(told.sandra, told.monday, "07:10", "17:05", version=2, status=422, refusal="worktime_reason_too_short")
    told.add(
        told.sandra, "17:00", "18:00", of=told.marco, reason=WHY, status=409, refusal="worktime_presence_overlaps"
    )
    assert told.facts() == []


def test_who_left_since_is_told_nothing(told):
    told.correct(told.boss, told.monday, "07:28", "16:00", day=MONDAY, version=2, reason=WHY)
    told.db.get(User, told.marco.user_id).status = UserStatus.DEACTIVATED
    told.db.commit()
    assert len(told.facts()) == 1 and told.news() == []


def test_a_long_name_is_cut(told):
    sandra = told.db.get(User, told.sandra.user_id)
    sandra.first_name, sandra.last_name = "S" * 60, "M" * 60
    told.db.commit()
    told.correct(told.sandra, told.monday, "07:10", "17:05", version=2, reason=WHY)
    [notice] = told.news()
    assert len(notice.params["actorName"]) == 64
