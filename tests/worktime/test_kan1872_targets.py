"""KAN-1872, the ticket's figures: Sandra Meier works Monday to Thursday, 07:30 to 12:00 and 13:00 to
17:00; with the Znüni of 20 minutes taken off that is 32:40, and 80 % of the full week of 40:50."""

import datetime as dt
import uuid
from fractions import Fraction

import pytest

from app.platform.organisation.models.dealership import Location
from app.worktime.services import patterns
from app.worktime.services.targets import Measure, target_of
from app.worktime.services.weeks import DayHours, UnpaidBreak
from tests.worktime_support import DAY_JSON, FULL, HOURS, ZNUENI, Betrieb

MONDAY = dt.date(2027, 1, 4)
_ZNUENI = UnpaidBreak("Znüni", frozenset(range(1, 6)), dt.time(9), dt.time(9, 20))
FOUR_DAYS = {
    "validFrom": "2027-01-04", "stamps": True, "twoWeeks": False, "templateId": None,
    "days": [{"weekday": weekday, **DAY_JSON} for weekday in range(1, 5)],
}


@pytest.fixture()
def betrieb(client, db_session, monkeypatch):
    monkeypatch.setattr(patterns, "today", lambda: MONDAY)
    return Betrieb(client, db_session)


def _current(betrieb, user_id):
    found = betrieb.call("GET", f"people/{user_id}/patterns")
    return found, found["current"]


def test_four_days_are_80_percent_and_32_40(betrieb):
    betrieb.call("POST", "breaks", ZNUENI, status=201)
    betrieb.call("POST", "templates", FULL, status=201)
    sandra = betrieb.employee("Sandra", "Meier")
    betrieb.call("POST", f"people/{sandra}/patterns", FOUR_DAYS, version=0, status=201)

    found, current = _current(betrieb, sandra)

    assert (current["percent"], current["weekMinutes"]) == (80, 32 * 60 + 40)
    assert found["fullWeekMinutes"] == 40 * 60 + 50
    assert [day["targetMinutes"] for day in current["days"]] == [8 * 60 + 10] * 4
    assert current["breaksTakenOff"] == ["Znüni"]


def test_without_a_full_week_there_are_hours_and_no_percent(betrieb):
    betrieb.call("POST", "templates", {**FULL, "isFullTime": False}, status=201)
    sandra = betrieb.employee("Sandra", "Meier")
    betrieb.call("POST", f"people/{sandra}/patterns", FOUR_DAYS, version=0, status=201)
    found, current = _current(betrieb, sandra)
    assert (found["fullWeekMinutes"], current["percent"], current["weekMinutes"]) == (None, None, 34 * 60)
    assert current["breaksTakenOff"] == []


def test_a_break_at_one_location_counts_for_its_people_only_and_both_weeks_are_measured_with_it(betrieb):
    other = Location(tenant_id=betrieb.id, code="SUED", name="Süd")
    betrieb.db.add(other)
    betrieb.db.commit()
    betrieb.call("POST", "templates", FULL, status=201)
    betrieb.call("POST", "breaks", ZNUENI, status=201)
    betrieb.call("POST", "breaks", {**ZNUENI, "name": "Zvieri", "startsAt": "15:00", "endsAt": "15:10",
                                    "locationId": str(other.id)}, status=201)
    betrieb.call("POST", "breaks", {**ZNUENI, "name": "Bezahlt", "startsAt": "10:00", "endsAt": "10:15",
                                    "countsAsWorkingTime": True}, status=201)
    betrieb.call("POST", "breaks", {**ZNUENI, "name": "Mittag", "startsAt": "12:00", "endsAt": "13:00"}, status=201)
    weeks = {}
    for name, location in (("Seat", betrieb.seat), ("Süd", other.id), ("Ohne", None)):
        user_id = betrieb.employee(name, "Meier", primaryLocationId=str(location) if location else None)
        betrieb.call("POST", f"people/{user_id}/patterns", FOUR_DAYS, version=0, status=201)
        found, current = _current(betrieb, user_id)
        weeks[name] = (current["weekMinutes"], found["fullWeekMinutes"], current["percent"], current["breaksTakenOff"])
    everywhere = (32 * 60 + 40, 40 * 60 + 50, 80, ["Znüni"])
    assert weeks == {"Seat": everywhere, "Ohne": everywhere, "Süd": (32 * 60, 40 * 60, 80, ["Znüni", "Zvieri"])}


def test_a_two_week_rhythm_is_its_average_and_half_a_percent_goes_up():
    full = Measure([_ZNUENI], Fraction(5 * 490))
    days = [DayHours(**{**HOURS, "week": week}, weekday=weekday) for week, last in ((1, 5), (2, 4))
            for weekday in range(1, last + 1)]
    target = target_of(days, two_weeks=True, measure=full)
    assert (target.week_minutes, target.percent) == (2205, 90)
    one_hour = [DayHours(1, 6, dt.time(8), dt.time(9))]
    assert target_of(one_hour, two_weeks=False, measure=Measure([], Fraction(8000))).percent == 1  # 0.75
    assert target_of(one_hour, two_weeks=False, measure=Measure([], Fraction(12001))).percent == 0  # 0.4999…
    assert target_of(one_hour, two_weeks=False, measure=Measure([], Fraction(12000))).percent == 1  # 0.5


def test_somebody_who_does_not_work_is_0_percent():
    target = target_of([], two_weeks=False, measure=Measure([_ZNUENI], Fraction(2450)))
    assert (target.day_minutes, target.week_minutes, target.percent, target.breaks_taken_off) == ([], 0, 0, [])


def test_a_full_week_that_breaks_cover_whole_gives_no_percent(betrieb):
    betrieb.call("POST", "templates", {**FULL, "days": [{"weekday": 1, "startsAt": "09:00", "endsAt": "09:20"}]}, status=201)
    betrieb.call("POST", "breaks", ZNUENI, status=201)
    sandra = betrieb.employee("Sandra", "Meier")
    betrieb.call("POST", f"people/{sandra}/patterns", FOUR_DAYS, version=0, status=201)
    found, current = _current(betrieb, sandra)
    assert (found["fullWeekMinutes"], current["percent"]) == (None, None)


def test_somebody_without_hours_is_unknown_not_zero(betrieb):
    sandra = betrieb.employee("Sandra", "Meier")
    found, current = _current(betrieb, sandra)
    assert current is None
    assert (found["userId"], found["userLabel"], found["version"]) == (str(sandra), "Sandra Meier", 0)
    assert uuid.UUID(found["userId"]) == sandra
