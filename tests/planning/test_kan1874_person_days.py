"""KAN-1874: what the planner knows of a person's day, and the minutes of it that can be planned: the pattern less
the unpaid breaks less the approved absences."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from app.planning.models.resource import Resource
from app.planning.services.fixed_breaks import apply_break
from app.planning.services.person_absences import apply_absence
from app.planning.services.person_days import BreakTime, person_days
from app.planning.services.person_hours import apply_person_hours
from tests import planning_support as p
from tests.worktime_support import absence_payload, break_payload

MONDAY, TUESDAY, SATURDAY = p.MONDAY, p.MONDAY + dt.timedelta(days=1), p.MONDAY + dt.timedelta(days=5)
MORNING, AFTERNOON = (dt.time(7, 30), dt.time(12)), (dt.time(13), dt.time(17))
FULL = 510  # 07:30-12:00 and 13:00-17:00


@pytest.fixture()
def shop(client, db_session) -> p.Workshop:
    return p.workshop(client, db_session)


def _user(db, resource_id) -> uuid.UUID:
    return db.get(Resource, resource_id).user_id


def _absent(db, shop, first=MONDAY, last=None, state="approved", **period):
    _, after = apply_absence(
        db, dealership_id=shop.dealership_id,
        payload=absence_payload(
            _user(db, shop.lea), state=state, firstDay=first.isoformat(), lastDay=(last or first).isoformat(), **period
        ),
    )
    db.commit()
    return after


def _break(db, shop, **fields):
    apply_break(db, dealership_id=shop.dealership_id, payload=break_payload(**fields))
    db.commit()


def _days(db, shop, first=MONDAY, last=None, person=None):
    resources = db.scalars(select(Resource).where(Resource.tenant_id == shop.dealership_id)).all()
    found = person_days(db, dealership_id=shop.dealership_id, resources=resources, first_day=first, last_day=last or first)
    assert found.keys() == {shop.lea, shop.max}, "people only"
    return found[person or shop.lea]


def _minutes(db, shop, first=MONDAY, last=None) -> list[int | None]:
    return [day.plannable_minutes for day in _days(db, shop, first, last)]


def test_unknown_hours_are_not_a_day_off(db_session, shop):
    [unknown] = _days(db_session, shop, person=shop.max)
    assert (unknown.hours_known, unknown.intervals, unknown.plannable_minutes) == (False, (), None)
    [off] = _days(db_session, shop, SATURDAY)
    assert (off.hours_known, off.intervals, off.plannable_minutes) == (True, (), 0)
    [works] = _days(db_session, shop)
    assert (works.day, works.intervals, works.plannable_minutes) == (MONDAY, (MORNING, AFTERNOON), FULL)


def test_an_unpaid_break_is_taken_off_and_a_paid_one_only_listed(db_session, shop):
    _break(db_session, shop)
    _break(db_session, shop, name="Zvieri", startsAt="15:00:00", endsAt="15:15:00", countsAsWorkingTime=True)
    [day] = _days(db_session, shop)
    assert day.breaks == (
        BreakTime("Znüni", dt.time(9), dt.time(9, 20), False), BreakTime("Zvieri", dt.time(15), dt.time(15, 15), True),
    )
    assert day.plannable_minutes == FULL - 20


def test_only_the_breaks_of_the_weekday_and_the_place_that_still_exist_count(db_session, shop):
    here, elsewhere, removed = str(shop.location_id), str(uuid.uuid4()), uuid.uuid4()
    _break(db_session, shop, weekdays=[1], locationId=here, name="hier")
    _break(db_session, shop, locationId=elsewhere, startsAt="10:00:00", endsAt="10:30:00")
    _break(db_session, shop, break_id=removed, startsAt="11:00:00", endsAt="11:30:00")
    _break(db_session, shop, break_id=removed, version=2, removed=True, startsAt="11:00:00", endsAt="11:30:00")
    apply_break(db_session, dealership_id=uuid.uuid4(), payload=break_payload(startsAt="14:00:00", endsAt="14:30:00"))
    monday, tuesday = _days(db_session, shop, last=TUESDAY)
    assert ([rest.name for rest in monday.breaks], monday.plannable_minutes) == (["hier"], FULL - 20)
    assert (tuesday.breaks, tuesday.plannable_minutes) == ((), FULL)


def test_only_an_approved_absence_takes_time(db_session, shop):
    for state in ("refused", "withdrawn"):
        _absent(db_session, shop, state=state)
    [day] = _days(db_session, shop)
    assert (day.absences, day.plannable_minutes) == ((), FULL)

    asked = _absent(db_session, shop, state="requested")
    [day] = _days(db_session, shop)
    assert [entry.absence for entry in day.absences] == [asked] and day.plannable_minutes == FULL

    _absent(db_session, shop)
    [day] = _days(db_session, shop)
    assert (len(day.absences), day.plannable_minutes) == (2, 0)


def test_a_break_inside_an_absence_is_taken_off_once(db_session, shop):
    _break(db_session, shop)  # 09:00-09:20
    _absent(db_session, shop, part="hours", startsAt="08:00:00", endsAt="09:10:00")
    assert _minutes(db_session, shop) == [FULL - 80]


def test_a_half_day_is_the_persons_own_half(db_session, shop):
    _break(db_session, shop)
    _absent(db_session, shop, part="morning")
    _absent(db_session, shop, first=TUESDAY, part="afternoon")
    monday, tuesday = _days(db_session, shop, last=TUESDAY)
    assert (monday.absences[0].intervals, monday.plannable_minutes) == ((MORNING,), 240)
    assert (tuesday.absences[0].intervals, tuesday.plannable_minutes) == ((AFTERNOON,), 250)


def test_a_series_takes_its_own_days_and_leaves_out_the_excluded_one(db_session, shop):
    _absent(
        db_session, shop, MONDAY, MONDAY + dt.timedelta(days=16), weekdays=[1, 3],
        excludedDays=[(MONDAY + dt.timedelta(days=7)).isoformat()],
    )
    free = [n for n, left in enumerate(_minutes(db_session, shop, last=MONDAY + dt.timedelta(days=18))) if left == FULL]
    assert free == [1, 3, 4, 7, 8, 10, 11, 15, 17, 18], "Mondays 0 and 14 and Wednesdays 2, 9 and 16 are taken"


def test_an_absence_from_before_the_days_asked_for_counts_and_those_beside_them_do_not(db_session, shop):
    _absent(db_session, shop, MONDAY - dt.timedelta(days=30), MONDAY)
    _absent(db_session, shop, MONDAY + dt.timedelta(days=2))
    monday, tuesday = _days(db_session, shop, last=TUESDAY)
    assert (monday.plannable_minutes, tuesday.plannable_minutes, tuesday.absences) == (0, FULL, ())


def test_the_second_week_has_its_own_minutes(db_session, shop):
    days = [
        {"week": week, "weekday": 5, "startsAt": "08:00:00", "endsAt": end, "secondStartsAt": None, "secondEndsAt": None}
        for week, end in ((1, "12:00:00"), (2, "10:00:00"))
    ]
    apply_person_hours(
        db_session, dealership_id=shop.dealership_id, user_id=_user(db_session, shop.lea), version=9,
        patterns=[{"validFrom": "2027-01-01", "weekOneStartsOn": MONDAY.isoformat(), "twoWeeks": True, "days": days}],
    )
    _break(db_session, shop)
    friday = MONDAY + dt.timedelta(days=4)
    found = _days(db_session, shop, friday, friday + dt.timedelta(days=14))
    assert [day.plannable_minutes for day in found if day.day.weekday() == 4] == [220, 100, 220]


def test_minutes_follow_the_clock_on_the_wall_on_the_day_it_changes(db_session, shop):
    """28 March is 23 hours long and 31 October 25; a shift from 01:00 to 04:00 is shown and counted as three."""

    day = {"week": 1, "weekday": 7, "startsAt": "01:00:00", "endsAt": "04:00:00", "secondStartsAt": None, "secondEndsAt": None}
    apply_person_hours(
        db_session, dealership_id=shop.dealership_id, user_id=_user(db_session, shop.lea), version=9,
        patterns=[{"validFrom": "2027-01-01", "weekOneStartsOn": MONDAY.isoformat(), "twoWeeks": False, "days": [day]}],
    )
    for sunday in (dt.date(2027, 3, 28), dt.date(2027, 10, 31)):
        assert _minutes(db_session, shop, sunday) == [180]


def test_another_garages_absence_of_the_same_person_takes_nothing_here(db_session, shop):
    user_id = _user(db_session, shop.lea)
    apply_absence(
        db_session, dealership_id=uuid.uuid4(),
        payload=absence_payload(user_id, firstDay=MONDAY.isoformat(), lastDay=MONDAY.isoformat()),
    )
    assert _minutes(db_session, shop) == [FULL]
