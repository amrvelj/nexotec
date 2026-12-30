"""KAN-1874 (rule 10): the nightly comparison of what planning works out of a person's days with what worktime works
out itself. Everything is entered in worktime and delivered by the real transport, then the copy is damaged."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import delete, func, select, update

from app.core.outbox_model import OutboxMessage, OutboxStatus
from app.core.reconciliation import ReconciliationAlarm
from app.planning import reconciliation
from app.planning.models.fixed_break import FixedBreak
from app.planning.models.person_absence import CopiedAbsenceState, PersonAbsence
from app.planning.models.person_hours import PersonHours
from app.worktime.models.absence import WorktimeAbsence
from app.worktime.services import absence_facts, absences
from tests.cross_context.test_kan1874_absence_reaches_the_planner import Planned
from tests.worktime_absence_support import THU, TODAY
from tests.worktime_support import DAY_JSON, ZNUENI

DAYS = "planner person whose days differ from worktime's"


@pytest.fixture()
def garage(client, db_session, engine, monkeypatch):
    """Stefan with a two-week pattern, on holiday for two days; Nico sick on the same two, his hours unknown; a break everywhere, one of the location and one removed. All of it delivered."""

    monkeypatch.setattr(absences, "today", lambda: TODAY)
    for module in (absence_facts, reconciliation):
        monkeypatch.setattr(module, "today_in_session_zone", lambda: (TODAY, None))
    garage = Planned(client, db_session, engine)
    garage.call(
        "POST", f"people/{garage.users['Stefan Huber']}/patterns",
        {
            "validFrom": "2026-01-05", "stamps": True, "twoWeeks": True, "templateId": None,
            "days": [{"week": 1 + weekday % 2, "weekday": weekday, **DAY_JSON} for weekday in range(1, 6)],
        },
        version=0, status=201,
    )
    garage.call("POST", "breaks", ZNUENI, status=201)
    here = {**ZNUENI, "name": "Zvieri", "startsAt": "15:00", "endsAt": "15:15", "countsAsWorkingTime": True}
    garage.call("POST", "breaks", {**here, "locationId": str(garage.seat)}, status=201)
    gone = garage.call("POST", "breaks", {**ZNUENI, "startsAt": "11:00", "endsAt": "11:10"}, status=201)
    garage.call("DELETE", f"breaks/{gone['id']}", version=1, status=204)
    garage.approve(garage.ask("Stefan Huber", "holidays"))
    garage.ask("Nico Baumann", "sickness")
    return garage


def _found(garage) -> set[tuple[str, uuid.UUID]]:
    garage.db.expire_all()
    try:
        assert reconciliation.run(garage.db).orphans_found == 0
    except ReconciliationAlarm as alarm:
        return {(orphan.check_label, orphan.source_row_id) for orphan in alarm.orphans}
    return set()


def _damage(garage, statement) -> None:
    assert garage.db.execute(statement).rowcount == 1
    garage.db.commit()


def test_copies_as_delivered_are_no_finding(garage):
    counts = [garage.db.scalar(select(func.count()).select_from(model)) for model in (PersonHours, FixedBreak, PersonAbsence)]
    assert counts == [1, 3, 2]
    assert _found(garage) == set()


@pytest.mark.parametrize(
    "changed",
    [
        {"last_day": THU}, {"state": CopiedAbsenceState.REQUESTED}, {"state": CopiedAbsenceState.WITHDRAWN},
        {"category_label": {"name": "Kurs", "nameTranslations": {}, "colour": "cyan"}}, {"everyone_label": None},
        {"everyone_label": {"name": "Kurs", "nameTranslations": {}, "colour": "cyan"}},
    ],
)
def test_an_absence_changed_by_hand_is_reported(garage, changed):
    his = PersonAbsence.user_id == garage.users["Stefan Huber"]
    _damage(garage, update(PersonAbsence).where(his).values(**changed))
    assert _found(garage) == {(DAYS, garage.stefan)}


def test_an_absence_that_never_arrived_is_reported(garage):
    _damage(garage, delete(PersonAbsence).where(PersonAbsence.user_id == garage.users["Nico Baumann"]))
    assert _found(garage) == {(DAYS, garage.nico)}


@pytest.mark.parametrize("changed", [{"ends_at": dt.time(9, 25)}, {"name": "Pause"}, {"counts_as_working_time": True}])
def test_a_break_changed_by_hand_is_reported_for_everybody_it_holds_for(garage, changed):
    everywhere = (FixedBreak.location_id.is_(None), FixedBreak.removed.is_(False))
    _damage(garage, update(FixedBreak).where(*everywhere).values(**changed))
    assert _found(garage) == {(DAYS, garage.stefan), (DAYS, garage.nico)}


def test_a_removed_break_brought_back_and_a_lost_one_are_reported(garage):
    _damage(garage, update(FixedBreak).where(FixedBreak.removed.is_(True)).values(removed=False))
    assert _found(garage) == {(DAYS, garage.stefan), (DAYS, garage.nico)}
    _damage(garage, update(FixedBreak).where(FixedBreak.starts_at == dt.time(11)).values(removed=True))
    assert _found(garage) == set()
    _damage(garage, delete(FixedBreak).where(FixedBreak.name == "Zvieri"))
    assert _found(garage) == {(DAYS, garage.stefan), (DAYS, garage.nico)}


def test_a_fact_on_its_way_is_waited_for_and_a_dead_one_is_not(garage):
    row = garage.db.scalar(select(WorktimeAbsence).where(WorktimeAbsence.user_id == garage.users["Stefan Huber"]))
    garage.call("POST", f"absences/{row.id}/withdrawal", version=row.version)
    assert _found(garage) == set()
    _damage(
        garage, update(OutboxMessage).where(OutboxMessage.status == OutboxStatus.PENDING).values(status=OutboxStatus.DEAD)
    )
    assert _found(garage) == {(DAYS, garage.stefan)}


def test_only_a_fact_of_worktime_about_this_betrieb_is_waited_for(garage):
    _damage(garage, delete(PersonAbsence).where(PersonAbsence.user_id == garage.users["Nico Baumann"]))
    fact = garage.db.scalar(select(OutboxMessage).where(OutboxMessage.event_type == "worktime.absence.requested"))
    for changed in ({"tenant_id": uuid.uuid4()}, {"producer": "platform"}):
        with garage.db.begin_nested() as unsaved:
            values = {c.name: getattr(fact, c.name) for c in OutboxMessage.__table__.columns if c.name != "id"}
            garage.db.add(OutboxMessage(**{**values, "status": OutboxStatus.PENDING, **changed}))
            garage.db.flush()
            assert reconciliation._days_unlike_the_owners(garage.db) == [garage.nico], changed
            unsaved.rollback()


def test_the_comparison_reaches_31_days_back_and_a_year_ahead(garage, monkeypatch):
    """An absence that ended earlier is stated no more, so its copy is not asked for."""

    his = PersonAbsence.user_id == garage.users["Stefan Huber"]
    _damage(garage, update(PersonAbsence).where(his).values(everyone_label=None))  # Thursday and Friday
    friday = THU + dt.timedelta(days=1)
    for today, wanted in (
        (friday + dt.timedelta(days=31), {(DAYS, garage.stefan)}), (friday + dt.timedelta(days=32), set()),
        (THU - dt.timedelta(days=366), {(DAYS, garage.stefan)}), (THU - dt.timedelta(days=367), set()),
    ):
        monkeypatch.setattr(reconciliation, "today_in_session_zone", lambda day=today: (day, None))
        assert _found(garage) == wanted, today


def test_a_fact_delivered_between_the_two_reads_is_no_finding(garage, monkeypatch):
    """The first look sees the copy before the delivery; the second finds both alike."""

    compare, looks = reconciliation._with_other_days, []

    def first_look_too_early(db, dealership_id, people):
        looks.append(len(people))
        return list(people) if len(looks) == 1 else compare(db, dealership_id, people)

    monkeypatch.setattr(reconciliation, "_with_other_days", first_look_too_early)
    assert _found(garage) == set() and looks == [2, 2]
