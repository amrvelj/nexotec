"""KAN-1882: a location's open time, the closed days a channel publishes and the days nobody has to work
read a closure alike: whole, a morning, an afternoon, every year."""

import datetime as dt

import pytest

from app.platform.organisation.models.location_schedule import ClosureDayPart, ClosureKind, LocationClosure
from app.platform.public import (
    ClosedReason,
    location_channel_facts,
    location_non_working_days,
    location_open_time,
)
from tests.platform.test_kan204_locations import seed_holiday_calendars
from tests.platform.test_kan1391_location_open_time import _hours, _location

MONDAY = dt.date(2027, 4, 19)
WHOLE, MORNING, AFTERNOON = ClosureDayPart.WHOLE, ClosureDayPart.MORNING, ClosureDayPart.AFTERNOON
CLOSED = ClosedReason.CLOSURE
T = dt.time
LUNCH = [(T(7, 30), T(11, 45)), (T(13, 15), T(17))]


class Site:
    def __init__(self, client, db, code="zh-nord"):
        self.db = db
        self.dealership_id, self.location = _location(client, db, code=code)

    def closed(self, day, *parts, last=None, **fields):
        for part in parts:
            self.db.add(
                LocationClosure(
                    location_id=self.location.id, starts_on=day, ends_on=last or day, reason=f"frei {part.value}",
                    day_part=part, **{"kind": ClosureKind.EXTRA_FREE_DAY, **fields},
                )
            )
            self.db.flush()

    def read(self, day):
        """(the open hours, what closes the day, whether a channel says closed, the non-working parts)"""

        where = {"dealership_id": self.dealership_id, "location_id": self.location.id}
        open_time = location_open_time(self.db, **where, first_day=day, last_day=day)
        channel = location_channel_facts(self.db, **where, today=day - dt.timedelta(days=30))
        assert open_time is not None and channel is not None
        [on_day] = open_time.days
        free = location_non_working_days(
            self.db, dealership_id=self.dealership_id, location_ids=[self.location.id], first_day=day, last_day=day
        )[self.location.id]
        return (
            [(part.starts_at.time(), part.ends_at.time()) for part in on_day.open_intervals],
            [(part.reason, part.from_time, part.until_time, part.label) for part in on_day.closed],
            day in channel.closed_days,
            [entry.part.value for entry in free],
        )


@pytest.fixture()
def site(client, db_session):
    seed_holiday_calendars(db_session)
    site = Site(client, db_session)
    _hours(db_session, site.location, closes_at=T(11, 45), second_opens_at=T(13, 15), second_closes_at=T(17))
    return site


@pytest.mark.parametrize(
    ("parts", "intervals", "closed", "published"),
    [
        ([], LUNCH, [], False),
        ([WHOLE], [], [(CLOSED, None, None, "frei whole")], True),
        ([MORNING], LUNCH[1:], [(CLOSED, None, T(12), "frei morning")], False),
        ([AFTERNOON], LUNCH[:1], [(CLOSED, T(12), None, "frei afternoon")], False),
        # Entered one by one, the two halves close the day.
        ([MORNING, AFTERNOON], [], [(CLOSED, None, T(12), "frei morning"), (CLOSED, T(12), None, "frei afternoon")], True),
    ],
)
def test_the_three_readers_agree_on_a_day(site, parts, intervals, closed, published):
    site.closed(MONDAY, *parts)
    assert site.read(MONDAY) == (intervals, closed, published, [part.value for part in parts])
    # The day after is a day like any other.
    assert site.read(MONDAY + dt.timedelta(days=1)) == (LUNCH, [], False, [])


def test_half_a_day_cuts_hours_that_run_past_noon(client, db_session):
    seed_holiday_calendars(db_session)
    site = Site(client, db_session)
    _hours(db_session, site.location)
    site.closed(MONDAY, MORNING)
    site.closed(MONDAY + dt.timedelta(days=1), AFTERNOON)
    assert site.read(MONDAY)[0] == [(T(12), T(17))]
    assert site.read(MONDAY + dt.timedelta(days=1))[0] == [(T(7, 30), T(12))]


@pytest.mark.parametrize(("part", "intervals", "published"), [(WHOLE, [], True), (AFTERNOON, LUNCH[:1], False)])
def test_the_three_readers_agree_on_a_yearly_day(site, part, intervals, published):
    site.closed(MONDAY, part, every_year=True)
    # 19 April: a Sunday in 2026, before it was entered, and a Wednesday in 2028.
    assert site.read(MONDAY.replace(year=2026))[2:] == (False, [])
    for day in (MONDAY, MONDAY.replace(year=2028)):
        opened, closed, is_published, parts = site.read(day)
        assert (opened, is_published, parts) == (intervals, published, [part.value])
        assert [reason for reason, *_ in closed] == [CLOSED]
        assert site.read(day + dt.timedelta(days=1)) == (LUNCH, [], False, [])


def test_the_three_readers_agree_on_betriebsferien(site):
    friday = MONDAY + dt.timedelta(days=4)
    site.closed(MONDAY, WHOLE, last=friday, kind=ClosureKind.COMPANY_HOLIDAYS)
    for day in (MONDAY, friday):
        assert site.read(day) == ([], [(CLOSED, None, None, "frei whole")], True, ["whole"])
    assert site.read(friday + dt.timedelta(days=3)) == (LUNCH, [], False, [])


def test_another_locations_closure_closes_nothing_here(client, db_session, site):
    Site(client, db_session, code="zh-sued").closed(MONDAY, WHOLE)
    assert site.read(MONDAY) == (LUNCH, [], False, [])
