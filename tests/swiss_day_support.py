"""KAN-1139 — the Swiss day a test compares with is the day the application
reads, held still for the whole test.

A module-level ``TODAY = dt.datetime.now(ZoneInfo("Europe/Zurich")).date()``
is taken once, at import. A run that crosses midnight in Zurich then compares
the application's new day with the old one, and the test fails for a reason
that has nothing to do with the change under test.

``frozen_swiss_day`` instead pins the two wall clocks the day is read from
(``app.sales.services.invoice_handover._clock`` and
``app.vehicle.services.plate._clock``) to one instant and hands the test that
instant's Swiss date. By default the instant is one second before midnight in
Zurich on a day that is not today: any read that bypasses the seam sees
another day and fails the test, and nothing moves while the test runs.
"""

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from app.core.config import get_settings

# One second before midnight in Zurich — the moment the bug lived at — on a
# fixed day far from the wall clock's.
FROZEN_INSTANT = dt.datetime(2031, 3, 29, 23, 59, 59, tzinfo=ZoneInfo("Europe/Zurich"))

CLOCK_SEAMS = (
    "app.sales.services.invoice_handover._clock",
    "app.vehicle.services.plate._clock",
)


def freeze_swiss_clock(monkeypatch: pytest.MonkeyPatch, instant: dt.datetime = FROZEN_INSTANT) -> dt.date:
    """Pin every clock seam to ``instant``; return its day in the session zone."""

    frozen = instant.astimezone(dt.UTC)
    for target in CLOCK_SEAMS:
        monkeypatch.setattr(target, lambda: frozen)
    return instant.astimezone(ZoneInfo(get_settings().session_timezone)).date()


@pytest.fixture()
def frozen_swiss_day(monkeypatch: pytest.MonkeyPatch) -> dt.date:
    return freeze_swiss_clock(monkeypatch)
