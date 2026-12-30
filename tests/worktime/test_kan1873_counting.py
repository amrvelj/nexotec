"""KAN-1873 (FR-Z-15, FR-Z-27): how many days an absence takes: Auffahrt, half days, hours, a two-week
rhythm, half holidays, Betriebsferien, unknown hours, whose holidays hold."""

import datetime as dt
from decimal import Decimal

import pytest

from app.core.person_day import DayPart, Period
from app.platform.identity.models.user_location import UserLocation
from app.platform.organisation.models.dealership import Location
from app.platform.organisation.models.location_schedule import ClosureDayPart, ClosureKind, LocationClosure
from app.worktime.models.pattern import WorktimePatternDay
from app.worktime.services.counting import CountHint, SkipReason, counted_days
from tests.platform.test_kan204_locations import seed_holiday_calendars
from tests.worktime_support import HOURS, Betrieb, add_break, add_pattern, add_person

MON, WED, THU, FRI, SUN = (dt.date(2027, 5, day) for day in (3, 5, 6, 7, 9))


class Garage(Betrieb):
    """Marco works Monday to Friday, 07:30-12:00 and 13:00-17:00, at a seat with Zurich's holidays."""

    def __init__(self, client, db):
        super().__init__(client, db)
        self.calendars = seed_holiday_calendars(db)
        self.at(self.seat, "ZH")
        self.marco = self.employee("Marco", "Rossi")
        self.person = add_person(db, self.id, self.marco, "Marco Rossi")
        self.pattern = add_pattern(db, self.person, valid_from=dt.date(2027, 1, 4), weekdays=range(1, 6))

    def at(self, location_id, canton):
        calendar = next(row for row in self.calendars.values() if row.canton == canton)
        self.db.get(Location, location_id).holiday_calendar_id = calendar.id
        self.db.flush()

    def count(self, first, last=None, *, singles=(), **fields):
        [found] = counted_days(
            self.db, dealership_id=self.id, user_id=self.marco, periods=[Period(first, last or first, **fields)],
            singles=singles,
        )
        return found

    def days(self, *args, **fields):
        return self.count(*args, **fields).days


@pytest.fixture()
def garage(client, db_session):
    return Garage(client, db_session)


def _free_day(garage, day, part, name="Sechseläuten", **fields):
    garage.db.add(
        LocationClosure(
            location_id=garage.seat, starts_on=day, ends_on=day, reason=name, kind=ClosureKind.EXTRA_FREE_DAY,
            day_part=part, **fields,
        )
    )
    garage.db.flush()


def test_ascension_day_is_not_counted(garage):
    found = garage.count(THU, FRI)
    assert (found.days, str(found.days), found.hint) == (Decimal(1), "1", None)
    [auffahrt] = found.skipped
    assert (auffahrt.day, auffahrt.cause, auffahrt.name) == (THU, SkipReason.PUBLIC_HOLIDAY, "Auffahrt")
    assert auffahrt.names["fr"] == "Ascension"


def test_a_day_without_work_does_not_count(garage):
    found = garage.count(MON, SUN)
    assert found.days == 4
    assert [(entry.day.day, entry.cause.value) for entry in found.skipped] == [
        (6, "public_holiday"), (8, "no_work"), (9, "no_work")
    ]


def test_half_days_and_hours(garage):
    assert garage.days(WED, part=DayPart.MORNING) == Decimal("0.5")
    assert garage.days(THU, part=DayPart.AFTERNOON) == 0
    # 10:00 to 14:00 is three hours of eight and a half: midday is nobody's work.
    hours = {"part": DayPart.HOURS, "starts_at": dt.time(10), "ends_at": dt.time(14)}
    assert garage.days(WED, **hours) == Decimal("0.35")
    # The Znüni inside the absence is no work either: 08:00 to 12:00 is 220 of 490 minutes.
    add_break(garage.db, garage.id)
    assert garage.days(WED, **{**hours, "starts_at": dt.time(8), "ends_at": dt.time(12)}) == Decimal("0.45")
    assert garage.days(WED, **{**hours, "starts_at": dt.time(6), "ends_at": dt.time(20)}) == 1
    # The sum is rounded, not each day: three times 60 of 490 minutes.
    assert garage.days(MON, dt.date(2027, 5, 19), weekdays=0b100, **{
        **hours, "starts_at": dt.time(10), "ends_at": dt.time(11)
    }) == Decimal("0.37")


def test_the_second_week_of_a_rhythm_has_its_own_days(garage):
    garage.pattern.two_weeks = True
    garage.db.add(WorktimePatternDay(tenant_id=garage.id, pattern_id=garage.pattern.id, weekday=5, **{**HOURS, "week": 2}))
    garage.db.flush()
    # Week 1 is the one of 4 January: that of 3 May is the 18th, so a second week.
    assert garage.days(FRI) == 1
    assert garage.days(MON) == 0
    assert garage.days(dt.date(2027, 5, 10), dt.date(2027, 5, 14)) == 5


def test_the_pattern_of_the_day_counts_and_without_one_nothing_is_known(garage):
    add_pattern(garage.db, garage.person, valid_from=WED, weekdays=[1])
    assert garage.days(MON, FRI) == 2
    before = garage.count(dt.date(2027, 1, 3), dt.date(2027, 1, 5))
    assert (before.days, before.hint) == (None, CountHint.HOURS_UNKNOWN)
    [stranger] = counted_days(garage.db, dealership_id=garage.id, user_id=garage.boss_id, periods=[Period(MON, MON)])
    assert (stranger.days, stranger.hint) == (None, CountHint.HOURS_UNKNOWN)


def test_betriebsferien_are_holidays_taken(garage):
    garage.db.add(LocationClosure(location_id=garage.seat, starts_on=MON, ends_on=FRI, reason="Brücke"))
    garage.db.flush()
    assert garage.days(MON, FRI) == 4


def test_a_day_half_free_takes_its_half_away(garage):
    _free_day(garage, MON, ClosureDayPart.AFTERNOON)
    found = garage.count(MON)
    assert (found.days, found.skipped[0].part, found.skipped[0].name) == (Decimal("0.5"), "afternoon", "Sechseläuten")
    morning = garage.count(MON, part=DayPart.MORNING)
    assert (morning.days, morning.skipped) == (Decimal("0.5"), ())
    assert garage.days(MON, part=DayPart.AFTERNOON) == 0
    # 11:00 to 15:00: the hour before midday of eight and a half.
    assert garage.days(MON, part=DayPart.HOURS, starts_at=dt.time(11), ends_at=dt.time(15)) == Decimal("0.12")
    _free_day(garage, MON, ClosureDayPart.WHOLE, "Betrieb zu")
    assert garage.days(MON) == 0


def test_a_yearly_free_day_counts_nothing_in_the_years_after(garage):
    monday = dt.date(2028, 1, 3)
    assert garage.days(monday) == 1
    _free_day(garage, dt.date(2027, 1, 3), ClosureDayPart.WHOLE, "Betriebsfeier", every_year=True)
    [skipped] = garage.count(monday).skipped
    assert (garage.days(monday), skipped.cause, skipped.name) == (0, SkipReason.EXTRA_FREE_DAY, "Betriebsfeier")


def test_the_holidays_are_those_of_the_primary_location(garage):
    corpus_christi = dt.date(2027, 5, 27)
    assert garage.days(corpus_christi) == 1
    lucerne = Location(tenant_id=garage.id, name="Luzern", is_active=True)
    garage.db.add(lucerne)
    garage.db.flush()
    garage.at(lucerne.id, "LU")
    # Two locations, and it is not known which is his.
    unknown = garage.count(THU, FRI)
    assert (unknown.days, unknown.hint) == (2, CountHint.HOLIDAYS_UNKNOWN)
    garage.db.add(UserLocation(user_id=garage.marco, location_id=lucerne.id, is_primary=True))
    garage.db.flush()
    assert (garage.days(corpus_christi), garage.days(THU, FRI)) == (0, 1)


def test_a_series_gives_way_to_a_single_absence_and_a_single_one_to_none(garage):
    tuesdays = {"weekdays": 0b10, "excluded_days": frozenset({dt.date(2027, 5, 11)})}
    first, last = MON, dt.date(2027, 5, 25)
    assert garage.days(first, last, **tuesdays) == 3
    ill = Period(dt.date(2027, 5, 17), dt.date(2027, 5, 21))
    found = garage.count(first, last, singles=[ill], **tuesdays)
    assert (found.days, [entry.cause for entry in found.skipped]) == (2, [SkipReason.OTHER_ABSENCE])
    assert garage.days(ill.first_day, ill.last_day, singles=[ill]) == 4  # Whit Monday


def test_several_periods_far_apart_are_answered_in_order(garage):
    """More than platform answers at once."""

    found = counted_days(
        garage.db, dealership_id=garage.id, user_id=garage.marco,
        periods=[Period(dt.date(2031, 5, 22), dt.date(2031, 5, 23)), Period(THU, FRI), Period(MON, MON)],
    )
    # 22 May 2031 is Auffahrt too.
    assert [entry.days for entry in found] == [1, 1, 1]
    assert counted_days(garage.db, dealership_id=garage.id, user_id=garage.marco, periods=[]) == []
