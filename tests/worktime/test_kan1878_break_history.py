"""KAN-1878: a break changed or removed today never rewrites a past day, in the day and in the days an absence takes."""

import datetime as dt

import pytest
from sqlalchemy import select, update

from app.core.person_day import DayPart, Period
from app.core.reconciliation import ReconciliationAlarm
from app.platform.public import get_primary_location_id
from app.worktime import reconciliation
from app.worktime.models.break_history import WorktimeBreakState
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.services.counting import counted_days
from app.worktime.services.labels import oldest_break_location_label_age_seconds, refresh_break_location_labels
from tests.worktime_presence_support import MONDAY, TUESDAY, at, workshop  # noqa: F401
from tests.worktime_support import ZNUENI, add_break, break_mark, headers_of, presence

WEDNESDAY = MONDAY + dt.timedelta(days=2)


@pytest.fixture()
def garage(workshop):  # noqa: F811
    """A Znüni since ever; Marco was here 07:30-12:00 on Monday, Tuesday and Wednesday. It is Wednesday, 13:00."""

    w = workshop
    w.znueni = add_break(w.db, w.id).id
    marco = w.persons[w.marco]
    w.db.add_all(presence(marco, at("07:30", day), at("12:00", day)) for day in (MONDAY, TUESDAY, WEDNESDAY))
    w.db.commit()
    w.it_is("13:00", WEDNESDAY)
    return w


def settings(w, method, path, body=None, *, version=None, status=200):
    """A manager's write in Verwaltung."""

    answer = w.client.request(
        method, f"/v1/dealerships/{w.id}/worktime/{path}", json=body,
        headers=headers_of(w.id, manager=True, version=version, user_id=w.boss.user_id),
    )
    assert answer.status_code == status, answer.text
    return answer.json() if answer.content else None


def days(w, last=WEDNESDAY) -> list[tuple[int, int, list[int]]]:
    """Owed, worked and the minutes of the breaks of each day from Monday."""

    return [
        (day["targetMinutes"], day["actualMinutes"], [rest["minutes"] for rest in day["breaks"]])
        for day in w.days(w.marco, MONDAY, last)["items"]
    ]


def states(w) -> list[tuple[int, dt.date, bool, dt.time]]:
    w.db.expire_all()
    rows = w.db.scalars(
        select(WorktimeBreakState).where(WorktimeBreakState.break_id == w.znueni).order_by(WorktimeBreakState.version)
    )
    return [(row.version, row.valid_from, row.removed, row.ends_at) for row in rows]


BEFORE = (490, 250, [20])


def test_a_changed_break_holds_from_today(garage):
    w = garage
    assert days(w) == [BEFORE] * 3
    settings(w, "PUT", f"breaks/{w.znueni}", {**ZNUENI, "endsAt": "09:30"}, version=1)
    assert days(w) == [BEFORE, BEFORE, (480, 240, [30])]
    w.it_is("13:00", WEDNESDAY + dt.timedelta(days=1))
    assert days(w) == [BEFORE, BEFORE, (480, 240, [30])]


def test_changed_twice_in_a_day_the_last_holds(garage):
    w = garage
    settings(w, "PUT", f"breaks/{w.znueni}", {**ZNUENI, "endsAt": "09:30"}, version=1)
    settings(w, "PUT", f"breaks/{w.znueni}", {**ZNUENI, "endsAt": "09:10"}, version=2)
    assert days(w) == [BEFORE, BEFORE, (500, 260, [10])]
    assert states(w) == [
        (1, dt.date(1900, 1, 1), False, dt.time(9, 20)), (2, WEDNESDAY, False, dt.time(9, 30)),
        (3, WEDNESDAY, False, dt.time(9, 10)),
    ]


def test_a_removed_break_stays_in_the_days_before(garage):
    w = garage
    settings(w, "DELETE", f"breaks/{w.znueni}", version=1, status=204)
    assert settings(w, "GET", "breaks")["items"] == []
    assert days(w) == [BEFORE, BEFORE, (510, 270, [])]
    assert states(w)[-1] == (2, WEDNESDAY, True, dt.time(9, 20))
    assert reconciliation.run(w.db).orphans_found == 0
    # It is gone for every further write, and still marked on a day it held.
    settings(w, "PUT", f"breaks/{w.znueni}", ZNUENI, version=2, status=404)
    settings(w, "DELETE", f"breaks/{w.znueni}", version=2, status=404)
    path = f"people/{w.marco.user_id}/days/{{}}/breaks/{w.znueni}"
    assert w.ask(w.sandra, "PUT", path.format(MONDAY), {"taken": False})["actualMinutes"] == 270
    w.ask(w.sandra, "PUT", path.format(WEDNESDAY), {"taken": False}, status=409, reason="worktime_break_not_in_day")


def test_a_break_entered_today_holds_from_today(garage):
    w = garage
    settings(w, "POST", "breaks", {**ZNUENI, "startsAt": "11:00", "endsAt": "11:15"}, status=201)
    assert days(w) == [BEFORE, BEFORE, (475, 235, [20, 15])]


@pytest.mark.parametrize("change", [{"countsAsWorkingTime": True}, {"weekdays": [5]}])
def test_whatever_changes_the_days_before_stay(garage, change):
    w = garage
    settings(w, "PUT", f"breaks/{w.znueni}", {**ZNUENI, **change}, version=1)
    assert days(w)[:2] == [BEFORE, BEFORE]
    assert days(w)[2][:2] == (510, 270)


def test_a_break_given_to_another_location_stays_where_it_was_before(garage):
    w = garage
    settings(w, "PUT", f"breaks/{w.znueni}", {**ZNUENI, "locationId": str(w.seat)}, version=1)
    here = get_primary_location_id(w.db, dealership_id=w.id, user_id=w.marco.user_id) == w.seat
    assert days(w) == [BEFORE, BEFORE, BEFORE if here else (510, 270, [])]


def test_an_absence_of_hours_keeps_its_share_of_a_past_day(garage):
    """08:00 to 10:00 is 1:40 of 8:10 with the Znüni, and 2:00 of 8:30 without."""

    w = garage
    periods = [
        Period(day, day, part=DayPart.HOURS, starts_at=dt.time(8), ends_at=dt.time(10)) for day in (MONDAY, WEDNESDAY)
    ]

    def counted():
        found = counted_days(w.db, dealership_id=w.id, user_id=w.marco.user_id, periods=periods)
        return [str(entry.days) for entry in found]

    assert counted() == ["0.2", "0.2"]
    settings(w, "DELETE", f"breaks/{w.znueni}", version=1, status=204)
    assert counted() == ["0.2", "0.24"]


def test_a_removed_breaks_location_name_is_no_longer_refreshed(garage):
    w = garage
    kept = add_break(w.db, w.id, location_id=w.seat, label="Alt")
    kept.removed_at = at("13:00", WEDNESDAY)
    w.db.commit()
    assert oldest_break_location_label_age_seconds(w.db) is None
    assert refresh_break_location_labels(w.db).changed == []


def _found(w) -> set[str]:
    with pytest.raises(ReconciliationAlarm) as alarm:
        reconciliation.run(w.db)
    return {orphan.check_label for orphan in alarm.value.orphans}


@pytest.mark.parametrize(
    "past_the_state", [{"ends_at": dt.time(9, 30)}, {"version": 2}, {"removed_at": at("09:00")}, {"weekdays": 1}]
)
def test_the_night_finds_a_break_its_last_state_does_not_say(garage, past_the_state):
    w = garage
    assert reconciliation.run(w.db).orphans_found == 0
    w.db.execute(update(WorktimeBreak).values(**past_the_state))
    w.db.commit()
    assert _found(w) == {"worktime_break its last state does not say"}


def test_the_night_finds_a_mark_by_nobody(garage):
    w = garage
    row = w.db.get(WorktimeBreak, w.znueni)
    w.db.add(break_mark(row, w.persons[w.marco], MONDAY, marked_by=row.id))
    w.db.commit()
    assert _found(w) == {"worktime_break_mark.marked_by -> user.id"}
