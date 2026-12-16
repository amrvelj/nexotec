"""Check 313 of Finance build slice 1 (ADR-336 (17); FIN1-01, KAN-1183): no file of `finance`
reads the system clock directly — only `app/finance/ledger/clock.py`, the one clock the tests set.

Read as a reading of the clock: `datetime.now`/`utcnow`/`today`, `date.today`, `time.time` (and
its `_ns`), `app.core.base.utcnow`, and the database's own (`func.now`, `current_timestamp`,
`current_date`, `localtimestamp`, `clock_timestamp`, `statement_timestamp`,
`transaction_timestamp`). What it cannot see: a clock reached through another context's function
— that context's time, not Finance's reading of the system clock.
"""

import ast
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_FINANCE = _REPO_ROOT / "app" / "finance"
_THE_CLOCK = _FINANCE / "ledger" / "clock.py"

_CLOCK_ATTRIBUTES = {
    "now", "utcnow", "today", "time", "time_ns", "current_timestamp", "current_date", "localtimestamp",
    "clock_timestamp", "statement_timestamp", "transaction_timestamp",
}
_CLOCK_NAMES = {"utcnow"}  # app.core.base.utcnow, imported by name


def clock_readings(root: Path, allowed: Path | None) -> list[str]:
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        if allowed is not None and path == allowed:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            where = f"{path.relative_to(root)}:{getattr(node, 'lineno', 0)}"
            if isinstance(node, ast.Attribute) and node.attr in _CLOCK_ATTRIBUTES:
                found.append(f"{where} .{node.attr}")
            elif isinstance(node, ast.Name) and node.id in _CLOCK_NAMES:
                found.append(f"{where} {node.id}")
            elif isinstance(node, ast.ImportFrom) and any(alias.name in _CLOCK_NAMES for alias in node.names):
                found.append(f"{where} import {node.module}")
    return found


def test_no_finance_file_reads_the_system_clock():
    assert _THE_CLOCK.is_file()
    assert clock_readings(_FINANCE, allowed=_THE_CLOCK) == [], "read the time from app.finance.ledger.clock"


def test_the_guard_sees_every_way_of_reading_the_clock(tmp_path):
    (tmp_path / "a.py").write_text(
        "import datetime as dt, time\n"
        "from sqlalchemy import func\n"
        "from app.core.base import utcnow\n"
        "a = dt.datetime.now(dt.UTC)\n"
        "b = dt.date.today()\n"
        "c = time.time()\n"
        "d = func.now()\n"
        "e = utcnow()\n"
    )
    found = clock_readings(tmp_path, allowed=None)
    assert [line.split(" ", 1)[1] for line in found] == [
        "import app.core.base", ".now", ".today", ".time", ".now", "utcnow",
    ]
