"""The time a presence is written with, asked here and nowhere else in worktime's presence services,
so a test sets one clock."""

import datetime as dt

from app.core.base import utcnow
from app.core.relative_dates import day_in_session_zone


def now() -> dt.datetime:
    return utcnow()


def today() -> dt.date:
    """The local day (Europe/Zurich)."""

    return day_in_session_zone(now())


def to_the_minute(at: dt.datetime) -> dt.datetime:
    """The minute the clock on the wall shows: 07:28:45 is 07:28. Every start and every end is cut alike,
    so a duration is always the difference of the times shown."""

    return at.astimezone(dt.UTC).replace(second=0, microsecond=0)
