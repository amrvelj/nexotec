"""KAN-1878 (FR-Z-09 to FR-Z-11): a fixed break books itself into the day, can be taken out of it and back, and a day
with too little break says so."""

import datetime as dt
import uuid

import pytest

from app.core.auth import AccessRole
from app.core.person_day import DayPart, Period
from app.worktime.models.break_history import WorktimeBreakMark
from app.worktime.services.day_math import DayAbsence, DayFacts, ShortBreak, breaks_of, short_break, work_out
from app.worktime.services.weeks import DayHours
from tests.worktime_presence_support import MONDAY, TUESDAY, at, instant, workshop  # noqa: F401
from tests.worktime_support import Betrieb, add_break, add_pattern, fixed_break

ZNUENI = fixed_break("Znüni", "09:00", "09:20")
SPRING = dt.date(2027, 3, 28)


def facts(*spans: str, day: dt.date = MONDAY, breaks=(ZNUENI,), **given) -> DayFacts:
    """07:30-12:00 and 13:00-17:00, stamped as `spans` say."""

    presences = [
        (at(start, day), at(end, day) if end else None) for start, end in (span.split("-") for span in spans)
    ]
    hours = DayHours(1, day.isoweekday(), dt.time(7, 30), dt.time(12), dt.time(13), dt.time(17))
    return DayFacts(
        **{
            "day": day, "known": True, "stamps": True, "hours": hours, "breaks": list(breaks), "presences": presences,
            **given,
        }
    )


def evening(day: dt.date = MONDAY) -> dt.datetime:
    return at("20:00", day + dt.timedelta(days=1))


def worked(*spans: str, day: dt.date = MONDAY, **given) -> int | None:
    return work_out(facts(*spans, day=day, **given), now=evening(day)).actual_minutes


def hint(*spans: str, now: dt.datetime | None = None, **given) -> ShortBreak | None:
    return short_break(facts(*spans, **given), now=now or evening())


def test_prd_example():
    """07:28-12:02 and 12:58-17:05: 4:34 and 4:07, less the Znüni 8:21, and 8:41 when it was not taken."""

    assert worked("07:28-12:02", "12:58-17:05") == 8 * 60 + 21
    assert worked("07:28-12:02", "12:58-17:05", not_taken=[ZNUENI.id]) == 8 * 60 + 41


def test_ticket_example_is_a_minute_less():
    """Until 17:04, as the ticket first had it: nothing is rounded to reach 8:21."""

    assert worked("07:28-12:02", "12:58-17:04") == 8 * 60 + 20
    assert worked("07:28-12:02", "12:58-17:04", not_taken=[ZNUENI.id]) == 8 * 60 + 40


def test_partly_present():
    assert worked("09:10-12:00") == 170 - 10
    [rest] = breaks_of(facts("09:10-12:00"), now=evening())
    assert (rest.minutes, rest.taken) == (10, True)


def test_stamped_gap_counts_once():
    """Out 09:00 to 09:20 is 8:21 as well, and never 8:01."""

    assert worked("07:28-09:00", "09:20-12:02", "12:58-17:05") == 8 * 60 + 21
    assert worked("07:28-09:05", "09:20-12:02", "12:58-17:05") == 8 * 60 + 21


def test_what_is_owed_keeps_a_break_that_was_not_taken():
    day = work_out(facts("07:30-12:00", "13:00-17:00", not_taken=[ZNUENI.id]), now=evening())
    assert (day.target_minutes, day.actual_minutes, day.difference_minutes) == (490, 510, 20)
    # Nor does an absence give the break.
    away = [DayAbsence(Period(MONDAY, MONDAY, part=DayPart.MORNING), True)]
    assert worked("13:00-17:00", absences=away, not_taken=[ZNUENI.id]) == 490


def test_union():
    """Two breaks at once count once; of two, one not taken leaves the other."""

    later = fixed_break("Zweite", "09:10", "09:30")
    both = (ZNUENI, later)
    assert worked("07:30-12:00", breaks=both) == 270 - 30
    assert worked("07:30-12:00", breaks=both, not_taken=[later.id]) == 270 - 20
    assert worked("07:30-12:00", breaks=both, not_taken=[ZNUENI.id, later.id]) == 270
    assert [rest.minutes for rest in breaks_of(facts("07:30-12:00", breaks=both), now=evening())] == [20, 20]


def test_a_paid_break_is_in_the_day_and_takes_nothing_off():
    paid = fixed_break("Zvieri", "15:00", "15:15", paid=True)
    assert worked("13:00-17:00", breaks=[paid]) == 240
    [rest] = breaks_of(facts("13:00-17:00", breaks=[paid]), now=evening())
    assert (rest.minutes, rest.counts_as_working_time) == (15, True)


def test_a_break_across_the_change_of_the_clock_takes_off_what_it_lasts():
    """28.03.2027: from 02:00 the clock shows 03:00, so 01:30 to 03:30 lasts one hour."""

    night = fixed_break("Nacht", "01:30", "03:30")
    assert worked("01:00-05:00", day=SPRING, breaks=[night]) == 180 - 60


def test_a_break_grows_as_it_passes_and_one_ahead_is_shown_without_minutes():
    def seen(time: str) -> list[int]:
        midday = fixed_break("Mittag", "12:00", "13:00")
        return [rest.minutes for rest in breaks_of(facts("07:30-", breaks=(ZNUENI, midday)), now=at(time))]

    assert [seen(time) for time in ("08:59", "09:12", "11:14", "12:30")] == [[0, 0], [12, 0], [20, 0], [20, 30]]


def test_other_weekdays_and_who_does_not_stamp():
    friday = fixed_break("Freitag", "09:00", "09:20", weekdays={5})
    assert breaks_of(facts("07:30-12:00", breaks=[friday]), now=evening()) == []
    [rest] = breaks_of(facts("07:30-12:00", stamps=False), now=evening())
    assert rest.minutes == 0


def test_labour_act_hint():
    """A day of 9:35 with the Znüni alone, whether 9:35 is meant with or without it."""

    assert hint("07:00-16:55") == ShortBreak(60, 20)  # 9:35 without the break
    assert hint("07:00-16:35") == ShortBreak(60, 20)  # 9:15
    # Nobody's time changes for it.
    assert worked("07:00-16:55") == 9 * 60 + 35


@pytest.mark.parametrize(
    ("end", "required"),
    [("12:30", None), ("12:31", 15), ("14:00", 15), ("14:01", 30), ("16:00", 30), ("16:01", 60)],
)
def test_longer_than_and_not_as_long_as(end, required):
    """From 07:00 without any break: 5:30 sharp asks for none, 7:00 for 15 and 9:00 for 30, not 60."""

    assert hint(f"07:00-{end}", breaks=[]) == (ShortBreak(required, 0) if required else None)


@pytest.mark.parametrize(("end", "required"), [("15:00", None), ("15:01", 60)])
def test_exactly_the_break_the_law_asks_for_is_enough(end, required):
    """9:00 and 9:01 of work with half an hour of break."""

    lunch = fixed_break("Mittag", "11:00", "11:30")
    assert hint(f"05:30-{end}", breaks=[lunch]) == (ShortBreak(required, 30) if required else None)


def test_gaps_and_breaks_count_as_rest_each_minute_once():
    # 9:10 of work: midday 56 minutes and the Znüni make 76.
    assert hint("07:28-12:02", "12:58-17:54") is None
    # Midday alone is not enough.
    assert hint("07:28-12:02", "12:58-17:54", not_taken=[ZNUENI.id]) == ShortBreak(60, 56)
    # Stamped out from 09:05: the gap of 15 and the 5 minutes of the break before it.
    assert hint("07:00-09:05", "09:20-16:55") == ShortBreak(60, 20)
    # A paid break is a break in law, though it is working time.
    assert hint("07:30-14:00", breaks=[fixed_break("x", "10:00", "10:15", paid=True)]) is None
    assert hint("07:30-14:00", breaks=[]) == ShortBreak(15, 0)
    # A stamp without length stretches no day.
    assert hint("05:00-05:00", "07:30-14:00", breaks=[]) == ShortBreak(15, 0)


def test_no_hint_while_somebody_is_present_or_an_end_is_missing_or_nobody_stamps():
    assert hint("07:00-", now=at("16:55")) is None
    assert hint("07:00-16:55", "17:30-") is None
    assert hint("07:00-16:55", stamps=False) is None
    assert hint() is None


# --- over the API --------------------------------------------------------------------------------


@pytest.fixture()
def marked(workshop):  # noqa: F811
    """Marco on Monday, 07:28-12:02 and 12:58-17:05, with the Znüni; still Monday, 18:00."""

    w = workshop
    w.znueni = add_break(w.db, w.id).id
    w.midday = add_break(w.db, w.id, name="Mittag", starts_at=dt.time(12), ends_at=dt.time(13)).id
    w.db.commit()
    for start, end in (("07:28", "12:02"), ("12:58", "17:05")):
        w.it_is(start)
        w.stamp(w.marco, "come")
        w.it_is(end)
        w.stamp(w.marco, "go")
    w.it_is("18:00")
    return w


def say(w, by, taken, *, day=MONDAY, of=None, break_id=None, **kw):
    path = f"people/{(of or w.marco).user_id}/days/{day.isoformat()}/breaks/{break_id or w.znueni}"
    return w.ask(by, "PUT", path, {"taken": taken}, **kw)


def rows(w) -> list[WorktimeBreakMark]:
    w.db.expire_all()
    return list(w.db.query(WorktimeBreakMark).order_by(WorktimeBreakMark.id))


def test_the_day_lists_its_breaks(marked):
    """Znüni, and of the midday break the two minutes on either side of the stamped gap."""

    [day] = marked.days(marked.marco)["items"]
    assert day["breaks"] == [
        {
            "breakId": str(break_id), "name": name, "startsAt": start, "endsAt": end, "minutes": minutes,
            "countsAsWorkingTime": False, "taken": True, "mark": None, "may": {"mark": True},
        }
        for break_id, name, start, end, minutes in (
            (marked.znueni, "Znüni", "09:00:00", "09:20:00", 20), (marked.midday, "Mittag", "12:00:00", "13:00:00", 4),
        )
    ]
    assert (day["actualMinutes"], day["shortBreak"]) == (501 - 4, None)


def test_marks(marked):
    """Said, said again, taken back: each word is kept, the last one holds."""

    w = marked
    day = say(w, w.marco, False)
    assert day["actualMinutes"] == 521 - 4
    first = day["breaks"][0]
    assert (first["taken"], first["minutes"], first["may"]) == (False, 20, {"mark": True})
    assert (first["mark"]["byName"], instant(first["mark"]["at"])) == ("Marco Rossi", at("18:00"))
    w.it_is("18:05")
    assert say(w, w.marco, False) == day
    w.it_is("18:10")
    day = say(w, w.marco, True)
    assert (day["actualMinutes"], day["breaks"][0]["taken"]) == (497, True)
    assert instant(day["breaks"][0]["mark"]["at"]) == at("18:10")
    assert w.days(w.marco)["items"] == [day]
    assert [(row.taken, row.break_name, row.marked_by, row.day) for row in rows(w)] == [
        (False, "Znüni", w.marco.user_id, MONDAY), (True, "Znüni", w.marco.user_id, MONDAY),
    ]
    assert [audit.after["taken"] for audit in w.audits("worktime_break_mark")] == [False, True]


def test_what_nobody_contradicts_is_not_written(marked):
    say(marked, marked.marco, True)
    assert rows(marked) == [] and marked.audits("worktime_break_mark") == []


def test_later_it_is_the_superiors(marked):
    w = marked
    w.it_is("08:00", TUESDAY)
    say(w, w.marco, False, status=403, reason="worktime_correction_not_yours")
    assert [rest["may"]["mark"] for rest in w.days(w.marco)["items"][0]["breaks"]] == [False, False]
    assert [rest["may"]["mark"] for rest in w.days(w.sandra, of=w.marco)["items"][0]["breaks"]] == [True, True]
    assert say(w, w.sandra, False)["breaks"][0]["mark"]["byName"] == "Sandra Meier"
    assert w.days(w.marco)["items"][0]["actualMinutes"] == 517
    say(w, w.boss, True)
    assert [row.taken for row in rows(w)] == [False, True]


def test_only_a_break_the_person_was_there_for(workshop):  # noqa: F811
    w = workshop
    w.znueni = add_break(w.db, w.id).id
    friday = add_break(w.db, w.id, weekdays=0b0010000).id
    w.db.commit()
    not_in_day = {"status": 409, "reason": "worktime_break_not_in_day"}
    say(w, w.marco, False, **not_in_day)
    w.stamp(w.marco, "come")
    w.it_is("09:00")
    say(w, w.marco, False, **not_in_day)
    w.it_is("09:01")
    say(w, w.marco, False, break_id=friday, **not_in_day)
    say(w, w.sandra, False, day=TUESDAY, **not_in_day)
    # While it runs is early enough, and it holds for all of it.
    assert say(w, w.marco, False)["actualMinutes"] == 93
    w.it_is("10:00")
    assert w.days(w.marco)["items"][0]["actualMinutes"] == 152


def test_a_mark_is_taken_back_whatever_the_times_have_become(marked):
    w = marked
    say(w, w.marco, False)
    first = w.presences()[0]
    day = w.correct(w.marco, first.id, "09:30", "12:02", version=2)
    assert (day["breaks"][0]["minutes"], day["breaks"][0]["may"]) == (0, {"mark": True})
    day = say(w, w.marco, True)
    assert (day["breaks"][0]["taken"], day["breaks"][0]["may"]) == (True, {"mark": False})
    say(w, w.marco, False, status=409, reason="worktime_break_not_in_day")


def test_a_day_without_stamping_has_no_break_to_mark(marked):
    w = marked
    add_pattern(w.db, w.persons[w.marco], valid_from=MONDAY, stamps=False)
    w.db.commit()
    [day] = w.days(w.marco)["items"]
    assert [(rest["minutes"], rest["may"]["mark"]) for rest in day["breaks"]] == [(0, False), (0, False)]
    say(w, w.marco, False, status=409, reason="worktime_break_not_in_day")


def test_who_finds_nothing_and_who_writes_nothing(client, marked):
    w = marked
    say(w, w.beat, False, status=404)
    say(w, w.marco, False, break_id=uuid.uuid4(), status=404)
    say(w, w.boss, False, role=AccessRole.PLATFORM_ADMIN, status=404)
    say(w, w.marco, False, role=AccessRole.AUDITOR, status=403)
    [read] = w.days(w.marco, role=AccessRole.AUDITOR)["items"]
    assert not any(rest["may"]["mark"] for rest in read["breaks"])
    say(w, w.marco, False, day=dt.date(1, 1, 1), status=422, reason="worktime_days_range_invalid")
    other = Betrieb(client, w.db)
    path = f"people/{w.marco.user_id}/days/2027-01-04/breaks/{w.znueni}"
    other.call("PUT", path, {"taken": False}, status=404)
    # Another Betrieb's break, of one's own people.
    theirs = add_break(w.db, other.id).id
    w.db.commit()
    say(w, w.marco, False, break_id=theirs, status=404)
    assert rows(w) == []


def test_the_body_says_taken_and_nothing_else(marked):
    path = f"people/{marked.marco.user_id}/days/2027-01-04/breaks/{marked.znueni}"
    for body in ({}, {"taken": None}, {"taken": False, "reason": "x"}):
        marked.ask(marked.marco, "PUT", path, body, status=422)


def test_the_hint_reaches_the_person_and_the_superior_and_blocks_nothing(workshop):  # noqa: F811
    w = workshop
    w.znueni = add_break(w.db, w.id).id
    w.db.commit()
    w.it_is("07:00")
    w.stamp(w.marco, "come")
    w.it_is("16:55")
    assert w.days(w.marco)["items"][0]["shortBreak"] is None
    w.stamp(w.marco, "go")
    for reader in (w.marco, w.sandra):
        [day] = w.days(reader, of=w.marco)["items"]
        assert (day["actualMinutes"], day["shortBreak"]) == (575, {"requiredMinutes": 60, "restMinutes": 20})
    assert say(w, w.marco, False)["shortBreak"] == {"requiredMinutes": 60, "restMinutes": 0}
    w.stamp(w.marco, "come")
