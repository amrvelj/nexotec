"""KAN-1882 (FR-Z-27): what a person owes on one day: nothing on a public holiday or a free day, exactly half
on a half one, all of it during Betriebsferien."""

import datetime as dt

import pytest

from app.core.person_day import DayPart
from app.platform.organisation.models.location_schedule import ClosureDayPart, ClosureKind, LocationClosure
from app.platform.public import NonWorkingDay, NonWorkingKind, location_non_working_days
from app.worktime.services.targets import target_minutes_on
from app.worktime.services.weeks import DayHours, UnpaidBreak
from tests.worktime_support import Betrieb

# «Sechseläuten» 2027.
MONDAY = dt.date(2027, 4, 19)
HOURS = DayHours(1, 1, dt.time(7, 30), dt.time(12), dt.time(13), dt.time(17))
ZNUENI = UnpaidBreak("Znüni", frozenset(range(1, 6)), dt.time(9), dt.time(9, 20))


def _free(kind=NonWorkingKind.EXTRA_FREE_DAY, part=DayPart.WHOLE):
    return NonWorkingDay(day=MONDAY, kind=kind, part=part, name="x", names={}, closure_id=None)


def test_half_free_day_halves_the_target(client, db_session):
    """«Sechseläuten, Nachmittag», entered as a closure and read through platform's door."""

    betrieb = Betrieb(client, db_session)
    db_session.add(
        LocationClosure(
            location_id=betrieb.seat, starts_on=MONDAY, ends_on=MONDAY, reason="Sechseläuten",
            kind=ClosureKind.EXTRA_FREE_DAY, day_part=ClosureDayPart.AFTERNOON,
        )
    )
    db_session.flush()
    days = location_non_working_days(
        db_session, dealership_id=betrieb.id, location_ids=[betrieb.seat], first_day=MONDAY, last_day=MONDAY
    )[betrieb.seat]
    assert target_minutes_on(HOURS, [ZNUENI], []) == 8 * 60 + 10
    assert target_minutes_on(HOURS, [ZNUENI], days) == 4 * 60 + 5


@pytest.mark.parametrize(
    ("non_working", "minutes"),
    [
        ([_free()], 0),
        ([_free(NonWorkingKind.PUBLIC_HOLIDAY)], 0),
        # Not the four and a half hours of the morning: half of the day.
        ([_free(part=DayPart.MORNING)], 255),
        ([_free(NonWorkingKind.PUBLIC_HOLIDAY, DayPart.AFTERNOON)], 255),
        # The same half twice is one half; both halves are the day.
        ([_free(part=DayPart.AFTERNOON), _free(NonWorkingKind.PUBLIC_HOLIDAY, DayPart.AFTERNOON)], 255),
        ([_free(part=DayPart.MORNING), _free(part=DayPart.AFTERNOON)], 0),
        # Who works through the Betriebsferien owes the day.
        ([_free(NonWorkingKind.COMPANY_HOLIDAYS)], 510),
        ([_free(NonWorkingKind.COMPANY_HOLIDAYS), _free(NonWorkingKind.PUBLIC_HOLIDAY)], 0),
    ],
)
def test_what_is_left_of_eight_and_a_half_hours(non_working, minutes):
    assert target_minutes_on(HOURS, [], non_working) == minutes


def test_half_a_minute_goes_down_and_a_day_off_stays_one():
    odd = DayHours(1, 1, dt.time(7, 30), dt.time(12, 1))
    assert target_minutes_on(odd, [], [_free(part=DayPart.MORNING)]) == 135
    assert target_minutes_on(None, [ZNUENI], [_free(part=DayPart.MORNING)]) == 0
