"""What one day of a person comes to: owed, worked, and the difference (FR-Z-04, FR-Z-27; KAN-1876). Pure:
no database, no clock. The one place that adds minutes up; `days.py` loads what it needs.

- **Owed** is `targets.target_minutes_on`: the pattern's hours without the unpaid breaks, nothing on a
  public holiday or free day, half on a half one.
- **Stamped** time is what the presences cover less the day's unpaid breaks, as far as the person was present
  during them (`_stamped`): coming at 09:10 takes ten minutes of a break to 09:20 off, stamping out for it
  nothing more, and two breaks at once count once. A paid break takes nothing. They are the breaks as they
  stand now.
- **Worked**, of somebody who stamps, is that stamped time plus what an absence that counts as working time
  gives: of the working hours without the breaks, the share that lies in such an absence and in no
  presence, measured on what is owed. So a minute counts once, and a whole day of «Krankheit» is exactly the
  day's target. An absence that does not count («Kompensation») gives nothing, and the difference falls.
- **Worked**, of somebody who does not stamp, is the pattern: what is owed, less such an absence. Their
  presences, if the pattern said otherwise before, count nothing.
- A presence without an end counts up to now on its own day and nothing afterwards: «Gehen fehlt».
- A presence belongs to the day it started on, the minutes after midnight included.
- A day ahead has nothing worked yet, and one without a pattern in force owes nothing anybody knows of:
  None, never 0.
"""

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction

from app.core.person_day import DayPart, Interval, Period, halves, instants, span_on
from app.core.relative_dates import day_in_session_zone
from app.platform.public import NonWorkingDay
from app.worktime.services.intervals import Span, intersect, minutes, subtract
from app.worktime.services.person_hours import intervals_of
from app.worktime.services.targets import free_halves_of, target_minutes_on
from app.worktime.services.weeks import DayHours, UnpaidBreak, shown_minutes


@dataclass(frozen=True)
class DayAbsence:
    """An approved absence that covers the day."""

    period: Period
    counts_as_working_time: bool


@dataclass(frozen=True)
class DayFacts:
    day: dt.date
    # Whether a pattern is in force. Without one the hours are unknown.
    known: bool
    stamps: bool
    # None: a day off.
    hours: DayHours | None
    # The person's unpaid breaks, of any weekday.
    breaks: Sequence[UnpaidBreak] = ()
    non_working: Sequence[NonWorkingDay] = ()
    # From start to end, None while there is no end.
    presences: Sequence[tuple[dt.datetime, dt.datetime | None]] = ()
    absences: Sequence[DayAbsence] = ()


@dataclass(frozen=True)
class DayResult:
    day: dt.date
    # None: no pattern is in force.
    target_minutes: int | None
    # None: the day is ahead, or neither a pattern nor a presence says anything.
    actual_minutes: int | None
    # None as soon as one of the two is.
    difference_minutes: int | None


@dataclass(frozen=True)
class Total:
    target_minutes: int
    actual_minutes: int
    difference_minutes: int
    # The last day counted; None: none was.
    through_day: dt.date | None


def is_end_missing(day: dt.date, ended_at: dt.datetime | None, *, today: dt.date) -> bool:
    """«Gehen fehlt»: a presence of an earlier day that is still open."""

    return ended_at is None and day < today


def _rests(facts: DayFacts) -> list[Span]:
    """The unpaid breaks of the day."""

    weekday = facts.day.isoweekday()
    return instants(facts.day, [(rest.starts_at, rest.ends_at) for rest in facts.breaks if weekday in rest.weekdays])


def _stamped(facts: DayFacts, *, now: dt.datetime) -> list[Span]:
    """What the presences cover without the unpaid breaks. The one place that takes breaks off stamped time:
    one the person did not take (KAN-1878) is left out here and stays in `owed`."""

    today = day_in_session_zone(now)
    present = [
        (start, end if end is not None else max(now, start))
        for start, end in facts.presences
        if not is_end_missing(facts.day, end, today=today)
    ]
    return subtract(present, _rests(facts))


def _working(facts: DayFacts) -> tuple[list[Interval], list[Interval]]:
    """The pattern's hours of the day, and what of them is left on a day that is free for half."""

    hours = intervals_of(facts.hours)
    free = frozenset[DayPart]().union(*(free_halves_of(entry) for entry in facts.non_working))
    if not hours or not free:
        return hours, hours
    morning, afternoon = halves(hours)
    return hours, [
        *(morning if DayPart.MORNING not in free else []),
        *(afternoon if DayPart.AFTERNOON not in free else []),
    ]


def work_out(facts: DayFacts, *, now: dt.datetime) -> DayResult:
    present = _stamped(facts, now=now)
    if not facts.known:
        return DayResult(facts.day, None, minutes(present) if present else None, None)
    target = target_minutes_on(facts.hours, facts.breaks, facts.non_working)
    if facts.day > day_in_session_zone(now):
        return DayResult(facts.day, target, None, None)

    hours, left = _working(facts)
    owed = subtract(instants(facts.day, left), _rests(facts))

    def away(*, counting: bool) -> list[Span]:
        return [
            span
            for absence in facts.absences
            if absence.counts_as_working_time is counting
            for span in instants(facts.day, span_on(absence.period, facts.day, hours))
        ]

    def share(spans: Sequence[Span]) -> int:
        """`spans`, a part of `owed`, on the scale of the target."""

        whole = minutes(owed)
        return shown_minutes(Fraction(target * minutes(spans), whole)) if whole else 0

    if facts.stamps:
        actual = minutes(present) + share(subtract(intersect(owed, away(counting=True)), present))
    else:
        actual = share(subtract(owed, away(counting=False)))
    return DayResult(facts.day, target, actual, actual - target)


def total_of(results: Sequence[DayResult], *, today: dt.date) -> Total:
    """Of the days that are over and whose target is known; today is still running."""

    over = [result for result in results if result.day < today and result.target_minutes is not None]
    target = sum(result.target_minutes or 0 for result in over)
    actual = sum(result.actual_minutes or 0 for result in over)
    return Total(target, actual, actual - target, max((result.day for result in over), default=None))
