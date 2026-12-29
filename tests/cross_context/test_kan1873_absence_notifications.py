"""KAN-1873 (FR-Z-15 to FR-Z-19, ADR-172): who is told what about an absence. Worktime's services state
the facts, platform's registered consumers tell: who decides hears of a request, the person of the
decision and of what somebody else did. No notification says which kind of absence it is (Z-RULE-4)."""

import datetime as dt
import json
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.outbox_transport import InProcessTransport
from app.platform.identity.models.notification import Notification
from app.platform.identity.models.user import User, UserStatus
from app.platform.identity.services.notification_catalogue import CATALOGUE
from app.worker import register_handlers
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.services import absence_facts, absences
from app.worktime.services.absence_periods import PeriodEntry
from tests.worktime_absence_support import FRI, THU, TODAY, Garage

MON = dt.date(2027, 5, 10)
FROM_TO = {"firstDay": "06.05.2027", "lastDay": "07.05.2027", "weekly": False}


class Told(Garage):
    """A garage whose facts are delivered: `news()` answers what each new one told, and whom."""

    def __init__(self, client, db, engine):
        super().__init__(client, db)
        self.delivered: set[uuid.UUID] = set()
        self.transport = InProcessTransport(
            sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
        )
        register_handlers(self.transport)

    def notices(self) -> list[Notification]:
        self.db.expire_all()
        return list(
            self.db.scalars(
                select(Notification).where(Notification.subject_type == "absence").order_by(Notification.id)
            )
        )

    def news(self) -> list[tuple[uuid.UUID, str, dict]]:
        known = {notice.id for notice in self.notices()}
        for fact in self.facts():
            if fact.id not in self.delivered:
                self.delivered.add(fact.id)
                self.transport.deliver(fact)
        return [
            (notice.user_id, notice.event_code.removeprefix("assignment.absence_"), notice.params)
            for notice in self.notices()
            if notice.id not in known
        ]


@pytest.fixture()
def garage(client, db_session, engine, monkeypatch):
    monkeypatch.setattr(absences, "today", lambda: TODAY)
    monkeypatch.setattr(absence_facts, "today_in_session_zone", lambda: (TODAY, None))
    return Told(client, db_session, engine)


@pytest.fixture()
def approved(garage):
    row = garage.act(absences.approve, garage.sandra, garage.enter(garage.marco, last=FRI))
    garage.news()
    return row


def test_the_superior_is_told_of_the_request_and_the_person_is_told_of_the_approval(garage):
    row = garage.enter(garage.marco, last=FRI, note="NOTIZ-7")
    assert garage.news() == [
        (garage.sandra.user_id, "requested", {"occasion": "requested", "personLabel": "Marco Rossi", **FROM_TO})
    ]
    garage.act(absences.approve, garage.sandra, row)
    assert garage.news() == [
        (garage.marco.user_id, "approved", {"occasion": "approved", "actorName": "Sandra Meier", **FROM_TO})
    ]
    for notice in garage.notices():
        assert (notice.dealership_id, notice.subject_id, notice.link) == (garage.id, row.id, f"/time?absence={row.id}")
        assert notice.delivered_at is not None


def test_the_person_is_told_of_a_refusal_without_its_reason(garage):
    row = garage.enter(garage.marco, last=FRI)
    garage.news()
    garage.act(absences.refuse, garage.sandra, row, refusal_reason="GRUND-9")
    assert garage.news() == [
        (garage.marco.user_id, "refused", {"occasion": "refused", "actorName": "Sandra Meier", **FROM_TO})
    ]


def test_an_absence_that_needs_no_approval_is_reported_to_the_superior(garage):
    garage.enter(garage.marco, "sickness", TODAY)
    [(who, code, params)] = garage.news()
    assert (who, code, params["personLabel"]) == (garage.sandra.user_id, "reported", "Marco Rossi")
    assert params["firstDay"] == params["lastDay"] == "20.04.2027"


def test_without_a_superior_every_other_manager_is_told_and_nobody_twice(garage):
    second = garage.employee("Nora", "Frei", isDealerManager=True)
    garage.enter(garage.beat)
    assert sorted(who for who, _, _ in garage.news()) == sorted([garage.boss_id, second])


def test_a_superior_who_left_since_the_request_is_not_told_but_the_manager_is(garage):
    garage.enter(garage.marco)
    garage.db.get(User, garage.sandra.user_id).status = UserStatus.DEACTIVATED
    garage.db.commit()
    assert [who for who, _, _ in garage.news()] == [garage.boss_id]


def test_a_person_who_left_since_is_told_nothing(garage):
    row = garage.enter(garage.marco)
    garage.news()
    garage.act(absences.approve, garage.sandra, row)
    garage.db.get(User, garage.marco.user_id).status = UserStatus.DEACTIVATED
    garage.db.commit()
    assert garage.news() == []


def test_the_person_is_told_what_somebody_else_does_to_their_absences(garage):
    row = garage.enter(garage.sandra, last=FRI, of=garage.marco)
    row = garage.act(absences.change, garage.boss, row, entry=garage.entry(first=THU, last=MON))
    garage.act(absences.withdraw, garage.sandra, row)
    told = garage.news()
    assert [(who, code, params["occasion"], params["lastDay"]) for who, code, params in told] == [
        (garage.marco.user_id, "changed", occasion, last)
        for occasion, last in (("entered", "07.05.2027"), ("changed", "10.05.2027"), ("cancelled", "10.05.2027"))
    ]
    assert told[0][2]["actorName"] == "Sandra Meier" != told[1][2]["actorName"]


def test_nobody_is_told_of_their_own_act(garage):
    # A request changed and taken back, a report cancelled, and a manager's own.
    row = garage.enter(garage.marco, last=FRI)
    report = garage.enter(garage.marco, "sickness", TODAY)
    garage.news()
    garage.act(absences.withdraw, garage.marco, garage.act(absences.change, garage.marco, row, entry=garage.entry()))
    garage.act(absences.withdraw, garage.marco, report)
    garage.enter(garage.boss)
    assert garage.news() == []


@pytest.mark.parametrize(("entry", "word"), [(PeriodEntry(THU, MON), "change"), (None, "cancellation")])
@pytest.mark.parametrize("approve", [True, False])
def test_a_change_that_is_asked_for_is_told_as_what_it_is(garage, approved, entry, word, approve):
    row = garage.act(absences.ask_change, garage.marco, approved, entry=entry)
    [(who, code, params)] = garage.news()
    assert (who, code, params["occasion"]) == (garage.sandra.user_id, "requested", f"{word}_requested")
    # The absence as it stands: what it is to become is on its page.
    assert params["lastDay"] == "07.05.2027"

    garage.act(absences.decide_change, garage.sandra, row, approve=approve, refusal_reason=None if approve else "Nein")
    [(who, code, params)] = garage.news()
    decided = "approved" if approve else "refused"
    assert (who, code, params["occasion"]) == (garage.marco.user_id, decided, f"{word}_{decided}")
    assert params["lastDay"] == ("10.05.2027" if approve and entry else "07.05.2027")


def test_a_change_taken_back_and_a_category_renamed_tell_nobody(garage, approved):
    row = garage.act(absences.ask_change, garage.marco, approved, entry=None)
    garage.news()
    garage.act(absences.withdraw_change, garage.marco, row)
    category = garage.db.get(WorktimeAbsenceCategory, garage.kinds["holidays"])
    assert absence_facts.restate_absences_of(garage.db, category) == 1
    garage.db.commit()
    assert garage.stated()[-1][1] == "label_changed"
    assert garage.news() == []


def test_a_weekly_series_says_so_and_a_long_name_is_cut(garage):
    marco = garage.db.get(User, garage.marco.user_id)
    marco.first_name, marco.last_name = "M" * 60, "R" * 60
    garage.db.commit()
    garage.enter(garage.marco, first=THU, last=dt.date(2027, 7, 1), weekdays=[4])
    [(_, _, params)] = garage.news()
    assert params["weekly"] is True and len(params["personLabel"]) == 64


def test_no_notification_says_which_kind_of_absence_it_is(garage):
    """Whatever happens to a sickness: neither its name, its colour nor the note is in the row, and no
    text of the catalogue names a kind."""

    row = garage.enter(garage.sandra, "sickness", TODAY, of=garage.marco, note="NOTIZ-7")
    garage.act(absences.withdraw, garage.sandra, row)
    garage.enter(garage.marco, "sickness", TODAY, note="NOTIZ-8")
    garage.news()
    notices = garage.notices()
    assert len(notices) == 3
    facts = json.dumps([fact.payload for fact in garage.facts()])
    assert "Krankheit" in facts  # the fact does say it
    stored = json.dumps([[notice.params, notice.link, notice.event_code] for notice in notices], ensure_ascii=False)
    kinds = garage.db.scalars(select(WorktimeAbsenceCategory).where(WorktimeAbsenceCategory.tenant_id == garage.id))
    names = {name for kind in kinds for name in (kind.name, *kind.name_translations.values())}
    for text in ("NOTIZ", '"red"', str(garage.kinds["sickness"]), *names):
        assert text not in stored, text
    titles = [title for spec in CATALOGUE if "absence" in spec.code.value for title in spec.push_title.values()]
    assert len(titles) == 20 and not [title for title in titles if any(name in title for name in names)]
