"""KAN-1017: one way for a test to get a migrated scratch database and run Alembic on it.

Before this module, each migration test created its own database, ran `alembic upgrade heads`
as a subprocess (a fresh interpreter importing the whole app: 5 to 6 s every time) and dropped
the database again. Two things are shared here instead:

- **`run_alembic(url, *args)`** runs an Alembic command in this process, against `url`, through
  the repository's own `alembic.ini` and `alembic/env.py` (the migration lock included). The
  app is already imported, so a command costs what its migrations cost. It returns the exit
  status and the text the command line would have printed (Alembic's log lines, anything a
  migration prints, the traceback of a failure), so a test asserts on a refusal as before.
  `env.py` takes the URL from `config.attributes["database_url"]`; the process's settings are
  never swapped. Logging is not reconfigured (`fileConfig` is skipped), so pytest's own
  capture stays as it is.
- **`migrated_copy()`** hands a test a database at `heads` of its own. Per pytest worker and session the
  chains run once, from empty, into a template database; each copy is
  `CREATE DATABASE … TEMPLATE` (about 0.1 s). A test that needs an earlier
  revision downgrades its copy, or builds its own with `scratch_database()` and `run_alembic`.

A test that proves something about the command line as a deployment runs it — two concurrent
upgraders, the offline `--sql` render, the lock across an autocommit block — keeps its
subprocess; it does not use this module. `alembic upgrade heads` from an empty database stays
proven by the template build itself (it is that command, asserted green) and by
`tests/test_alembic_chain.py` and `tests/test_migrated_schema_matches_models.py`.

Every scratch name derives from this checkout's test database (`<own>_mig_<12 hex>`,
`<own>_migtpl_<12 hex>`), the names `tests/checkout_guard.py` (`_DERIVED`) accepts.
"""

from __future__ import annotations

import contextlib
import io
import logging
import os
import pathlib
import re
import threading
import traceback
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import psycopg
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

from alembic import command
from scripts.check_concurrent_alembic_upgrade import libpq_url, sqlalchemy_url_for

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
_ALEMBIC_INI = _REPO_ROOT / "alembic.ini"

# The command line's log format (alembic.ini, [formatter_generic]), so an assertion on the text a
# subprocess printed holds for the text collected here.
_LOG_FORMAT = "%(levelname)-5.5s [%(name)s] %(message)s"


@dataclass(frozen=True)
class AlembicRun:
    """What one Alembic command did: 0 or 1, as the command line exits, and what it printed."""

    returncode: int
    output: str

    def expect_ok(self) -> AlembicRun:
        assert self.returncode == 0, self.output[-3000:]
        return self


def _config(url: str) -> Config:
    config = Config(str(_ALEMBIC_INI))
    config.get_main_option("script_location")  # parse the file while its name is still set (%(here)s)
    config.config_file_name = None  # env.py's fileConfig would reconfigure the test run's logging
    config.attributes["database_url"] = url
    return config


_COMMANDS = {
    "upgrade": command.upgrade,
    "downgrade": command.downgrade,
    "stamp": command.stamp,
}


def run_alembic(url: str, verb: str, revision: str) -> AlembicRun:
    """`alembic <verb> <revision>` against `url`, in this process.

    `verb` is upgrade, downgrade or stamp. A failure is returned, never raised, as a subprocess's
    exit status would be: the test decides whether it expected one."""

    run = _COMMANDS[verb]
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(logging.Formatter(_LOG_FORMAT))
    # Alembic's own lines go to this run's buffer only, never through the root logger's handlers
    # (the app's JSON log would print them into the test run).
    alembic_logger = logging.getLogger("alembic")
    previous_level, previous_propagate = alembic_logger.level, alembic_logger.propagate
    alembic_logger.setLevel(logging.INFO)
    alembic_logger.propagate = False
    alembic_logger.addHandler(handler)
    try:
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            run(_config(url), revision)
        returncode = 0
    except Exception:  # noqa: BLE001 - a failing migration is an answer here, as the CLI's exit 1 is
        buffer.write(traceback.format_exc())
        returncode = 1
    finally:
        alembic_logger.removeHandler(handler)
        alembic_logger.setLevel(previous_level)
        alembic_logger.propagate = previous_propagate
    return AlembicRun(returncode, buffer.getvalue())


def _base_url() -> str:
    return os.environ["DMS_TEST_DATABASE_URL"]


def _admin_url() -> str:
    return libpq_url(_base_url(), "postgres")


def _derived_name(kind: str) -> str:
    return f"{make_url(_base_url()).database}_{kind}_{uuid.uuid4().hex[:12]}"


# A run killed before its session end (SIGKILL, a timeout, a crashed xdist worker) leaves its
# scratch databases behind under random names. The next run of the same worker drops them before
# it creates its first one, as conftest drops a killed run's worker database (KAN-773). The pattern
# is anchored on this worker's own database name, so another worker's databases never match.
def _leftovers(admin: psycopg.Connection) -> list[str]:
    own = re.escape(make_url(_base_url()).database)
    pattern = re.compile(rf"{own}_(?:mig|migtpl)_[0-9a-f]{{12}}")
    names = admin.execute("SELECT datname FROM pg_database").fetchall()
    return [name for (name,) in names if pattern.fullmatch(name)]


_SWEPT = False


def _sweep_once(admin: psycopg.Connection) -> None:
    """Before this process creates its first scratch database, drop what a killed run left."""

    global _SWEPT
    if not _SWEPT:
        ours = {*_TO_DROP, _TEMPLATE.name}  # never this process's own, whenever the sweep runs
        for leftover in _leftovers(admin):
            if leftover not in ours:
                admin.execute(f'DROP DATABASE IF EXISTS "{leftover}" WITH (FORCE)')
        _SWEPT = True


# A migration that waits on a lock the test itself holds fails after this, as the subprocess's
# 300 s timeout did, instead of hanging the worker (the server's own lock_timeout is 0).
LOCK_TIMEOUT = "5min"


def _drop(name: str) -> None:
    with psycopg.connect(_admin_url(), autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


# Scratch databases are dropped together at the end of the session, not one by one (KAN-1017):
# Postgres' DROP DATABASE requests an immediate checkpoint and waits for it (pg_stat_bgwriter's
# checkpoints_req rises by one per drop). Under four busy workers with fsync on, that checkpoint
# waits for every worker's dirty pages: the 34.7 s teardown of test_kan817_departure_migration.py
# measured on KAN-1000 was this wait, not work (0.6 s when the test runs alone). Dropped at the
# end, the first drop pays one checkpoint and the rest find little to flush. A copy is 17 MB.
_TO_DROP: list[str] = []


@contextlib.contextmanager
def scratch_database(*, template: str | None = None) -> Iterator[str]:
    """An empty database (or a copy of `template`) next to the test database, dropped at the end
    of the session. Yields its SQLAlchemy URL."""

    name = _derived_name("mig")
    with psycopg.connect(_admin_url(), autocommit=True) as admin:
        _sweep_once(admin)
        if template is None:
            admin.execute(f'CREATE DATABASE "{name}"')
        else:
            # Postgres' default strategy (WAL_LOG since 15): measured on a migrated template, 0.07 s
            # to create and 0.03 s to drop, against 0.2-0.9 s and 0.13-0.2 s for FILE_COPY, whose
            # checkpoints wait for the disk (KAN-1017).
            admin.execute(f'CREATE DATABASE "{name}" TEMPLATE "{template}"')
        _TO_DROP.append(name)
        # A database's settings are not copied by TEMPLATE: each one gets its own.
        admin.execute(f"ALTER DATABASE \"{name}\" SET lock_timeout = '{LOCK_TIMEOUT}'")
    yield sqlalchemy_url_for(_base_url(), name)


class _Template:
    """The worker's database at `heads`, built on first use, dropped when the session ends."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.name: str | None = None

    def get(self) -> str:
        with self._lock:
            if self.name is None:
                name = _derived_name("migtpl")
                with psycopg.connect(_admin_url(), autocommit=True) as admin:
                    _sweep_once(admin)
                    admin.execute(f'CREATE DATABASE "{name}"')
                    admin.execute(f"ALTER DATABASE \"{name}\" SET lock_timeout = '{LOCK_TIMEOUT}'")
                try:
                    run_alembic(sqlalchemy_url_for(_base_url(), name), "upgrade", "heads").expect_ok()
                except BaseException:
                    _drop(name)
                    raise
                self.name = name
            return self.name

    def drop(self) -> None:
        with self._lock:
            if self.name is not None:
                _drop(self.name)
                self.name = None


_TEMPLATE = _Template()


@contextlib.contextmanager
def migrated_copy() -> Iterator[str]:
    """A database at `heads` of its own, dropped at the end of the session. Yields its SQLAlchemy URL."""

    with scratch_database(template=_TEMPLATE.get()) as url:
        yield url


# A migrated copy holds the rows the migrations seed (the reference lists, the holiday calendars,
# the standard texts, the platform's own Betrieb ...); the shared schema starts every test without
# them. Alembic's version table is never emptied: a test downgrades and upgrades the copy.
_OCCUPIED_TABLES = text(
    """
    SELECT c.relname FROM pg_class c
    WHERE c.relnamespace = current_schema()::regnamespace AND c.relkind = 'r'
      AND c.relname <> 'alembic_version' AND pg_relation_size(c.oid) > 0
    """
)


@contextlib.contextmanager
def migrated_test_engine() -> Iterator[Engine]:
    """An engine on a `migrated_copy()` of its own whose every table is empty: where a test on
    the shared schema starts (tests/conftest.py), at the heads (KAN-1122).

    For a module whose tests run DDL — a migration's upgrade() or downgrade(), a table of the
    test's own, an ANALYZE — which on the shared schema has it rebuilt before the next test
    (1.2 s each). The module overrides conftest's `engine` with it:

        @pytest.fixture()
        def engine():
            with migrated_test_engine() as eng:
                yield eng

    `db_session`, `client` and the autouse fixtures then run on the copy as they run on the
    shared schema: the country list and the notification catalogue are seeded into its empty
    tables, test tokens read their dealer group from it. What the copy is not: it has no
    test-only `DemoBase` table, a table the migrations seeded may keep the planner statistics
    the template gathered. A session left open in a transaction fails the test at teardown, as on
    the shared schema (`_fail_on_an_open_transaction`). The engine is
    released at the end as conftest releases its own (`release_engine`, KAN-1140)."""

    from tests.conftest import release_engine  # the harness's own release, not a copy of it

    with migrated_copy() as url:
        engine = create_engine(url)
        try:
            with engine.begin() as conn:
                occupied = list(conn.scalars(_OCCUPIED_TABLES))
                if occupied:
                    names = ", ".join(conn.dialect.identifier_preparer.quote(name) for name in occupied)
                    conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
            yield engine
            _fail_on_an_open_transaction(url)
        finally:
            release_engine(engine)


def _fail_on_an_open_transaction(url: str) -> None:
    """The harness's session check (tests/conftest.py, `check_sessions_closed`) for a copy: a
    session the test left open in a transaction fails it, and its connection is ended. The copy
    is the test's alone, so any session on it in a transaction is the test's."""

    import gc

    name = make_url(url).database
    query = (
        "SELECT pid FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid() "
        "AND state LIKE 'idle in transaction%%'"
    )
    with psycopg.connect(_admin_url(), autocommit=True) as admin:
        pids = [pid for (pid,) in admin.execute(query, (name,)).fetchall()]
        if pids:
            gc.collect()  # a session left only for the garbage collector to close holds nothing after this
            pids = [pid for (pid,) in admin.execute(query, (name,)).fetchall()]
        for pid in pids:
            admin.execute("SELECT pg_terminate_backend(%s, 5000)", (pid,))
    if pids:
        raise RuntimeError(
            f"The test left {len(pids)} database session(s) open in a transaction on its migrated copy; "
            "close every session a test opens."
        )


# The fixture a test asks for, in a module that overrides `engine` with `engine_for`, to run on a
# migrated copy (KAN-1122). The module defines it, empty; asking for it is the whole signal.
ON_A_MIGRATED_COPY = "migrated_database"


@contextlib.contextmanager
def engine_for(request, shared: Engine) -> Iterator[Engine]:
    """`migrated_test_engine()` for a test that asks for the fixture `migrated_database`, the shared
    schema's engine for every other test: for a module where only some tests run DDL, so the rest
    do not pay for a copy each (the autouse fixtures ask every test for `engine`). The module:

        @pytest.fixture()
        def engine(engine, request):
            with engine_for(request, engine) as chosen:
                yield chosen


        @pytest.fixture()
        def migrated_database():
            ...  # asked for by a test that runs DDL: it runs on a migrated copy

    A test that asks for it runs on the copy whole: `db_session`, `client` and the autouse
    fixtures included. The shared schema's `engine` is still set up for it (a reset, nothing
    more) and checked after it."""

    if ON_A_MIGRATED_COPY not in request.fixturenames or not os.environ.get("DMS_TEST_DATABASE_URL"):
        yield shared  # on the SQLite fast lane too: no copy there, the test runs as it always has
        return
    with migrated_test_engine() as engine:
        yield engine


def drop_all() -> None:
    """Called once at the end of the session (`tests/conftest.py`): every scratch database of this
    worker, then its template."""

    while _TO_DROP:
        _drop(_TO_DROP.pop())
    _TEMPLATE.drop()
