"""KAN-1874: `worktime.public.availability_of`, the owner's own answer per person and day."""

import datetime as dt
import uuid

import pytest

from app.core.person_day import END_OF_DAY, DayPart
from app.worktime.models.absence import AbsenceState
from app.worktime.public import AvailabilityBreak, availability_of
from tests.worktime_support import Betrieb, absence, add_break, add_pattern, add_person, category

MONDAY = dt.date(2027, 5, 3)
TUESDAY, FRIDAY = MONDAY + dt.timedelta(days=1), MONDAY + dt.timedelta(days=4)
MORNING, AFTERNOON = (dt.time(7, 30), dt.time(12)), (dt.time(13), dt.time(17))
FULL = 510


@pytest.fixture()
def sandra(client, db_session):
    betrieb = Betrieb(client, db_session)
    betrieb.sandra = uuid.uuid4()
    add_pattern(db_session, add_person(db_session, betrieb.id, betrieb.sandra), valid_from=MONDAY)  # Monday to Thursday
    betrieb.kind = category(betrieb.id, "Krankheit")
    db_session.add(betrieb.kind)
    db_session.flush()
    return betrieb


def _days(betrieb, first=MONDAY, last=None, location_id=None):
    [(user_id, days)] = availability_of(
        betrieb.db, dealership_id=betrieb.id, people={betrieb.sandra: location_id}, first_day=first, last_day=last or first
    ).items()
    assert user_id == betrieb.sandra
    return days


def _away(betrieb, first=MONDAY, last=None, **fields):
    row = absence(betrieb.kind, betrieb.sandra, first, last, **fields)
    betrieb.db.add(row)
    betrieb.db.flush()
    return row


def test_unknown_hours_a_day_off_and_a_day_of_work(sandra):
    unknown, works = _days(sandra, MONDAY - dt.timedelta(days=1), MONDAY)
    assert (unknown.hours_known, unknown.intervals, unknown.plannable_minutes) == (False, (), None)
    assert (works.day, works.hours_known, works.intervals, works.plannable_minutes) == (
        MONDAY, True, (MORNING, AFTERNOON), FULL,
    )
    [off] = _days(sandra, FRIDAY)
    assert (off.hours_known, off.intervals, off.plannable_minutes) == (True, (), 0)


def test_the_breaks_are_those_of_the_location_named(sandra):
    paid = add_break(sandra.db, sandra.id, location_id=sandra.seat, label="Hauptsitz")
    paid.name, paid.counts_as_working_time = "Zvieri", True
    paid.starts_at, paid.ends_at = dt.time(15), dt.time(15, 15)
    here = add_break(sandra.db, sandra.id, location_id=sandra.seat, label="Hauptsitz")
    here.starts_at, here.ends_at = dt.time(10), dt.time(10, 10)
    add_break(sandra.db, sandra.id)
    add_break(sandra.db, uuid.uuid4())
    sandra.db.flush()
    [nowhere] = _days(sandra)
    assert nowhere.breaks == (AvailabilityBreak("Znüni", dt.time(9), dt.time(9, 20), False),)
    assert nowhere.plannable_minutes == FULL - 20
    [at_the_seat] = _days(sandra, location_id=sandra.seat)
    assert [rest.name for rest in at_the_seat.breaks] == ["Znüni", "Znüni", "Zvieri"]
    assert at_the_seat.plannable_minutes == FULL - 30, "a paid break stays plannable"


def test_an_approved_absence_takes_time_and_a_requested_one_is_only_listed(sandra):
    add_break(sandra.db, sandra.id)
    sick = _away(sandra, part=DayPart.MORNING)
    asked = _away(sandra, TUESDAY, state=AbsenceState.REQUESTED)
    _away(sandra, state=AbsenceState.WITHDRAWN)
    monday, tuesday = _days(sandra, last=TUESDAY)
    [away] = monday.absences
    assert (away.absence_id, away.state, away.intervals) == (sick.id, "approved", (MORNING,))
    assert away.category_label == {"name": "Krankheit", "nameTranslations": {}, "colour": "violet"}
    assert away.everyone_label is None
    assert monday.plannable_minutes == 240, "the break inside the absence goes once"
    [hint] = tuesday.absences
    assert (hint.absence_id, hint.state, hint.intervals) == (asked.id, "requested", ((dt.time.min, END_OF_DAY),))
    assert tuesday.plannable_minutes == FULL - 20


def test_a_kind_open_to_everybody_has_its_name_for_everybody(sandra):
    sandra.kind.visible_to_all = True
    _away(sandra)
    [monday] = _days(sandra)
    assert monday.absences[0].everyone_label == monday.absences[0].category_label
    assert monday.plannable_minutes == 0


def test_another_betrieb_is_told_nothing_and_nobody_is_an_empty_answer(sandra):
    _away(sandra)
    stranger = uuid.uuid4()
    found = availability_of(
        sandra.db, dealership_id=stranger, people={sandra.sandra: None}, first_day=MONDAY, last_day=MONDAY
    )
    [day] = found[sandra.sandra]
    assert (day.hours_known, day.breaks, day.absences) == (False, (), ())
    assert availability_of(sandra.db, dealership_id=sandra.id, people={}, first_day=MONDAY, last_day=MONDAY) == {}
