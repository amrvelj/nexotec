"""KAN-1139 — no test keeps a day or a time taken from the wall clock at import.

``TODAY = dt.datetime.now(ZoneInfo("Europe/Zurich")).date()`` at module level
is read once, when pytest collects the module. A run that crosses midnight in
Zurich then compares the application's new day with the old one: three
plate-handover tests failed that way in a scheduled run (2026-12-11).

A test reads the day when it runs, or pins the application's clock with
``tests/swiss_day_support.py``.
"""

import ast
import datetime as dt
from pathlib import Path

from app.sales.services import invoice_handover
from app.vehicle.services import plate
from tests.swiss_day_support import FROZEN_INSTANT, freeze_swiss_clock

TESTS = Path(__file__).resolve().parent
CLOCK_CALLS = frozenset({"now", "today", "utcnow"})


def _reads_the_clock(node: ast.AST) -> bool:
    return any(
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr in CLOCK_CALLS
        for call in ast.walk(node)
    )


def module_level_clock_reads(source: str) -> list[int]:
    """Line numbers of module-level statements that call ``now()``/``today()``."""

    tree = ast.parse(source)
    return [
        stmt.lineno
        for stmt in tree.body
        if isinstance(stmt, ast.Assign | ast.AnnAssign | ast.AugAssign | ast.Expr) and _reads_the_clock(stmt)
    ]


def test_no_test_module_reads_the_clock_at_import():
    offenders = [
        f"{path.relative_to(TESTS.parent)}:{line}"
        for path in sorted(TESTS.rglob("*.py"))
        for line in module_level_clock_reads(path.read_text(encoding="utf-8"))
    ]
    assert not offenders, (
        "a day taken from the wall clock at import goes stale when the run crosses midnight "
        f"(KAN-1139); read it inside the test or use tests/swiss_day_support.py: {offenders}"
    )


def test_the_scan_finds_the_pattern_that_failed():
    source = (
        "import datetime as dt\n"
        "from zoneinfo import ZoneInfo\n"
        "TODAY = dt.datetime.now(ZoneInfo('Europe/Zurich')).date()\n"
        "def test_x():\n"
        "    today = dt.date.today()\n"
    )
    assert module_level_clock_reads(source) == [3]


def test_the_frozen_day_is_the_day_both_contexts_read(monkeypatch):
    """One second before midnight, on a day that is not today: the sales and
    vehicle clocks both answer the frozen day, whatever the wall clock says."""

    day = freeze_swiss_clock(monkeypatch)
    assert day == FROZEN_INSTANT.date() != dt.date.today()
    assert invoice_handover.swiss_today() == day
    assert plate.swiss_today() == day
