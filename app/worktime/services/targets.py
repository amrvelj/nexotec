"""What a person's pattern comes to (FR-Z-12; KAN-1872): the working time of each day and of the
week less the person's unpaid breaks, and the share of the Betrieb's full week.

The full week is the template marked «Vollzeit», measured with the same person's breaks, so the
same hours are always 100 %. Pure but for `person_measure`.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction

from sqlalchemy.orm import Session

from app.platform.public import get_primary_location_id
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
