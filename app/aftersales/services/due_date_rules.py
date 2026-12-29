"""The due list's calendar rules (KAN-1529, AS11-01; build slice 11, sections 3.1 and 6; ADR-516).

Pure functions: no session, no clock. «Now» is handed in as a value (the slice's checks run on
Monday 11.01.2027 08:00 Zurich); the API reads the clock once, at its edge.

- `add_months`: a day plus whole months, clamped to the end of the month (check 1208:
  31.08.2026 + 6 = 28.02.2027; 31.01.2028 + 1 = 29.02.2028; 29.02.2028 + 12 = 28.02.2029).
- `propose`: what a new due date of a kind is proposed with when nothing was typed — the day plus
  the kind's months, the car's last mileage at this Betrieb plus the kind's kilometres (check 1210:
  «Klimaservice», 24 months, on 11.01.2027 proposes 11.01.2029).
"""

from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass


def add_months(day: dt.date, months: int) -> dt.date:
    """`day` plus `months` calendar months; a day the target month lacks becomes its last day."""

    if months < 0:
        raise ValueError("months is not negative")
    index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    return dt.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


@dataclass(frozen=True)
class Proposal:
    due_on: dt.date | None
    due_mileage: int | None

    @property
    def empty(self) -> bool:
        return self.due_on is None and self.due_mileage is None


def propose(
    *, today: dt.date, months: int | None, kilometres: int | None, last_mileage: int | None
) -> Proposal:
    """The date and mileage a kind proposes on `today`. Kilometres propose a mileage only from a
    reading this Betrieb took (3.5: only its own arrival readings); without one, none."""

    return Proposal(
        due_on=add_months(today, months) if months else None,
        due_mileage=last_mileage + kilometres if kilometres and last_mileage is not None else None,
    )
