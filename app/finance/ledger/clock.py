"""The one clock of Finance (ADR-336 (17); check 313 of Finance build slice 1; FIN1-01, KAN-1183).

Finance reads the time here and nowhere else: no other file of `app/finance` reads the system
clock (`tests/architecture/test_finance_clock.py`). The tests set it (`set_clock`), so a date in
the books — the invoice date, the year of a number, the month of a booking — is decided by the
test, never by the hour it runs at. Every «today» of Finance is the day in Europe/Zurich, the
Betrieb's day, whatever the server's zone.
"""

import datetime as dt
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from zoneinfo import ZoneInfo

from app.core.base import utcnow

SWISS_ZONE = ZoneInfo("Europe/Zurich")

_source: Callable[[], dt.datetime] = utcnow


def now() -> dt.datetime:
    """The moment, aware, in UTC."""

    moment = _source()
    if moment.tzinfo is None:
        raise ValueError("Finance's clock returns an aware moment")
    return moment.astimezone(dt.UTC)


def today() -> dt.date:
    """The Swiss day of `now()` — Finance's «today»."""

    return now().astimezone(SWISS_ZONE).date()


@contextmanager
def set_clock(moment: dt.datetime | Callable[[], dt.datetime]) -> Iterator[None]:
    """Sets Finance's clock for the block: a fixed aware moment, or a function returning one
    (a test that lets time pass). The clock it replaced comes back after the block."""

    global _source
    if isinstance(moment, dt.datetime):
        if moment.tzinfo is None:
            raise ValueError("set Finance's clock to an aware moment")
        fixed = moment
        source: Callable[[], dt.datetime] = lambda: fixed
    else:
        source = moment
    previous, _source = _source, source
    try:
        yield
    finally:
        _source = previous
