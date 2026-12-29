"""One working weekday, the same on a pattern and on a template: one or two intervals of local
wall-clock time (Europe/Zurich). `week` is 1, or 2 for the second week of a two-week pattern;
`weekday` is ISO (1 = Monday … 7 = Sunday). A day off has no row."""

import datetime as dt

from sqlalchemy import CheckConstraint, SmallInteger, Time
from sqlalchemy.orm import Mapped, mapped_column


class DayHoursMixin:
    week: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    weekday: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    starts_at: Mapped[dt.time] = mapped_column(Time, nullable=False)
    ends_at: Mapped[dt.time] = mapped_column(Time, nullable=False)
    second_starts_at: Mapped[dt.time | None] = mapped_column(Time, nullable=True)
    second_ends_at: Mapped[dt.time | None] = mapped_column(Time, nullable=True)


def day_hours_checks(table: str) -> tuple[CheckConstraint, ...]:
    """The two intervals are in order and never touch; a second one has both its ends."""

    return (
        CheckConstraint("week IN (1, 2)", name=f"ck_{table}_week"),
        CheckConstraint("weekday BETWEEN 1 AND 7", name=f"ck_{table}_weekday"),
        CheckConstraint("starts_at < ends_at", name=f"ck_{table}_interval"),
        CheckConstraint(
            "(second_starts_at IS NULL AND second_ends_at IS NULL) OR "
            "(second_starts_at IS NOT NULL AND second_ends_at IS NOT NULL "
            "AND ends_at < second_starts_at AND second_starts_at < second_ends_at)",
            name=f"ck_{table}_second_interval",
        ),
    )
