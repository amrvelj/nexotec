"""KAN-1873: the arithmetic worktime and planning share (`app/core/person_day.py`). Marco works
07:30-12:00 and 13:00-17:00 unless a test says otherwise; both clock changes of 2027 are checked."""

import datetime as dt

import pytest

from app.core.person_day import (
    END_OF_DAY,
    START_OF_DAY,
    DayPart,
    Period,
    days_of,
    halves,
    instants,
    minutes,
    periods_overlap,
    span_on,
    subtract,
    weekday_mask,
)

THURSDAY = dt.date(2027, 5, 6)
FRIDAY = dt.date(2027, 5, 7)
SPRING = dt.date(2027, 3, 28)
AUTUMN = dt.date(2027, 10, 31)
MON, WED, THU = 1, 4, 8
WHOLE_DAY = (START_OF_DAY, END_OF_DAY)


def at(text):
    return END_OF_DAY if text == "24:00" else dt.time.fromisoformat(text)


def spans(*texts):
    return [tuple(at(end) for end in text.split("-")) for text in texts]


HOURS = spans("07:30-12:00", "13:00-17:00")


def period(first=THURSDAY, last=None, **fields):
    return Period(first_day=first, last_day=last or first, **fields)


def hours(text, first=THURSDAY, last=None, **fields):
    [(start, end)] = spans(text)
    return period(first, last, part=DayPart.HOURS, starts_at=start, ends_at=end, **fields)


# --- the days ------------------------------------------------------------------------------------


def test_a_period_covers_its_first_and_last_day_within_what_is_asked():
    found = period(THURSDAY, dt.date(2027, 5, 9))
    assert days_of(found, dt.date(2027, 1, 1), dt.date(2027, 12, 31)) == [
        THURSDAY, FRIDAY, dt.date(2027, 5, 8), dt.date(2027, 5, 9)
    ]
    assert days_of(found, FRIDAY, FRIDAY) == [FRIDAY]
    assert days_of(found, dt.date(2027, 5, 10), dt.date(2027, 5, 20)) == []
    assert days_of(found, dt.date(2027, 4, 1), dt.date(2027, 5, 5)) == []


def test_a_series_covers_its_weekdays_but_the_days_left_out():
    school = period(
        dt.date(2027, 3, 22), dt.date(2027, 4, 11), weekdays=MON | WED,
        excluded_days=frozenset({dt.date(2027, 3, 29)}),
    )
    # Over the clock change on Sunday 28 March.
    assert days_of(school, school.first_day, school.last_day) == [
        dt.date(2027, 3, 22), dt.date(2027, 3, 24), dt.date(2027, 3, 31), dt.date(2027, 4, 5), dt.date(2027, 4, 7)
    ]
    sundays = period(SPRING, SPRING, weekdays=64)
    assert days_of(sundays, SPRING, SPRING) == [SPRING]


@pytest.mark.parametrize(
    "fields",
    [
        {"first_day": FRIDAY, "last_day": THURSDAY},
        {"weekdays": 0},
        {"weekdays": 128},
        {"last_day": FRIDAY, "part": DayPart.MORNING},
        {"last_day": FRIDAY, "part": DayPart.HOURS, "starts_at": at("08:00"), "ends_at": at("10:00")},
        {"part": DayPart.HOURS},
        {"part": DayPart.HOURS, "starts_at": at("08:00")},
        {"part": DayPart.HOURS, "starts_at": at("10:00"), "ends_at": at("10:00")},
        {"starts_at": at("08:00"), "ends_at": at("10:00")},
        {"part": DayPart.AFTERNOON, "ends_at": at("10:00")},
    ],
)
def test_a_shape_that_cannot_be_is_refused(fields):
    with pytest.raises(ValueError):
        Period(**{"first_day": THURSDAY, "last_day": THURSDAY, **fields})


def test_a_series_may_take_a_part_of_each_day():
    assert period(THURSDAY, dt.date(2027, 6, 30), weekdays=THU, part=DayPart.MORNING).covers(THURSDAY)


# --- the halves ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("working", "morning", "afternoon"),
    [
        (["07:30-12:00", "13:00-17:00"], ["07:30-12:00"], ["13:00-17:00"]),
        # The two intervals decide, not noon.
        (["06:00-10:00", "10:30-14:30"], ["06:00-10:00"], ["10:30-14:30"]),
        (["07:00-16:00"], ["07:00-12:00"], ["12:00-16:00"]),
        # 12:00 is not inside: the middle, to the minute.
        (["13:00-17:00"], ["13:00-15:00"], ["15:00-17:00"]),
        (["08:00-12:00"], ["08:00-10:00"], ["10:00-12:00"]),
        (["12:00-17:15"], ["12:00-14:37"], ["14:37-17:15"]),
        (["18:00-24:00"], ["18:00-21:00"], ["21:00-24:00"]),
        ([], ["00:00-12:00"], ["12:00-24:00"]),
    ],
)
def test_the_halves_follow_the_working_hours(working, morning, afternoon):
    assert halves(spans(*working)) == (spans(*morning), spans(*afternoon))


# --- what a period takes of a day ----------------------------------------------------------------


def test_a_period_takes_its_part_of_a_day_it_covers():
    assert span_on(period(), THURSDAY, HOURS) == [WHOLE_DAY]
    assert span_on(period(part=DayPart.MORNING), THURSDAY, HOURS) == HOURS[:1]
    assert span_on(period(part=DayPart.AFTERNOON), THURSDAY, HOURS) == HOURS[1:]
    assert span_on(hours("10:00-11:30"), THURSDAY, HOURS) == spans("10:00-11:30")
    assert span_on(period(), FRIDAY, HOURS) == []
    left_out = period(THURSDAY, FRIDAY, excluded_days=frozenset({FRIDAY}))
    assert span_on(left_out, FRIDAY, HOURS) == []


# --- minutes -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("taken", "left", "count"),
    [
        ([], ["07:30-12:00", "13:00-17:00"], 510),
        (["09:00-09:20"], ["07:30-09:00", "09:20-12:00", "13:00-17:00"], 490),
        # A break inside an absence goes once, and so do two that overlap.
        (["09:00-09:20", "07:30-12:00"], ["13:00-17:00"], 240),
        (["08:00-09:00", "08:30-10:00", "10:00-11:00"], ["07:30-08:00", "11:00-12:00", "13:00-17:00"], 330),
        # Over the midday gap, and wholly in it.
        (["11:00-14:00"], ["07:30-11:00", "14:00-17:00"], 390),
        (["12:00-13:00"], ["07:30-12:00", "13:00-17:00"], 510),
        (["00:00-24:00"], [], 0),
    ],
)
def test_what_is_left_of_the_hours(taken, left, count):
    found = subtract(HOURS, spans(*taken))
    assert found == spans(*left)
    assert minutes(found) == count


def test_a_whole_day_is_1440_minutes_and_an_overlap_counts_once():
    assert minutes([WHOLE_DAY]) == 1440
    assert minutes(spans("08:00-10:00", "09:00-11:00")) == 180
    assert subtract([WHOLE_DAY], spans("00:00-23:00")) == spans("23:00-24:00")


# --- two periods ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "day"),
    [
        (period(THURSDAY, FRIDAY), period(FRIDAY, dt.date(2027, 5, 10)), FRIDAY),
        (period(), period(FRIDAY), None),
        (period(part=DayPart.MORNING), period(part=DayPart.AFTERNOON), None),
        (period(part=DayPart.MORNING), period(), THURSDAY),
        (period(part=DayPart.MORNING), hours("11:59-13:00"), THURSDAY),
        # 12:00-13:00 belongs to neither half of these hours.
        (period(part=DayPart.MORNING), hours("12:00-13:00"), None),
        (hours("08:00-10:00"), hours("10:00-11:00"), None),
        (hours("08:00-10:00"), hours("09:00-09:30"), THURSDAY),
        # The first day of a series that is hit, a day left out passed over.
        (
            period(dt.date(2027, 4, 1), dt.date(2027, 6, 30), weekdays=THU, excluded_days=frozenset({THURSDAY})),
            period(dt.date(2027, 5, 3), dt.date(2027, 5, 31)),
            dt.date(2027, 5, 13),
        ),
    ],
)
def test_the_first_day_two_periods_share(a, b, day):
    assert periods_overlap(a, b, lambda _: HOURS) == day
    assert periods_overlap(b, a, lambda _: HOURS) == day


def test_the_halves_of_an_overlap_follow_the_hours_of_each_day():
    morning = period(THURSDAY, dt.date(2027, 5, 13), weekdays=THU, part=DayPart.MORNING)
    late = hours("13:00-14:00", THURSDAY, dt.date(2027, 5, 13), weekdays=THU)
    working = {THURSDAY: HOURS, dt.date(2027, 5, 13): spans("13:00-17:00")}
    assert periods_overlap(morning, late, working.__getitem__) == dt.date(2027, 5, 13)


# --- the clock changes ---------------------------------------------------------------------------


def _utc(day, text):
    return dt.datetime.combine(day, dt.time.fromisoformat(text), tzinfo=dt.UTC)


@pytest.mark.parametrize(
    ("day", "start", "end", "length"),
    [
        (SPRING, _utc(dt.date(2027, 3, 27), "23:00"), _utc(SPRING, "22:00"), 23),
        (AUTUMN, _utc(dt.date(2027, 10, 30), "22:00"), _utc(AUTUMN, "23:00"), 25),
        (THURSDAY, _utc(dt.date(2027, 5, 5), "22:00"), _utc(THURSDAY, "22:00"), 24),
    ],
)
def test_a_whole_day_ends_at_the_next_midnight_also_when_the_clocks_change(day, start, end, length):
    assert instants(day, [WHOLE_DAY]) == [(start, end)]
    assert end - start == dt.timedelta(hours=length)
    # By the wall clock it stays a day, and the halves stay where they are.
    assert minutes(span_on(period(day), day, HOURS)) == 1440
    assert minutes(subtract(HOURS, span_on(period(day, part=DayPart.MORNING), day, HOURS))) == 240


def test_the_same_hours_are_other_instants_after_a_clock_change():
    day = dt.timedelta(days=1)
    for changes, before, after in ((SPRING, "06:30", "05:30"), (AUTUMN, "05:30", "06:30")):
        assert instants(changes - day, HOURS)[0][0] == _utc(changes - day, before)
        assert instants(changes, HOURS)[0][0] == _utc(changes, after)


def test_what_the_clock_change_swallows_is_no_interval():
    assert instants(SPRING, spans("02:00-03:00", "07:30-12:00")) == [(_utc(SPRING, "05:30"), _utc(SPRING, "10:00"))]
    assert instants(AUTUMN, spans("02:00-03:00")) == [(_utc(AUTUMN, "00:00"), _utc(AUTUMN, "02:00"))]


def test_weekdays_become_the_mask_a_period_reads():
    assert (weekday_mask([1]), weekday_mask([7, 1]), weekday_mask(range(1, 8))) == (1, 65, 127)
    series = Period(THURSDAY, THURSDAY + dt.timedelta(days=13), weekday_mask([5]))
    assert days_of(series, series.first_day, series.last_day) == [FRIDAY, FRIDAY + dt.timedelta(days=7)]


@pytest.mark.parametrize("wrong", [[], [0], [8], [1, 1]])
def test_what_names_no_weekday_or_one_twice_is_refused(wrong):
    with pytest.raises(ValueError):
        weekday_mask(wrong)
