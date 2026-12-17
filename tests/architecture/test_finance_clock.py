"""Check 313 of Finance build slice 1 (ADR-336 (17); FIN1-01, KAN-1183; KAN-1219): no file of
`finance` reads the system or database clock directly — only `app/finance/ledger/clock.py`, the one
clock the tests set. «A file of finance» is every Python file under `app/finance` and under
`alembic/versions/finance` (a migration's `server_default` is how a database-clock default would reach
a table of the books).

Names are resolved to what the file's imports bind before they are matched (`import datetime as dt`,
`from datetime import date as D`, `from sqlalchemy import func as f`, `from app.core import base`,
relative imports, and a name assigned from an imported one: `D = datetime.date`). Read as a reading
of the clock: `<datetime|date>.now/utcnow/today`, `time.time`/`time_ns`, `app.core.base.utcnow`,
SQLAlchemy's `func.now()` and its kin, any import from `app.core.relative_dates` (it reads the system
clock in the session zone, not the Swiss day), a `*` import from a module that holds a clock, and a
string naming `now(` or a bare SQL clock keyword (`CURRENT_TIMESTAMP`, `current_date`,
`localtimestamp` …) — a docstring or other bare string statement is prose and is not read. Calls on
Finance's own `clock` (`clock.today()`) and a `dt.time(8, 0)` are not readings.

What it cannot see: a clock reached through another context's function (that context's time, not
Finance's reading of the system clock), `getattr`/`importlib` indirection, and the
`TimestampMixin` columns `created_at`/`updated_at`, which `app/core/base.py` stamps — record-keeping
metadata that is never a date of the books (`.claude/rules/finance.md`; ADR-336 (17)).
"""

import ast
import re
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_FINANCE = _REPO_ROOT / "app" / "finance"
_FINANCE_MIGRATIONS = _REPO_ROOT / "alembic" / "versions" / "finance"
_FINANCE_FILES = (_FINANCE, _FINANCE_MIGRATIONS)
_THE_CLOCK = _FINANCE / "ledger" / "clock.py"

_DATE_CLASSES = {"datetime", "date"}
_DATE_READINGS = {"now", "utcnow", "today"}
_TIME_READINGS = {"time.time", "time.time_ns"}
_SQL_FUNCTION_HOLDERS = {"func", "functions"}
_SQL_READINGS = {
    "now", "current_timestamp", "current_date", "current_time", "localtimestamp", "localtime", "clock_timestamp",
    "statement_timestamp", "transaction_timestamp",
}
_SQL_KEYWORDS = sorted(_SQL_READINGS - {"now"})
_SQL_TEXT = re.compile(r"\bnow\s*\(\s*\)|\b(?:" + "|".join(_SQL_KEYWORDS) + r")\b", re.IGNORECASE)
_CORE_UTCNOW = "app.core.base.utcnow"
_CLOCK_MODULES = {"app.core.relative_dates"}
_MODULES_WITH_A_CLOCK = {
    "app.core.base", "app.core.relative_dates", "datetime", "time", "sqlalchemy", "sqlalchemy.sql",
    "sqlalchemy.sql.functions",
}


def _is_reading(name: str) -> bool:
    parts = name.split(".")
    if len(parts) >= 2 and parts[-2] in _DATE_CLASSES and parts[-1] in _DATE_READINGS:
        return True
    if len(parts) >= 2 and parts[-2] in _SQL_FUNCTION_HOLDERS and parts[-1].lower() in _SQL_READINGS:
        return True
    return name in _TIME_READINGS or name == _CORE_UTCNOW


def _module_name(path: Path, root: Path) -> str:
    try:
        relative = path.relative_to(_REPO_ROOT)
    except ValueError:
        relative = path.relative_to(root)
    parts = list(relative.with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _imported_module(node: ast.ImportFrom, path: Path, module: str) -> str:
    if not node.level:
        return node.module or ""
    package = module.split(".") if path.name == "__init__.py" else module.split(".")[:-1]
    base = package[: len(package) - (node.level - 1)] if node.level > 1 else package
    return ".".join([*base, *([node.module] if node.module else [])])


class _Bindings:
    """What each name of one file stands for, as far as its imports (and simple assignments of an
    imported name) say; a name nothing binds stands for itself."""

    def __init__(self) -> None:
        self.names: dict[str, str] = {}

    def resolve(self, node: ast.expr) -> str | None:
        if isinstance(node, ast.Name):
            return self.names.get(node.id, node.id)
        if isinstance(node, ast.Attribute) and (receiver := self.resolve(node.value)) is not None:
            return f"{receiver}.{node.attr}"
        return None

    def root_is_bound(self, node: ast.expr) -> bool:
        while isinstance(node, ast.Attribute):
            node = node.value
        return isinstance(node, ast.Name) and node.id in self.names


def _readings_of(tree: ast.Module, path: Path, root: Path) -> list[tuple[int, str]]:
    module = _module_name(path, root)
    bindings = _Bindings()
    found: list[tuple[int, str]] = []
    prose: set[int] = set()
    nodes = list(ast.walk(tree))

    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    bindings.names[alias.asname] = alias.name
                else:
                    head = alias.name.split(".")[0]
                    bindings.names[head] = head
                if alias.name in _CLOCK_MODULES:
                    found.append((node.lineno, f"import {alias.name}"))
        elif isinstance(node, ast.ImportFrom):
            source = _imported_module(node, path, module)
            for alias in node.names:
                if alias.name == "*":
                    if source in _MODULES_WITH_A_CLOCK:
                        found.append((node.lineno, f"import * from {source}"))
                    continue
                qualified = f"{source}.{alias.name}"
                bindings.names[alias.asname or alias.name] = qualified
                if source in _CLOCK_MODULES:
                    found.append((node.lineno, f"import {source}"))
                elif _is_reading(qualified):
                    found.append((node.lineno, qualified))
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            prose.add(id(node.value))

    for node in sorted((n for n in nodes if isinstance(n, ast.Assign)), key=lambda n: n.lineno):
        target = node.targets[0] if len(node.targets) == 1 else None
        if (
            isinstance(target, ast.Name)
            and isinstance(node.value, ast.Name | ast.Attribute)
            and bindings.root_is_bound(node.value)
            and (value := bindings.resolve(node.value)) is not None
        ):
            bindings.names[target.id] = value

    for node in nodes:
        if isinstance(node, ast.Attribute):
            if (name := bindings.resolve(node)) is not None and _is_reading(name):
                found.append((node.lineno, name))
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in prose
            and (match := _SQL_TEXT.search(node.value))
        ):
            found.append((node.lineno, f"SQL {match.group(0).strip()}"))
    return found


def clock_readings(root: Path, allowed: Path | None) -> list[str]:
    found: list[tuple[str, int, str]] = []
    for path in sorted(root.rglob("*.py")):
        if allowed is not None and path == allowed:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        found.extend((str(path.relative_to(root)), line, what) for line, what in _readings_of(tree, path, root))
    return [f"{file}:{line} {what}" for file, line, what in sorted(found)]


def test_no_finance_file_reads_the_system_clock():
    assert _THE_CLOCK.is_file()
    for root in _FINANCE_FILES:
        assert root.is_dir(), root
        assert clock_readings(root, allowed=_THE_CLOCK) == [], "read the time from app.finance.ledger.clock"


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
        "time.time", "app.core.base.utcnow", "import app.core.relative_dates", "datetime.datetime.now",
        "datetime.date.today", "time.time", "sqlalchemy.func.now", "datetime.datetime.utcnow", "SQL now()",
        "SQL CURRENT_TIMESTAMP",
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


# KAN-1219: forms the first guard let through — each one alone in a file, so each is seen on its own.
_MISSED_FORMS = {
    "a bare SQL clock keyword as a server_default": (
        (
            "import sqlalchemy as sa\n"
            "c = sa.Column('booked_at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'))\n"
        ),
        ["SQL CURRENT_TIMESTAMP"],
    ),
    "date imported under another name": (
        "from datetime import date as D\nx = D.today()\n",
        ["datetime.date.today"],
    ),
    "datetime imported under another name": (
        "from datetime import datetime as DT\nx = DT.now()\n",
        ["datetime.datetime.now"],
    ),
    "func imported under another name": (
        "from sqlalchemy import func as f\nx = f.now()\n",
        ["sqlalchemy.func.now"],
    ),
    "utcnow reached through its module": (
        "from app.core import base\nx = base.utcnow()\n",
        ["app.core.base.utcnow"],
    ),
    "utcnow through a module imported under another name": (
        "import app.core.base as b\nx = b.utcnow\n",
        ["app.core.base.utcnow"],
    ),
    "utcnow imported under another name": (
        "from app.core.base import utcnow as stamp\nx = stamp()\n",
        ["app.core.base.utcnow"],
    ),
    "a module imported under another name": (
        "import time as t\nx = t.time_ns()\n",
        ["time.time_ns"],
    ),
    "a clock module imported whole": (
        "from app.core.base import *\nx = utcnow()\n",
        ["import * from app.core.base"],
    ),
    "a class bound to another name": (
        "import datetime\nD = datetime.date\nx = D.today()\n",
        ["datetime.date.today"],
    ),
}


def _found(tmp_path: Path, source: str) -> list[str]:
    (tmp_path / "x.py").write_text(source)
    return [line.split(" ", 1)[1] for line in clock_readings(tmp_path, allowed=None)]


@pytest.mark.parametrize("form", sorted(_MISSED_FORMS))
def test_the_guard_resolves_what_an_import_binds_and_sees_a_bare_sql_clock(tmp_path, form):
    source, expected = _MISSED_FORMS[form]
    assert _found(tmp_path, source) == expected


def test_the_guard_resolves_a_relative_import(tmp_path):
    package = tmp_path / "app" / "finance" / "ledger"
    package.mkdir(parents=True)
    (package / "journal.py").write_text("from ...core.base import utcnow\nx = utcnow()\n")
    assert [line.split(" ", 1)[1] for line in clock_readings(tmp_path, allowed=None)] == ["app.core.base.utcnow"]


def test_the_guard_reads_finances_migrations_too():
    assert _FINANCE_MIGRATIONS in _FINANCE_FILES
    assert (_FINANCE_MIGRATIONS / "4b1f0c2e9a17_finance_branch_root.py").is_file()


def test_prose_naming_a_clock_is_not_a_reading(tmp_path):
    source = (
        '"""Never default a column to CURRENT_TIMESTAMP or now(): the database clock is not Finance\'s."""\n'
        "def f():\n"
        '    """The localtime of the server is not the Swiss day."""\n'
        "    return 'now and then', 'the quota is used up for now (rateLimitExceeded)'\n"
    )
    assert _found(tmp_path, source) == []
