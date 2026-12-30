"""What a person's pattern comes to (FR-Z-12; KAN-1872): the working time of each day and of the
week less the person's unpaid breaks, and the share of the Betrieb's full week.

The full week is the template marked «Vollzeit», measured with the same person's breaks, so the
same hours are always 100 %. Pure but for `person_measure`.

`target_minutes_on` is the target of one day of the calendar, less what is free of it (FR-Z-27;
KAN-1882).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction

from sqlalchemy.orm import Session

from app.core.person_day import DayPart
from app.platform.public import NonWorkingDay, NonWorkingKind, get_primary_location_id
from app.worktime.services.breaks import unpaid_breaks_at
from app.worktime.services.templates import full_week_template
from app.worktime.services.weeks import DayHours, UnpaidBreak, day_minutes, shown_minutes, week_minutes


@dataclass(frozen=True)
class Measure:
    """What a person's hours are measured with. `full_week` None: no template is marked
    «Vollzeit», or its breaks leave nothing of it."""

    breaks: Sequence[UnpaidBreak]
    full_week: Fraction | None


@dataclass(frozen=True)
class Target:
    # One per day of the pattern, in its order.
    day_minutes: list[int]
    # The average of a two-week rhythm.
    week_minutes: int
    # Whole percent, half a percent up.
    percent: int | None
    # The names of the breaks that take something off these days, each once.
    breaks_taken_off: list[str]


def person_measure(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> Measure:
    """The breaks that hold everywhere and those of the person's primary location; without one in
    this Betrieb only the former."""

    location_id = get_primary_location_id(db, dealership_id=dealership_id, user_id=user_id)
    breaks = unpaid_breaks_at(db, dealership_id=dealership_id, location_id=location_id)
    full = full_week_template(db, dealership_id=dealership_id)
    if full is None:
        return Measure(breaks, None)
    template, days = full
    return Measure(breaks, week_minutes(days, two_weeks=template.two_weeks, breaks=breaks) or None)


def target_of(days: Sequence[DayHours], *, two_weeks: bool, measure: Measure) -> Target:
    week = week_minutes(days, two_weeks=two_weeks, breaks=measure.breaks)
    taking = (
        rest.name
        for rest in measure.breaks
        if any(day_minutes(day, [rest]) < day_minutes(day, []) for day in days)
    )
    return Target(
        day_minutes=[day_minutes(day, measure.breaks) for day in days],
        week_minutes=shown_minutes(week),
        percent=int(week / measure.full_week * 100 + Fraction(1, 2)) if measure.full_week else None,
        breaks_taken_off=list(dict.fromkeys(taking)),
    )


def free_halves_of(entry: NonWorkingDay) -> frozenset[DayPart]:
    """Which halves of the day nobody has to work. Betriebsferien free nobody: each person's absence
    does, and who works through them keeps the day's target."""

    if entry.kind is NonWorkingKind.COMPANY_HOLIDAYS:
        return frozenset()
    if entry.part is DayPart.WHOLE:
        return frozenset({DayPart.MORNING, DayPart.AFTERNOON})
    return frozenset({entry.part})


def target_minutes_on(
    day_hours: DayHours | None, breaks: Sequence[UnpaidBreak], non_working: Sequence[NonWorkingDay]
) -> int:
    """The minutes a person owes on one day. `day_hours`: the pattern's hours of that day, None when it
    has none; `non_working`: the day's entries at the person's location. A public holiday and a free day
    take the target away, a half one exactly half of it, whatever the hours before and after midday are;
    half a minute goes down."""

    if day_hours is None:
        return 0
    free = frozenset[DayPart]().union(*(free_halves_of(entry) for entry in non_working))
    return day_minutes(day_hours, breaks) * (2 - len(free)) // 2
