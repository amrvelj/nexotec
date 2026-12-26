"""KAN-1391 (AS6-03): `platform.public.location_open_time` — the open time of a
location for a range of days, on build slice 6's Easter fixture (section 7:
Thursday 25.03.2027, Good Friday 26.03., the clocks change on Sunday 28.03.,
Easter Monday 29.03., Tuesday 30.03.2027; «Service» open Monday to Friday
07:30 to 17:00).

Check 618, the data part: Good Friday, a weekly closed day and Betriebsferien
are closed; on a half public holiday only the afternoon is. (Its single open
Saturday, ruling 387, is KAN-1586.) Check 638, the data part: a location
without «Service» hours says so and has nothing open. The paragraph «For every
ticket»: another Betrieb's location reads as nothing.
"""

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

import pytest

from app.platform.organisation.models.dealership import Location
from app.platform.organisation.models.location_schedule import (
    LocationClosure,
    LocationDepartment,
    LocationOpeningHours,
)
from app.platform.public import ClosedReason, location_open_time
from tests.platform.test_dealership import _create_dealership
from tests.platform.test_kan204_locations import _create, seed_holiday_calendars

ZURICH = ZoneInfo("Europe/Zurich")
THURSDAY = dt.date(2027, 3, 25)
TUESDAY = dt.date(2027, 3, 30)


def _location(client, db_session, *, canton: str = "ZH", code: str = "zh-nord") -> tuple[uuid.UUID, Location]:
    dealership = _create_dealership(client)
    body = _create(client, dealership["id"], code=code, addressCanton=canton)
    location = db_session.get(Location, uuid.UUID(body["id"]))
    assert location is not None and location.holiday_calendar_id is not None
    return uuid.UUID(dealership["id"]), location


def _hours(db_session, location: Location, *, department=LocationDepartment.SERVICE, weekdays=range(1, 6), **times):
    for weekday in weekdays:
        db_session.add(
            LocationOpeningHours(
                location_id=location.id,
                department=department,
                weekday=weekday,
                opens_at=times.get("opens_at", dt.time(7, 30)),
                closes_at=times.get("closes_at", dt.time(17, 0)),
                second_opens_at=times.get("second_opens_at"),
                second_closes_at=times.get("second_closes_at"),
            )
        )
    db_session.flush()


def _read(db_session, dealership_id, location, first=THURSDAY, last=TUESDAY):
    answer = location_open_time(
        db_session, dealership_id=dealership_id, location_id=location.id, first_day=first, last_day=last
    )
    assert answer is not None
    return answer


@pytest.fixture()
def calendars(db_session):
    return seed_holiday_calendars(db_session)


def test_the_easter_week_in_zurich(client, db_session, calendars):
    dealership_id, location = _location(client, db_session)
    _hours(db_session, location)
    answer = _read(db_session, dealership_id, location)

    assert answer.has_opening_hours is True
    by_day = {day.day: day for day in answer.days}
    assert list(by_day) == [THURSDAY + dt.timedelta(days=n) for n in range(6)]

    thursday = by_day[THURSDAY]
    assert thursday.is_open and thursday.closed == ()
    assert [(i.starts_at, i.ends_at) for i in thursday.open_intervals] == [
        (dt.datetime(2027, 3, 25, 7, 30, tzinfo=ZURICH), dt.datetime(2027, 3, 25, 17, 0, tzinfo=ZURICH))
    ]
    # Good Friday and Easter Monday: public holidays of Zurich's calendar.
    for day, code in ((dt.date(2027, 3, 26), "good_friday"), (dt.date(2027, 3, 29), "easter_monday")):
        assert not by_day[day].is_open
        assert [(p.reason, p.from_time, p.label) for p in by_day[day].closed] == [
            (ClosedReason.PUBLIC_HOLIDAY, None, code)
        ]
    # Saturday and Sunday (the clock change): weekly closed days.
    for day in (dt.date(2027, 3, 27), dt.date(2027, 3, 28)):
        assert not by_day[day].is_open
        assert [p.reason for p in by_day[day].closed] == [ClosedReason.WEEKLY_CLOSED_DAY]
    tuesday = by_day[TUESDAY]
    assert tuesday.is_open
    # After the clock change 07:30 local is 05:30 UTC (before it, 06:30).
    assert tuesday.open_intervals[0].starts_at.astimezone(dt.UTC).time() == dt.time(5, 30)
    assert thursday.open_intervals[0].starts_at.astimezone(dt.UTC).time() == dt.time(6, 30)


def test_betriebsferien_close_every_day_they_cover_and_name_their_reason(client, db_session, calendars):
    dealership_id, location = _location(client, db_session)
    _hours(db_session, location)
    db_session.add(
        LocationClosure(
            location_id=location.id, starts_on=dt.date(2027, 3, 26), ends_on=TUESDAY, reason="Betriebsferien"
        )
    )
    db_session.flush()
    by_day = {day.day: day for day in _read(db_session, dealership_id, location).days}

    assert by_day[THURSDAY].is_open
    tuesday = by_day[TUESDAY]
    assert not tuesday.is_open
    assert [(p.reason, p.label) for p in tuesday.closed] == [(ClosedReason.CLOSURE, "Betriebsferien")]
    # Good Friday inside the Ferien names both reasons.
    assert [p.reason for p in by_day[dt.date(2027, 3, 26)].closed] == [
        ClosedReason.CLOSURE,
        ClosedReason.PUBLIC_HOLIDAY,
    ]


def test_a_half_public_holiday_closes_only_the_afternoon(client, db_session, calendars):
    # 1 May is a half holiday in Solothurn; 01.05.2026 is a Friday.
    dealership_id, location = _location(client, db_session, canton="SO", code="so-1")
    _hours(
        db_session,
        location,
        closes_at=dt.time(11, 45),
        second_opens_at=dt.time(13, 15),
        second_closes_at=dt.time(17, 0),
    )
    may_day = dt.date(2026, 5, 1)
    (day,) = _read(db_session, dealership_id, location, first=may_day, last=may_day).days

    assert day.is_open
    assert [(i.starts_at.time(), i.ends_at.time()) for i in day.open_intervals] == [(dt.time(7, 30), dt.time(11, 45))]
    assert [(p.reason, p.from_time, p.label) for p in day.closed] == [
        (ClosedReason.PUBLIC_HOLIDAY, dt.time(12, 0), "labour_day")
    ]


def test_a_half_holiday_cuts_an_interval_that_runs_past_noon(client, db_session, calendars):
    dealership_id, location = _location(client, db_session, canton="SO", code="so-2")
    _hours(db_session, location)
    may_day = dt.date(2026, 5, 1)
    (day,) = _read(db_session, dealership_id, location, first=may_day, last=may_day).days
    assert [(i.starts_at.time(), i.ends_at.time()) for i in day.open_intervals] == [(dt.time(7, 30), dt.time(12, 0))]


def test_only_the_service_hours_count(client, db_session, calendars):
    dealership_id, location = _location(client, db_session)
    _hours(db_session, location, department=LocationDepartment.SALES, weekdays=range(1, 7))
    _hours(db_session, location, weekdays=(1, 2, 3, 4))
    by_day = {day.day: day for day in _read(db_session, dealership_id, location).days}
    # Thursday is open for Service; Saturday only for Sales, so closed here.
    assert by_day[THURSDAY].is_open
    assert [p.reason for p in by_day[dt.date(2027, 3, 27)].closed] == [ClosedReason.WEEKLY_CLOSED_DAY]


def test_a_location_without_service_hours_says_so_and_is_never_open(client, db_session, calendars):
    dealership_id, location = _location(client, db_session)
    _hours(db_session, location, department=LocationDepartment.SALES)
    answer = _read(db_session, dealership_id, location)
    assert answer.has_opening_hours is False
    assert not any(day.is_open for day in answer.days)


def test_another_betriebs_location_reads_as_nothing(client, db_session, calendars):
    _, location = _location(client, db_session)
    other = uuid.UUID(_create_dealership(client)["id"])
    assert (
        location_open_time(
            db_session, dealership_id=other, location_id=location.id, first_day=THURSDAY, last_day=TUESDAY
        )
        is None
    )
    assert (
        location_open_time(
            db_session, dealership_id=other, location_id=uuid.uuid4(), first_day=THURSDAY, last_day=TUESDAY
        )
        is None
    )


def test_a_range_backwards_or_too_long_is_refused(client, db_session, calendars):
    dealership_id, location = _location(client, db_session)
    with pytest.raises(ValueError):
        _read(db_session, dealership_id, location, first=TUESDAY, last=THURSDAY)
    with pytest.raises(ValueError):
        _read(db_session, dealership_id, location, first=THURSDAY, last=THURSDAY + dt.timedelta(days=366))
    # 366 days is the longest range answered.
    assert len(_read(db_session, dealership_id, location, last=THURSDAY + dt.timedelta(days=365)).days) == 366


def test_a_deactivated_location_or_a_day_outside_its_validity_is_closed(client, db_session, calendars):
    dealership_id, location = _location(client, db_session)
    _hours(db_session, location)
    location.valid_to = THURSDAY
    db_session.flush()
    by_day = {day.day: day for day in _read(db_session, dealership_id, location).days}
    assert by_day[THURSDAY].is_open
    assert not by_day[TUESDAY].is_open
    assert [p.reason for p in by_day[TUESDAY].closed] == [ClosedReason.LOCATION_INACTIVE]

    location.valid_to = None
    location.valid_from = TUESDAY
    db_session.flush()
    by_day = {day.day: day for day in _read(db_session, dealership_id, location).days}
    assert [p.reason for p in by_day[THURSDAY].closed] == [ClosedReason.LOCATION_INACTIVE]
    assert by_day[TUESDAY].is_open

    location.valid_from = None
    location.is_active = False
    db_session.flush()
    assert not any(day.is_open for day in _read(db_session, dealership_id, location).days)
