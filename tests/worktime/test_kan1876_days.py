"""KAN-1876 (FR-Z-04): a person's days as the API answers them, with holidays and absences, and their total."""

import datetime as dt

import pytest
from sqlalchemy import event

from app.core.person_day import DayPart
from app.platform.organisation.models.dealership import Location
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.services.days import person_records
from tests.platform.test_kan204_locations import seed_holiday_calendars
from tests.worktime_presence_support import MONDAY, TUESDAY, at, workshop  # noqa: F401
from tests.worktime_support import absence, add_break, presence

FRIDAY = dt.date(2027, 1, 8)


def _absent(w, kind, first, last=None, **fields):
    category = w.db.get(WorktimeAbsenceCategory, w.kinds[kind])
    w.db.add(absence(category, w.marco.user_id, first, last, **fields))
    w.db.commit()


@pytest.fixture()
def week(workshop):  # noqa: F811
    """It is Wednesday, 10:00. Monday stamped 8:41, on Tuesday he was ill; the Znüni is unpaid, a break
    at 15:00 is paid."""

    w = workshop
    add_break(w.db, w.id)
    paid = add_break(w.db, w.id)
    paid.counts_as_working_time, paid.starts_at, paid.ends_at = True, dt.time(15), dt.time(15, 15)
    marco = w.persons[w.marco]
    w.db.add_all([presence(marco, at("07:28"), at("12:02")), presence(marco, at("12:58"), at("17:05"))])
    w.db.commit()
    _absent(w, "sickness", TUESDAY)
    w.it_is("07:30", MONDAY + dt.timedelta(days=2))
    w.stamp(w.marco, "come")
    w.it_is("10:00", MONDAY + dt.timedelta(days=2))
    return w


def test_the_week_against_the_pattern(week):
    answer = week.days(week.marco, MONDAY, FRIDAY)
    assert answer["userLabel"] == "Marco Rossi"
    assert [(day["targetMinutes"], day["actualMinutes"], day["differenceMinutes"]) for day in answer["items"]] == [
        (490, 501, 11), (490, 490, 0), (490, 130, -360), (490, None, None), (0, None, None),
    ]
    # Today is still running.
    assert answer["total"] == {
        "targetMinutes": 980, "actualMinutes": 991, "differenceMinutes": 11, "throughDay": "2027-01-05",
    }
    ill = answer["items"][1]
    assert ill["absences"][0]["label"]["name"] == "Krankheit" and ill["absences"][0]["part"] == "whole"
    assert [len(day["presences"]) for day in answer["items"]] == [2, 0, 1, 0, 0]
    assert answer["items"][4]["hours"] == []


def test_before_the_first_pattern_nothing_is_known(week):
    answer = week.days(week.marco, dt.date(2026, 12, 30), dt.date(2026, 12, 31))
    assert [(day["targetMinutes"], day["actualMinutes"]) for day in answer["items"]] == [(None, None)] * 2
    assert answer["total"] == {"targetMinutes": 0, "actualMinutes": 0, "differenceMinutes": 0, "throughDay": None}


def test_a_holiday_owes_nothing_and_stamping_on_it_is_plus(workshop):  # noqa: F811
    """FR-Z-27, Auffahrt 06.05.2027, a Thursday."""

    w = workshop
    calendars = seed_holiday_calendars(w.db).values()
    w.db.get(Location, w.seat).holiday_calendar_id = next(c.id for c in calendars if c.canton == "ZH")
    thursday = dt.date(2027, 5, 6)
    w.db.add(presence(w.persons[w.marco], at("08:00", thursday), at("10:00", thursday)))
    w.db.commit()
    w.it_is("08:00", dt.date(2027, 5, 10))
    [day] = w.days(w.marco, thursday)["items"]
    assert (day["targetMinutes"], day["differenceMinutes"]) == (0, 120)
    [holiday] = day["nonWorking"]
    assert (holiday["kind"], holiday["part"], holiday["nameTranslations"]["fr"]) == ("public_holiday", "whole", "Ascension")


def test_only_what_is_approved_counts_and_a_series_gives_way(week):
    w = week
    wednesday = MONDAY + dt.timedelta(days=2)
    w.it_is("08:00", wednesday)
    monday_next = MONDAY + dt.timedelta(days=7)
    _absent(w, "vocational_school", monday_next, monday_next, weekdays=1)
    _absent(w, "compensation", monday_next, part=DayPart.AFTERNOON)
    _absent(w, "holidays", monday_next + dt.timedelta(days=1), state="requested")
    w.it_is("08:00", monday_next + dt.timedelta(days=2))
    first, second = w.days(w.marco, monday_next, monday_next + dt.timedelta(days=1))["items"]
    assert [entry["part"] for entry in first["absences"]] == ["afternoon"]
    assert (first["actualMinutes"], second["absences"], second["actualMinutes"]) == (0, [], 0)


def test_the_superior_and_the_manager_read_them(week):
    for reader in (week.sandra, week.boss):
        [day] = week.days(reader, TUESDAY, of=week.marco)["items"]
        assert day["absences"][0]["label"]["name"] == "Krankheit" and day["may"]["add"]


def test_at_most_two_months(week):
    first = dt.date(2027, 1, 1)
    assert len(week.days(week.marco, first, dt.date(2027, 3, 3))["items"]) == 62
    refused = {"status": 422, "reason": "worktime_days_range_invalid"}
    week.days(week.marco, first, dt.date(2027, 3, 4), **refused)
    week.days(week.marco, first, dt.date(2026, 12, 31), **refused)
    week.days(week.marco, dt.date(1, 1, 1), **refused)
    week.days(week.marco, dt.date(9999, 12, 31), **refused)


def test_the_number_of_queries_does_not_grow_with_people_or_days(week):
    w = week

    def statements(people, last) -> int:
        seen = []
        connection = w.db.connection()

        def record(_conn, _cursor, statement, *_):
            seen.append(statement)

        w.db.expire_all()
        event.listen(connection, "before_cursor_execute", record)
        try:
            found = person_records(
                w.db, dealership_id=w.id, primary_location_of={who.user_id: w.seat for who in people},
                first_day=MONDAY, last_day=last,
            )
            assert set(found) == {who.user_id for who in people}
        finally:
            event.remove(connection, "before_cursor_execute", record)
        return len(seen)

    assert statements([w.marco], MONDAY) == statements([w.marco, w.sandra, w.boss, w.beat], dt.date(2027, 3, 3))
