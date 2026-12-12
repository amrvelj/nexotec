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
# The wall clock, and the application's own Swiss-day helpers that read it.
CLOCK_CALLS = frozenset({"now", "today", "utcnow", "swiss_today", "today_in_session_zone"})

# Import-time clock reads that hold no day: each with the reason it cannot go stale at midnight.
ALLOWED = {
    # A UTC instant for a parametrised fixture row; no test compares it with a day.
    ("tests/cross_context/test_reconciliation.py", '"signed_at": dt.datetime.now(dt.UTC)'),
}


def _is_clock_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None
    return name in CLOCK_CALLS


def _import_time_nodes(node: ast.AST):
    """Every node evaluated when the module is imported: the module's statements, class
    bodies, if/try/with blocks, decorators and default arguments — never a function body."""

    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            decorators = child.decorator_list if not isinstance(child, ast.Lambda) else []
            for part in (*decorators, *child.args.defaults, *child.args.kw_defaults):
                if part is not None:
                    yield part
                    yield from _import_time_nodes(part)
            continue
        yield child
        yield from _import_time_nodes(child)


def clock_reads_at_import(source: str) -> list[tuple[int, str]]:
    """``now()``/``today()``/``utcnow()`` calls evaluated at import: line and source line."""

    lines = source.splitlines()
    found = {node.lineno for node in _import_time_nodes(ast.parse(source)) if _is_clock_call(node)}
    return [(line, lines[line - 1].strip()) for line in sorted(found)]


def import_time_clock_lines(source: str) -> list[int]:
    return [line for line, _ in clock_reads_at_import(source)]


def test_no_test_module_reads_the_clock_at_import():
    offenders = [
        f"{path.relative_to(TESTS.parent)}:{line}"
        for path in sorted(TESTS.rglob("*.py"))
        for line, text in clock_reads_at_import(path.read_text(encoding="utf-8"))
        if not any(str(path.relative_to(TESTS.parent)) == where and snippet in text for where, snippet in ALLOWED)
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
    assert import_time_clock_lines(source) == [3]


def test_the_scan_finds_a_read_in_a_decorator_a_default_or_a_class_body():
    source = (
        "import datetime as dt\n"
        "import pytest\n"
        "@pytest.mark.parametrize('day', [dt.date.today()])\n"
        "def test_x(day, when=utcnow()):\n"
        "    pass\n"
        "class TestY:\n"
        "    DAY = dt.datetime.now().date()\n"
        "if True:\n"
        "    LATER = dt.datetime.now()\n"
        "pick = lambda d=dt.datetime.now().date(), *, e=utcnow(): d\n"
        "DAY = plate.swiss_today()\n"
    )
    assert import_time_clock_lines(source) == [3, 4, 7, 9, 10, 11]


def test_every_allowed_read_still_exists():
    for path, snippet in ALLOWED:
        reads = clock_reads_at_import((TESTS.parent / path).read_text(encoding="utf-8"))
        assert any(snippet in text for _, text in reads), (path, snippet)


def test_the_frozen_day_is_the_day_both_contexts_read(monkeypatch):
    """One second before midnight, on a day that is not today: the sales and
    vehicle clocks both answer the frozen day, whatever the wall clock says."""

    day = freeze_swiss_clock(monkeypatch)
    assert day == FROZEN_INSTANT.date() != dt.datetime.now(dt.UTC).date()
    assert invoice_handover.swiss_today() == day
    assert plate.swiss_today() == day
