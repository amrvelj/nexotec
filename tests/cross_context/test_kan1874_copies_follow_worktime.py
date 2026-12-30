"""KAN-1874 (ADR-522 (4)): what the garage enters in worktime reaches planning's copies through the real transport,
and `scripts/restate_worktime_facts.py` brings what planning never heard of, telling nobody."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import sessionmaker

from app.core.outbox_model import OutboxMessage
from app.outbox_drain import drain_pending_events
from app.planning.models.fixed_break import FixedBreak
from app.planning.models.person_absence import PersonAbsence
from app.planning.models.person_hours import PersonHours
from app.platform.identity.models.notification import Notification
from app.worktime.services import absence_facts, absences
from scripts import restate_worktime_facts as restate
from tests.worktime_absence_support import FRI, THU, TODAY, Garage
from tests.worktime_support import ZNUENI, add_pattern, add_person


@pytest.fixture()
def garage(client, db_session, monkeypatch):
    monkeypatch.setattr(absences, "today", lambda: TODAY)
    monkeypatch.setattr(absence_facts, "today_in_session_zone", lambda: (TODAY, None))
    return Garage(client, db_session)


def _delivered(garage, engine):
    drain_pending_events(sessionmaker(bind=engine))
    garage.db.expire_all()


def _absences(db) -> dict[uuid.UUID, tuple]:
    rows = db.scalars(select(PersonAbsence))
    return {row.absence_id: (row.source_version, row.state.value, row.first_day, row.last_day) for row in rows}


def _breaks(db) -> list[tuple]:
    return list(db.execute(select(FixedBreak.name, FixedBreak.source_version, FixedBreak.removed)).tuples())


def test_an_absence_is_followed_from_the_request_to_its_cancellation(garage, engine):
    row = garage.enter(garage.marco, last=FRI)
    _delivered(garage, engine)
    assert _absences(garage.db) == {row.id: (1, "requested", THU, FRI)}
    garage.act(absences.approve, garage.sandra, row)
    _delivered(garage, engine)
    assert _absences(garage.db) == {row.id: (2, "approved", THU, FRI)}
    garage.act(absences.change, garage.sandra, row, entry=garage.entry(first=FRI))
    _delivered(garage, engine)
    assert _absences(garage.db) == {row.id: (3, "approved", FRI, FRI)}
    garage.act(absences.withdraw, garage.sandra, row)
    _delivered(garage, engine)
    assert _absences(garage.db) == {row.id: (4, "withdrawn", FRI, FRI)}


def test_each_absence_has_two_labels_and_a_closed_one_only_for_who_may_see_it(garage, engine):
    holidays, sick = garage.enter(garage.sandra, of=garage.marco), garage.enter(garage.beat, "sickness")
    _delivered(garage, engine)
    copies = {copy.absence_id: copy for copy in garage.db.scalars(select(PersonAbsence))}
    assert copies[holidays.id].user_id == garage.marco.user_id
    assert copies[holidays.id].everyone_label == copies[holidays.id].category_label
    assert copies[holidays.id].category_label["name"] == "Ferien"
    assert copies[sick.id].category_label["name"] == "Krankheit"
    assert copies[sick.id].everyone_label is None


def test_a_break_is_followed_until_it_is_removed(garage, engine):
    kept = garage.call("POST", "breaks", ZNUENI, status=201)
    _delivered(garage, engine)
    assert _breaks(garage.db) == [("Znüni", 1, False)]
    garage.call("PUT", f"breaks/{kept['id']}", {**ZNUENI, "name": "Pause"}, version=1)
    garage.call("DELETE", f"breaks/{kept['id']}", version=2, status=204)
    _delivered(garage, engine)
    assert _breaks(garage.db) == [("Pause", 3, True)]


# --- the restatement ----------------------------------------------------------------------------


@pytest.fixture()
def unheard(garage, engine):
    """A pattern, a break and absences whose facts planning never took: delivered, and the copies gone."""

    add_pattern(garage.db, add_person(garage.db, garage.id, garage.marco.user_id), valid_from=dt.date(2026, 1, 1))
    garage.db.commit()
    garage.call("POST", "breaks", ZNUENI, status=201)
    long_ago = TODAY - dt.timedelta(days=32)
    just_so = TODAY - dt.timedelta(days=31)
    asked = garage.enter(garage.marco)
    off = garage.enter(garage.boss, of=garage.beat)
    garage.act(absences.withdraw, garage.boss, off)
    recent = garage.enter(garage.boss, first=just_so, of=garage.beat)
    garage.enter(garage.boss, first=long_ago, of=garage.beat)
    _delivered(garage, engine)
    for model in (PersonHours, FixedBreak, PersonAbsence):
        garage.db.execute(delete(model))
    garage.db.commit()
    return garage, {
        asked.id: (1, "requested", THU, THU),
        off.id: (2, "withdrawn", THU, THU),
        recent.id: (1, "approved", just_so, just_so),
    }


def _factory(engine):
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _count(db, model) -> int:
    db.expire_all()
    return db.scalar(select(func.count()).select_from(model))


def test_a_dry_run_reports_and_writes_nothing(unheard, engine, capsys):
    garage, _ = unheard
    before = _count(garage.db, OutboxMessage)
    assert restate.main([], session_factory=_factory(engine)) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and f"{garage.id} — people: 1, breaks: 1, absences: 3" in out
    assert _count(garage.db, OutboxMessage) == before


def test_a_committed_run_fills_the_copies_tells_nobody_and_may_be_repeated(unheard, engine, capsys):
    garage, wanted = unheard
    before, told = _count(garage.db, OutboxMessage), _count(garage.db, Notification)
    for run in (1, 2):
        assert restate.main(["--commit"], session_factory=_factory(engine)) == 0
        assert "COMMITTED" in capsys.readouterr().out
        assert _count(garage.db, OutboxMessage) == before + 5 * run
        _delivered(garage, engine)
        assert _absences(garage.db) == wanted
        assert _breaks(garage.db) == [("Znüni", 1, False)]
        [hours] = garage.db.scalars(select(PersonHours))
        assert (hours.user_id, hours.source_version, len(hours.patterns)) == (garage.marco.user_id, 1, 1)
    assert _count(garage.db, Notification) == told
    correlations = garage.db.scalars(
        select(OutboxMessage.correlation_id).order_by(OutboxMessage.id.desc()).limit(10)
    ).all()
    assert len(set(correlations)) == 2 and None not in correlations


def test_one_betrieb_alone_can_be_restated_and_one_without_working_time_is_named(unheard, client, engine, capsys):
    garage, _ = unheard
    other = Garage(client, garage.db)
    other.enter(other.marco)
    before = _count(garage.db, OutboxMessage)
    assert restate.main(["--dealership", str(other.id), "--commit"], session_factory=_factory(engine)) == 0
    assert "businesses: 1" in capsys.readouterr().out
    assert _count(garage.db, OutboxMessage) == before + 1
    assert restate.main(["--dealership", str(uuid.uuid4())], session_factory=_factory(engine)) == 2
