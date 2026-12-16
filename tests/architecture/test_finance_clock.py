"""Check 313 of Finance build slice 1 (ADR-336 (17); FIN1-01, KAN-1183): no file of `finance`
reads the system clock directly — only `app/finance/ledger/clock.py`, the one clock the tests set.

Read as a reading of the clock: `<datetime|date>.now/utcnow/today` (however the module is
imported: `datetime.datetime.now`, `dt.date.today`), `time.time`/`time_ns` and `from time import
time`, `app.core.base.utcnow` and any import from `app.core.relative_dates` (it reads the system
clock in the session zone, not the Swiss day), `func.now()` and its kin, and a SQL text naming
`now()` or `current_timestamp` and its kin. Calls on Finance's own `clock` (`clock.today()`) and a
`dt.time(8, 0)` are not readings. What it cannot see: a clock reached through another context's
function — that context's time, not Finance's reading of the system clock.
"""

import ast
import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_FINANCE = _REPO_ROOT / "app" / "finance"
_THE_CLOCK = _FINANCE / "ledger" / "clock.py"

_DATE_CLASSES = {"datetime", "date"}
_DATE_READINGS = {"now", "utcnow", "today"}
_TIME_READINGS = {"time", "time_ns"}
_SQL_READINGS = {
    "now", "current_timestamp", "current_date", "current_time", "localtimestamp", "localtime", "clock_timestamp",
    "statement_timestamp", "transaction_timestamp",
}
_SQL_TEXT = re.compile(r"\b(?:" + "|".join(sorted(_SQL_READINGS)) + r")\b(?:\s*\()?", re.IGNORECASE)
_SQL_HINT = re.compile(r"\b(?:select|insert|update|delete|default|where|values)\b|\w+\(\)", re.IGNORECASE)
_CLOCK_MODULES = {"app.core.relative_dates"}


def _last_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _reading(node: ast.AST) -> str | None:
    if isinstance(node, ast.Attribute):
        receiver = _last_name(node.value)
        if node.attr in _DATE_READINGS and receiver in _DATE_CLASSES:
            return f"{receiver}.{node.attr}"
        if node.attr in _TIME_READINGS and isinstance(node.value, ast.Name) and node.value.id == "time":
            return f"time.{node.attr}"
        if node.attr.lower() in _SQL_READINGS and receiver == "func":
            return f"func.{node.attr}"
    if isinstance(node, ast.ImportFrom):
        module = node.module or ""
        names = {alias.name for alias in node.names}
        if module in _CLOCK_MODULES:
            return f"import {module}"
        if module == "app.core.base" and "utcnow" in names:
            return "import utcnow"
        if module == "time" and names & _TIME_READINGS:
            return "import time.time"
    if isinstance(node, ast.Import) and any(alias.name in _CLOCK_MODULES for alias in node.names):
        return "import relative_dates"
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        text = node.value
        if _SQL_HINT.search(text) and (match := _SQL_TEXT.search(text)) and (
            match.group(0).endswith("(") or "current_" in match.group(0).lower() or "localtime" in match.group(0).lower()
        ):
            return f"SQL {match.group(0).strip()}"
    return None


def clock_readings(root: Path, allowed: Path | None) -> list[str]:
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        if allowed is not None and path == allowed:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (what := _reading(node)) is not None:
                found.append(f"{path.relative_to(root)}:{getattr(node, 'lineno', 0)} {what}")
    return sorted(found, key=lambda line: (line.split(":")[0], int(line.split(":")[1].split(" ")[0])))


def test_no_finance_file_reads_the_system_clock():
    assert _THE_CLOCK.is_file()
    assert clock_readings(_FINANCE, allowed=_THE_CLOCK) == [], "read the time from app.finance.ledger.clock"


def test_the_guard_sees_the_ways_of_reading_the_clock(tmp_path):
    (tmp_path / "a.py").write_text(
        "import datetime as dt, time\n"
        "import datetime\n"
        "from time import time as now_seconds\n"
        "from sqlalchemy import func, text\n"
        "from app.core.base import utcnow\n"
        "from app.core.relative_dates import today_in_session_zone\n"
        "a = dt.datetime.now(dt.UTC)\n"
        "b = dt.date.today()\n"
        "c = time.time()\n"
        "d = func.now()\n"
        "e = datetime.datetime.utcnow()\n"
        "f = text('SELECT now()')\n"
        "g = text('UPDATE x SET at = CURRENT_TIMESTAMP')\n"
    )
    found = [line.split(" ", 1)[1] for line in clock_readings(tmp_path, allowed=None)]
    assert found == [
        "import time.time", "import utcnow", "import app.core.relative_dates", "datetime.now", "date.today",
        "time.time", "func.now", "datetime.utcnow", "SQL now(", "SQL CURRENT_TIMESTAMP",
    ]


def test_the_guard_lets_finances_own_clock_and_plain_values_through(tmp_path):
    (tmp_path / "b.py").write_text(
        "import datetime as dt\n"
        "from app.finance.ledger import clock\n"
        "a = clock.today()\n"
        "b = clock.now()\n"
        "c = dt.time(8, 0)\n"
        "d = 'Rechnung von heute'\n"
        "e = 'now and then'\n"
    )
    assert clock_readings(tmp_path, allowed=None) == []
