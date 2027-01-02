"""KAN-1882: the days nobody has to work at a location, through `platform.public`: Zurich's public holidays
of 2027 without anybody typing them, an extra free day for half a day or for every year, Betriebsferien."""

import datetime as dt
import uuid

import pytest

from app.platform.organisation.models.location_schedule import ClosureDayPart, ClosureKind, LocationClosure
from app.platform.public import NonWorkingKind, get_company_holidays, location_non_working_days
from tests.identity_support import create_dealership
from tests.platform.test_kan204_locations import _create, seed_holiday_calendars


@pytest.fixture()
def betrieb(client, db_session):
    seed_holiday_calendars(db_session)
    return create_dealership(client)


@pytest.fixture()
def zurich(client, betrieb) -> uuid.UUID:
    return uuid.UUID(_create(client, betrieb, code="zh", addressCanton="ZH")["id"])


def _closed(db, location_id, first, last=None, reason="Berchtoldstag", **fields):
    row = LocationClosure(location_id=location_id, starts_on=first, ends_on=last or first, reason=reason, **fields)
    db.add(row)
    db.flush()
    return row


def _days(db, betrieb, location_id, first, last):
    return location_non_working_days(
        db, dealership_id=uuid.UUID(betrieb), location_ids=[location_id], first_day=first, last_day=last
    )[location_id]


def _own(db, betrieb, location_id, first, last):
    return [entry for entry in _days(db, betrieb, location_id, first, last) if entry.closure_id is not None]


def test_zurich_2027(db_session, betrieb, zurich):
    days = _days(db_session, betrieb, zurich, dt.date(2027, 1, 1), dt.date(2027, 12, 31))
    assert {(entry.kind, entry.part.value) for entry in days} == {(NonWorkingKind.PUBLIC_HOLIDAY, "whole")}
    by_name = {entry.name: entry.day for entry in days}
    assert {name: by_name[name] for name in ("Karfreitag", "Ostermontag", "Auffahrt", "Pfingstmontag")} == {
        "Karfreitag": dt.date(2027, 3, 26), "Ostermontag": dt.date(2027, 3, 29),
        "Auffahrt": dt.date(2027, 5, 6), "Pfingstmontag": dt.date(2027, 5, 17),
    }


def test_yearly_free_day(db_session, betrieb, zurich):
    closure = _closed(db_session, zurich, dt.date(2027, 1, 2), kind=ClosureKind.EXTRA_FREE_DAY, every_year=True)
    found = _own(db_session, betrieb, zurich, dt.date(2026, 1, 1), dt.date(2028, 12, 31))
    assert [(entry.day, entry.kind, entry.part, entry.name, entry.closure_id) for entry in found] == [
        (dt.date(year, 1, 2), NonWorkingKind.EXTRA_FREE_DAY, "whole", "Berchtoldstag", closure.id)
        for year in (2027, 2028)
    ]
    # Years after it was entered, on the first and on the last day of the range.
    [far] = _own(db_session, betrieb, zurich, dt.date(2032, 1, 2), dt.date(2033, 1, 1))
    assert far.day == dt.date(2032, 1, 2)
    [far] = _own(db_session, betrieb, zurich, dt.date(2032, 1, 3), dt.date(2033, 1, 2))
    assert far.day == dt.date(2033, 1, 2)


def test_the_29th_of_february_returns_in_leap_years_only(db_session, betrieb, zurich):
    _closed(db_session, zurich, dt.date(2028, 2, 29), kind=ClosureKind.EXTRA_FREE_DAY, every_year=True)
    for first, leap in ((2028, 2028), (2030, 2032)):
        found = _own(db_session, betrieb, zurich, dt.date(first, 1, 1), dt.date(first + 2, 12, 31))
        assert [entry.day for entry in found] == [dt.date(leap, 2, 29)]


def test_a_free_afternoon_is_half_a_day_and_betriebsferien_are_named_apart(db_session, betrieb, zurich):
    sechselaeuten = dt.date(2027, 4, 19)
    _closed(
        db_session, zurich, sechselaeuten, reason="Sechseläuten", kind=ClosureKind.EXTRA_FREE_DAY,
        day_part=ClosureDayPart.AFTERNOON,
    )
    _closed(db_session, zurich, sechselaeuten, dt.date(2027, 4, 20), reason="Umbau")
    found = _own(db_session, betrieb, zurich, sechselaeuten, dt.date(2027, 4, 30))
    assert sorted((entry.day.day, entry.kind.value, entry.part.value, entry.name) for entry in found) == [
        (19, "company_holidays", "whole", "Umbau"), (19, "extra_free_day", "afternoon", "Sechseläuten"),
        (20, "company_holidays", "whole", "Umbau"),
    ]


def test_company_holidays_are_read_by_their_own_betrieb_and_a_free_day_is_none(client, db_session, betrieb, zurich):
    summer = _closed(db_session, zurich, dt.date(2027, 7, 19), dt.date(2027, 7, 23), reason="Sommer")
    free = _closed(db_session, zurich, dt.date(2027, 4, 19), kind=ClosureKind.EXTRA_FREE_DAY)
    mine = uuid.UUID(betrieb)
    found = get_company_holidays(db_session, dealership_id=mine, closure_id=summer.id)
    assert found is not None
    assert (found.closure_id, found.location_id, found.name, found.first_day, found.last_day) == (
        summer.id, zurich, "Sommer", dt.date(2027, 7, 19), dt.date(2027, 7, 23)
    )
    other = uuid.UUID(create_dealership(client))
    assert get_company_holidays(db_session, dealership_id=other, closure_id=summer.id) is None
    assert get_company_holidays(db_session, dealership_id=mine, closure_id=free.id) is None
    # KAN-1918: asked for, a free day is read too, and says what it is.
    free_day = get_company_holidays(db_session, dealership_id=mine, closure_id=free.id, or_free_day=True)
    assert free_day is not None and (free_day.closure_id, free_day.is_company_holidays) == (free.id, False)
    assert found.is_company_holidays is True
    assert get_company_holidays(db_session, dealership_id=other, closure_id=free.id, or_free_day=True) is None
    assert get_company_holidays(db_session, dealership_id=mine, closure_id=uuid.uuid4()) is None
