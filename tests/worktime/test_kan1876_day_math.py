"""KAN-1876: what a day comes to, by itself: owed, stamped, away, and no minute twice."""

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from app.core.person_day import DayPart, Period
from app.platform.public import NonWorkingDay, NonWorkingKind
from app.worktime.services.day_math import DayAbsence, DayFacts, DayResult, Total, total_of, work_out
from app.worktime.services.weeks import DayHours, UnpaidBreak

MONDAY = dt.date(2027, 1, 4)
TUESDAY = MONDAY + dt.timedelta(days=1)
SPRING, AUTUMN = dt.date(2027, 3, 28), dt.date(2027, 10, 31)
ZNUENI = UnpaidBreak("Znüni", frozenset(range(1, 8)), dt.time(9), dt.time(9, 20))
OWED = 8 * 60 + 10


def at(text: str, day: dt.date = MONDAY, fold: int = 0) -> dt.datetime:
    return dt.datetime.combine(day, dt.time.fromisoformat(text), tzinfo=ZoneInfo("Europe/Zurich")).replace(fold=fold)


def stamped(*spans: str, day: dt.date = MONDAY):
    return [(at(start, day), at(end, day) if end else None) for start, end in (span.split("-") for span in spans)]


def day_of(*spans: str, day: dt.date = MONDAY, now: dt.datetime | None = None, **facts) -> DayResult:
    """07:30-12:00 and 13:00-17:00 with the Znüni, less it 8:10; looked at the evening after."""

    hours = DayHours(1, day.isoweekday(), dt.time(7, 30), dt.time(12), dt.time(13), dt.time(17))
    given = {
        "known": True, "stamps": True, "hours": hours, "breaks": [ZNUENI],
        "presences": stamped(*spans, day=day), **facts,
    }
    return work_out(DayFacts(day=day, **given), now=now or at("20:00", day + dt.timedelta(days=1)))


def away(counts: bool = True, **period) -> DayAbsence:
    return DayAbsence(Period(MONDAY, MONDAY, **period), counts)


def free(part=DayPart.WHOLE, kind=NonWorkingKind.PUBLIC_HOLIDAY) -> NonWorkingDay:
    return NonWorkingDay(day=MONDAY, kind=kind, part=part, name="x", names={}, closure_id=None)


def test_what_is_stamped_counts_to_the_minute_less_the_unpaid_break():
    """4:34 and 4:07, less 0:20: 8:21, the PRD's own example. A paid break is not among `breaks`."""

    assert day_of("07:28-12:02", "12:58-17:05") == DayResult(MONDAY, OWED, 8 * 60 + 21, 11)
    assert day_of("07:28-12:02", "12:58-17:05", breaks=[]).actual_minutes == 8 * 60 + 41


@pytest.mark.parametrize(
    ("spans", "taken_off"),
    [
        (("09:10-12:00",), 10),
        (("07:30-09:05",), 5),
        (("09:05-09:15",), 10),
        # Stamped out for it, or for a part of it: what is no presence is not taken off again.
        (("07:30-09:00", "09:20-12:00"), 0),
        (("07:30-09:05", "09:15-12:00"), 10),
        (("09:20-12:00",), 0),
    ],
)
def test_a_break_takes_off_what_the_person_was_present_for(spans, taken_off):
    assert day_of(*spans).actual_minutes == day_of(*spans, breaks=[]).actual_minutes - taken_off


def test_breaks_at_once_count_once_and_only_on_their_weekdays():
    later = UnpaidBreak("Zweite", frozenset({1}), dt.time(9, 10), dt.time(9, 30))
    assert day_of("07:30-12:00", breaks=[ZNUENI, later]).actual_minutes == 270 - 30
    assert day_of("07:30-12:00", breaks=[later], day=TUESDAY).actual_minutes == 270


def test_an_open_presence_loses_the_break_as_it_passes():
    assert [day_of("07:30-", now=at(text)).actual_minutes for text in ("09:00", "09:12", "09:20", "09:21")] == [
        90, 90, 90, 91,
    ]


def test_minutes_covered_twice_and_presences_without_length_count_once_or_not():
    assert day_of("08:00-10:00", "09:30-11:00", "15:00-15:00", breaks=[]).actual_minutes == 180


def test_a_break_inside_two_presences_at_once_comes_off_once():
    """07:30 to 12:00 is covered, and twice from 08:50 to 09:30: the Znüni lies in both."""

    assert day_of("07:30-09:30", "08:50-12:00").actual_minutes == 270 - 20
    # Both cover only a part of it, from 09:05 and from 09:10.
    assert day_of("09:05-10:00", "09:10-10:00").actual_minutes == 55 - 15


@pytest.mark.parametrize("spans", [("04:10-05:10",), ("12:00-13:00",), ("23:00-23:59", "18:00-18:01")])
def test_outside_the_pattern_counts_like_any_other_time(spans):
    assert day_of(*spans).actual_minutes == 60


def test_a_day_off_and_a_holiday_owe_nothing_and_all_of_it_is_plus():
    for facts in ({"hours": None}, {"non_working": [free()]}):
        assert day_of("08:00-10:00", **facts) == DayResult(MONDAY, 0, 100, 100)  # less the Znüni
        assert day_of(**facts) == DayResult(MONDAY, 0, 0, 0)


def test_an_open_presence_counts_up_to_now_and_after_midnight_nothing():
    spans = ("07:30-12:00", "13:00-")
    assert day_of(*spans, now=at("14:15")).actual_minutes == 250 + 75
    assert day_of(*spans, now=at("23:59")).actual_minutes == 250 + 659
    assert day_of(*spans, now=at("00:00", TUESDAY)).actual_minutes == 250


def test_minutes_after_midnight_belong_to_the_day_it_started():
    assert day_of(presences=[(at("22:00"), at("02:00", TUESDAY))]).actual_minutes == 240


def test_the_clock_changes_and_the_time_worked_does_not():
    """01:00 to 04:00 lasts two hours in March and four in October."""

    assert day_of("01:00-04:00", day=SPRING).actual_minutes == 120
    assert day_of("01:00-04:00", day=AUTUMN).actual_minutes == 240
    twice = [(at("02:10", AUTUMN), at("02:10", AUTUMN, fold=1))]
    assert day_of(day=AUTUMN, presences=twice).actual_minutes == 60


def test_a_whole_day_away_is_the_target_and_not_more():
    assert day_of(absences=[away()]) == DayResult(MONDAY, OWED, OWED, 0)
    # Present until 11:00, then ill for the whole day: the morning counts once.
    assert day_of("09:20-11:00", absences=[away()]).difference_minutes == 0
    # What was stamped beside the hours comes on top.
    assert day_of("18:00-19:00", absences=[away()]).difference_minutes == 60


@pytest.mark.parametrize(
    ("period", "minutes"),
    [
        ({"part": DayPart.MORNING}, 250),
        ({"part": DayPart.AFTERNOON}, 240),
        # The Znüni lies in it.
        ({"part": DayPart.HOURS, "starts_at": dt.time(8), "ends_at": dt.time(10)}, 100),
        # Midday is nobody's working time.
        ({"part": DayPart.HOURS, "starts_at": dt.time(12), "ends_at": dt.time(13)}, 0),
    ],
)
def test_part_of_a_day_away_gives_its_part(period, minutes):
    assert day_of(absences=[away(**period)]).actual_minutes == minutes


def test_an_absence_that_does_not_count_lets_the_balance_fall():
    assert day_of(absences=[away(counts=False)]) == DayResult(MONDAY, OWED, 0, -OWED)
    assert day_of("13:00-17:00", absences=[away(counts=False, part=DayPart.MORNING)]).actual_minutes == 240


def test_a_half_holiday_owes_half_and_ferien_give_no_more():
    afternoon = [free(DayPart.AFTERNOON)]
    assert day_of(non_working=afternoon, absences=[away()]) == DayResult(MONDAY, 245, 245, 0)
    # Away in the half that is free anyway: nothing of the day is covered.
    assert day_of(non_working=afternoon, absences=[away(part=DayPart.AFTERNOON)]).actual_minutes == 0


def test_betriebsferien_alone_free_nobody():
    closed = [free(kind=NonWorkingKind.COMPANY_HOLIDAYS)]
    assert day_of(non_working=closed).difference_minutes == -OWED
    assert day_of(non_working=closed, absences=[away()]).difference_minutes == 0


def test_who_does_not_stamp_works_as_in_the_pattern():
    assert day_of(stamps=False) == DayResult(MONDAY, OWED, OWED, 0)
    assert day_of("07:00-08:00", stamps=False).actual_minutes == OWED
    assert day_of(stamps=False, absences=[away()]).difference_minutes == 0
    assert day_of(stamps=False, absences=[away(counts=False, part=DayPart.AFTERNOON)]).difference_minutes == -240
    assert day_of(stamps=False, non_working=[free()]) == DayResult(MONDAY, 0, 0, 0)


def test_no_pattern_is_unknown_and_never_nothing():
    unknown = {"known": False, "stamps": False, "hours": None}
    assert day_of(**unknown) == DayResult(MONDAY, None, None, None)
    assert day_of("08:00-09:00", **unknown) == DayResult(MONDAY, None, 60, None)


def test_a_day_ahead_has_a_target_and_nothing_worked():
    for stamps in (True, False):
        ahead = day_of(stamps=stamps, absences=[away()], now=at("23:59", MONDAY - dt.timedelta(days=1)))
        assert ahead == DayResult(MONDAY, OWED, None, None)


def test_a_break_as_long_as_the_day_divides_by_nothing():
    whole = UnpaidBreak("x", frozenset({1}), dt.time(0), dt.time(23))
    assert day_of(breaks=[whole], absences=[away()]) == DayResult(MONDAY, 0, 0, 0)


def test_the_total_ends_with_yesterday_and_leaves_out_what_is_unknown():
    days = [MONDAY + dt.timedelta(days=n) for n in range(4)]
    results = [
        DayResult(days[0], 490, 500, 10), DayResult(days[1], None, 60, None),
        DayResult(days[2], 490, 0, -490), DayResult(days[3], 490, 120, -370),
    ]
    assert total_of(results, today=days[3]) == Total(980, 500, -480, days[2])
    assert total_of(results, today=MONDAY) == Total(0, 0, 0, None)
