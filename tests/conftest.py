import gc
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, make_url, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

# Settings.tax_id_encryption_key and Settings.jwt_private_key are both
# required with no default (see app/core/config.py — an earlier draft
# hardcoded a live tax_id key here and it leaked into git history). Generate
# fresh values per test run rather than checking static ones into the repo;
# neither protects anything real, only test fixtures. Must be set before any
# app.* import below, since get_settings() runs at import time in app/db.py,
# app/core/auth.py, app/core/pagination.py.
os.environ.setdefault("DMS_TAX_ID_ENCRYPTION_KEY", Fernet.generate_key().decode())
os.environ.setdefault(
    "DMS_JWT_PRIVATE_KEY",
    rsa.generate_private_key(public_exponent=65537, key_size=2048)
    .private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    .decode("ascii"),
)

import app.model_registry  # noqa: F401  ensures all tables are registered on Base.metadata
from app.db import Base, get_db, get_session_factory
from app.main import app as fastapi_app
from tests import checkout_guard
from tests.demo_models import DemoBase

# Two test lanes: Postgres when DMS_TEST_DATABASE_URL is set (the lane of
# record: .github/workflows/test.yml's `postgres-part`, ADR-011), else SQLite
# in-memory as a fast lane that never counts as verification (test.yml's weekly
# `sqlite-fast-lane` job only keeps it green, KAN-661, KAN-908). SQLite checks
# less than Postgres: foreign keys only because _make_engine turns them on,
# and never VARCHAR lengths, row locks (with_for_update is a no-op) or the
# Postgres-only tests, which skip. pytest_report_header below names the lane
# in every run's header (-q hides the header), and -rfEs in pyproject.toml
# prints every skip reason, so a fast-lane run cannot pass for the lane of record.
# See README "Running tests".
_TEST_DATABASE_URL = os.environ.get("DMS_TEST_DATABASE_URL")
# Marks this run's own connections, so _PostgresSchema only ever terminates those.
_APPLICATION_NAME = f"nexotec-tests-{os.getpid()}"


def _make_engine():
    if _TEST_DATABASE_URL:
        return create_engine(
            _TEST_DATABASE_URL, pool_pre_ping=True, connect_args={"application_name": _APPLICATION_NAME}
        )
    # StaticPool: TestClient runs the app in a separate thread (anyio
    # portal), and plain sqlite+pysqlite:///:memory: hands out a fresh
    # (empty) in-memory database per connection/thread otherwise — this
    # keeps every checkout on the single shared connection regardless of
    # thread, needed once `client` below drives real HTTP requests through
    # entity routers that hit the DB (issue #2+).
    eng = create_engine(
        "sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    # SQLite ignores foreign keys unless each connection asks for them
    # (KAN-87); tests/test_test_database_enforces_foreign_keys.py pins it.
    event.listen(eng, "connect", _enforce_sqlite_foreign_keys)
    return eng


def _enforce_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


# KAN-627: under pytest-xdist (`pytest -n auto`) every worker has a Postgres
# database of its own, `<name>_gw0`, `<name>_gw1` ...: TRUNCATE before each
# test would otherwise empty the tables under another worker's test. The
# worker's name comes from pytest's own config (`workerinput`), not from the
# PYTEST_XDIST_WORKER variable a subprocess inherits, so a pytest run a test
# starts itself keeps the database it was given. DMS_TEST_DATABASE_URL is
# rewritten too: tests that derive a scratch database from it then name it
# after their worker's. Plain `pytest` has no worker and changes nothing.
_WORKER_DATABASE = False


def _refuse_another_checkout() -> None:
    """KAN-783: never test another checkout's `app`, never write into its
    test database (`tests/checkout_guard.py`)."""

    root = Path(__file__).resolve().parents[1]
    refusal = checkout_guard.foreign_venv(root, sys.prefix)
    if refusal is None and _TEST_DATABASE_URL:
        refusal = checkout_guard.database_refusal(root, make_url(_TEST_DATABASE_URL).database)
    if refusal is not None:
        pytest.exit(f"KAN-783: {refusal}", returncode=4)


def pytest_configure(config) -> None:
    global _TEST_DATABASE_URL, _WORKER_DATABASE
    if not hasattr(config, "workerinput"):
        _refuse_another_checkout()  # once, in the controller; a worker inherits its verdict
    worker = getattr(config, "workerinput", {}).get("workerid")
    if not (_TEST_DATABASE_URL and worker):
        return
    url = make_url(_TEST_DATABASE_URL)
    _TEST_DATABASE_URL = url.set(database=f"{url.database}_{worker}").render_as_string(hide_password=False)
    _WORKER_DATABASE = True
    os.environ["DMS_TEST_DATABASE_URL"] = _TEST_DATABASE_URL


def _admin_engine():
    """The server's maintenance database: CREATE and DROP DATABASE run outside a transaction."""
    return create_engine(make_url(_TEST_DATABASE_URL).set(database="postgres"), isolation_level="AUTOCOMMIT")


def _create_worker_database() -> None:
    _recreate_database(_TEST_DATABASE_URL)


def _recreate_database(url: str) -> None:
    """An empty database, as bootstrap and CI hand the single one to a plain run. One a
    killed run left behind is dropped first (KAN-773): the schema build only rebuilds the
    tables the metadata maps, so a table a test created and the kill left behind (KAN-79's
    downgrade test recreates the retired ``vehicle`` tables) would survive into the next run."""
    admin = create_engine(make_url(url).set(database="postgres"), isolation_level="AUTOCOMMIT")
    name = make_url(url).database
    try:
        with admin.connect() as conn:
            quoted = conn.dialect.identifier_preparer.quote(name)
            conn.execute(text(f"DROP DATABASE IF EXISTS {quoted} WITH (FORCE)"))
            conn.execute(text(f"CREATE DATABASE {quoted}"))
    finally:
        admin.dispose()


def _drop_worker_database() -> None:
    admin = _admin_engine()
    name = make_url(_TEST_DATABASE_URL).database
    try:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {conn.dialect.identifier_preparer.quote(name)} WITH (FORCE)"))
    finally:
        admin.dispose()


def pytest_sessionfinish(session, exitstatus) -> None:
    """KAN-1017: the worker's scratch databases and migrated template (`tests/migration_support.py`)."""
    # Only a process that used the helper imports it (importing alembic.command logs its plugins).
    migration_support = sys.modules.get("tests.migration_support")
    if _TEST_DATABASE_URL and migration_support is not None:
        migration_support.drop_all()


def pytest_report_header(config) -> str:
    if _TEST_DATABASE_URL:
        url = make_url(_TEST_DATABASE_URL).render_as_string(hide_password=True)
        if getattr(config.option, "numprocesses", None):
            return (
                f"test database: {url}_gw<n>, one per worker (Postgres, the lane of record, ADR-011; KAN-627)"
            )
        return f"test database: {url} (Postgres, the lane of record, ADR-011)"
    return (
        "test database: SQLite in-memory: fast local lane, NOT the lane of record (ADR-011);"
        " does not check VARCHAR lengths or row locks; Postgres-only tests are skipped."
    )


@pytest.fixture(autouse=True)
def _breach_check_off():
    """KAN-196: setting a password asks Have I Been Pwned (FR-AU-05). The
    suite never reaches the network: the check is off unless a test turns it
    on and patches `password_policy.hibp_breach_count` itself."""

    from app.core.config import get_settings

    settings = get_settings()
    original = settings.hibp_enabled
    settings.hibp_enabled = False
    try:
        yield
    finally:
        settings.hibp_enabled = original


@pytest.fixture(autouse=True)
def _settings_object_kept():
    """KAN-1166, KAN-1165: modules bind `get_settings()` at import (the mailer, MFA, many routers),
    so every test must leave the cached settings object the one it found. A test that clears
    `get_settings`' cache makes a later test on the same worker patch an object those modules
    never read, and that test fails by chance of scheduling. Patch attributes on the cached object
    instead (`monkeypatch.setattr(get_settings(), ...)`). The baseline is taken per test, so only
    the test that replaced the object fails, never the ones after it."""
    from app.core.config import get_settings

    before = get_settings()
    yield
    if get_settings() is not before:
        pytest.fail(
            "this test left get_settings() returning a new Settings object (did it call"
            " get_settings.cache_clear()?): patch attributes on the cached object instead (KAN-1166)",
            pytrace=False,
        )


@pytest.fixture()
def mailbox(client):
    """KAN-196: the platform sender, recording instead of sending. Yields
    the list every mail lands in (tests/identity_support.py reads the
    invitation and reset links out of it)."""

    from app.platform.reference.services.mailer import get_mailer
    from tests.identity_support import RecordingMailer

    recorder = RecordingMailer()
    fastapi_app.dependency_overrides[get_mailer] = lambda: recorder
    try:
        yield recorder.sent
    finally:
        fastapi_app.dependency_overrides.pop(get_mailer, None)


@pytest.fixture(autouse=True)
def _grant_revokers_restored():
    """KAN-1056: the connected-account grant revokers live in a module-level
    registry, and the outbox drain (KAN-952) registers the real ones. Every
    test ends with the registry as it found it, so a test that drains cannot
    hand a later test on the same worker a revoker that reaches the real
    secrets backend (it made the revocation tests fail by test order)."""

    from app.platform.identity.services import connected_account

    saved = dict(connected_account._REVOKERS)
    yield
    connected_account._REVOKERS.clear()
    connected_account._REVOKERS.update(saved)


@pytest.fixture(autouse=True)
def _daily_job_failure_episodes_reset():
    """KAN-303: the daily scheduler keeps each job's failure episode in
    module memory (its backoff and alarm state). Every test starts and ends
    with none, whichever jobs it registers."""

    from app.core.daily_scheduler import reset_failure_episodes

    reset_failure_episodes()
    yield
    reset_failure_episodes()


# The Postgres lane builds the schema once per session, not once per test.
# create_all + drop_all of every table and index around every test cost about
# a second per test on Postgres, most of the lane's CI time, none of it
# testing anything. Each test still starts where create_all left it, and
# _PostgresSchema makes sure of it:
# - before every test, every table is empty in new storage (TRUNCATE, not
#   DELETE: no dead rows pile up over the session) with no planner
#   statistics, as a newly created table is, and identity sequences are at
#   their start;
# - after any DDL in the test database (an event trigger counts it), or after
#   a test ran ANALYZE or VACUUM on a test table, the schema is rebuilt, so a
#   test that changes it changes nothing for the next (an object a test leaves
#   that depends on a test table, a view or a child table, makes the
#   rebuild's drop_all fail loudly, as drop_all did before);
# - after every test, a session from this run's engines still holding a lock
#   on a test table fails that test and is terminated, so the rest of the run
#   goes on (drop_all used to hang on it).
# Two deliberate differences from create_all per test: every test table has
# autovacuum off, and the DDL counter lives in a schema of its own,
# nexotec_tests. The SQLite fast lane keeps a fresh in-memory database per test.

# Every DDL command on this database's objects is counted: columns,
# constraints, indexes, triggers, rules, policies, inheritance, views, grants,
# comments; under session_replication_role = replica too (ENABLE ALWAYS).
# TRUNCATE, ANALYZE and VACUUM are not DDL and are not counted; nor are
# commands on databases, roles and tablespaces, which an event trigger never
# sees. It needs a superuser, which the test role is in CI, in docker compose
# and in cloud sessions (scripts/dev/cloud-postgres).
_STOP_COUNTING_DDL = ("DROP SCHEMA IF EXISTS nexotec_tests CASCADE",)  # the event trigger goes with its function
_COUNT_DDL = _STOP_COUNTING_DDL + (
    "CREATE SCHEMA nexotec_tests",
    "CREATE SEQUENCE nexotec_tests.ddl_count",
    (
        "CREATE FUNCTION nexotec_tests.count_ddl() RETURNS event_trigger LANGUAGE plpgsql"
        " AS $$ BEGIN PERFORM nextval('nexotec_tests.ddl_count'); END $$"
    ),
    "CREATE EVENT TRIGGER nexotec_tests_count_ddl ON ddl_command_end EXECUTE FUNCTION nexotec_tests.count_ddl()",
    "ALTER EVENT TRIGGER nexotec_tests_count_ddl ENABLE ALWAYS",
    # The trigger runs as whoever ran the DDL, a test's non-superuser SET ROLE included.
    "GRANT USAGE ON SCHEMA nexotec_tests TO PUBLIC",
    "GRANT USAGE ON SEQUENCE nexotec_tests.ddl_count TO PUBLIC",
)

# Per test table: has it any pages (a table without has no rows), and has it
# planner state a newly created table lacks (reltuples is -1 until ANALYZE or
# VACUUM sets it; statistics survive TRUNCATE).
_TABLE_STATE = text(
    """
    SELECT c.relname, pg_relation_size(c.oid) > 0,
           c.reltuples >= 0 OR EXISTS (SELECT 1 FROM pg_statistic s WHERE s.starelid = c.oid)
    FROM pg_class c
    WHERE c.relnamespace = current_schema()::regnamespace AND c.relkind = 'r' AND c.relname = ANY(:names)
    """
)

# This run's other sessions that hold a lock on a test table. Between tests
# there must be none: drop_all, which needs all those locks, would have
# waited for one forever.
_LOCK_HOLDERS = text(
    """
    SELECT DISTINCT a.pid, c.relname FROM pg_locks l
      JOIN pg_stat_activity a ON a.pid = l.pid
      JOIN pg_class c ON c.oid = l.relation
    WHERE l.locktype = 'relation' AND l.granted AND a.pid <> pg_backend_pid()
      AND l.database = (SELECT oid FROM pg_database WHERE datname = current_database())
      AND a.application_name = :application_name
      AND c.relnamespace = current_schema()::regnamespace AND c.relname = ANY(:names)
    """
)


# KAN-332: the test schema is the production metadata plus the test-only
# models' own (tests/demo_models.py), which never sit on Base.metadata.
TEST_METADATA = (Base.metadata, DemoBase.metadata)


def _create_all(bind) -> None:
    for metadata in TEST_METADATA:
        metadata.create_all(bind)


def _drop_all(bind) -> None:
    for metadata in reversed(TEST_METADATA):
        metadata.drop_all(bind)


class _PostgresSchema:
    """Builds, resets and finally drops the session's schema, over a
    connection of its own that lives for the session: its catalog caches stay
    warm, where a test's new connection starts cold. Tests never see it; it
    holds no transaction between resets."""

    def __init__(self) -> None:
        self._engine = _make_engine()
        self._names = [table.name for metadata in TEST_METADATA for table in metadata.sorted_tables]
        self._ddl_count: int | None = None

    def build(self) -> None:
        with self._engine.begin() as conn:
            if not conn.execute(text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")).scalar_one():
                raise RuntimeError(
                    "The Postgres test lane needs a superuser test role, as CI, docker compose and "
                    "scripts/dev/cloud-postgres give it: without one, DDL run by a test goes unnoticed."
                )
            for statement in _COUNT_DDL:
                conn.execute(text(statement))
            self._build(conn)

    def reset(self) -> None:
        with self._engine.begin() as conn:
            # This run's own leftover sessions are ended after their test, so
            # waiting here means another process uses this database. Fail with
            # "lock timeout" instead of hanging the run.
            conn.execute(text("SET LOCAL lock_timeout = '10s'"))
            state = conn.execute(_TABLE_STATE, {"names": self._names}).all()
            if self._ddl_count_of(conn) != self._ddl_count or any(analyzed for _, _, analyzed in state):
                self._build(conn)
                return
            occupied = [name for name, has_pages, _ in state if has_pages]
            if occupied:
                # CASCADE: Postgres truncates a table that others reference
                # only together with them.
                names = ", ".join(conn.dialect.identifier_preparer.quote(name) for name in occupied)
                conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))

    def check_sessions_closed(self, test: str) -> None:
        holders = self._lock_holders()
        if holders:
            gc.collect()  # a session left only for the garbage collector to close holds nothing after this
            holders = self._lock_holders()
        if not holders:
            return
        with self._engine.begin() as conn:
            for pid in sorted({pid for pid, _ in holders}):
                conn.execute(text("SELECT pg_terminate_backend(:pid, 5000)"), {"pid": pid})
        tables = ", ".join(sorted({table for _, table in holders}))
        raise RuntimeError(
            f"{test} left a database session open in a transaction, holding locks on: {tables}. "
            "Its connection was terminated so the remaining tests can run; close every session a test opens."
        )

    def drop(self) -> None:
        with self._engine.begin() as conn:
            conn.execute(text("SET LOCAL lock_timeout = '10s'"))
            for statement in _STOP_COUNTING_DDL:
                conn.execute(text(statement))
            _drop_all(conn)
        self._engine.dispose()

    def _build(self, conn) -> None:
        _drop_all(conn)
        _create_all(conn)
        preparer = conn.dialect.identifier_preparer
        for table in (table for metadata in TEST_METADATA for table in metadata.sorted_tables):
            # A table now lives for the whole session, not for one test. With
            # autovacuum off it never holds a lock TRUNCATE has to wait for,
            # and never gathers statistics a newly created table would not have.
            conn.execute(
                text(
                    f"ALTER TABLE {preparer.format_table(table)} "
                    "SET (autovacuum_enabled = off, toast.autovacuum_enabled = off)"
                )
            )
        self._ddl_count = self._ddl_count_of(conn)

    def _ddl_count_of(self, conn) -> int:
        return conn.execute(text("SELECT last_value FROM nexotec_tests.ddl_count")).scalar_one()

    def _lock_holders(self) -> list[tuple[int, str]]:
        with self._engine.connect() as conn:
            rows = conn.execute(_LOCK_HOLDERS, {"application_name": _APPLICATION_NAME, "names": self._names})
            return [(pid, table) for pid, table in rows]


@pytest.fixture(scope="session")
def _postgres_schema():
    if not _TEST_DATABASE_URL:
        yield None
        return
    if _WORKER_DATABASE:
        _create_worker_database()
    schema = _PostgresSchema()
    schema.build()
    yield schema
    schema.drop()
    if _WORKER_DATABASE:
        _drop_worker_database()


def release_engine(eng) -> None:
    """A finished test's engine, let go of (KAN-1140).

    `dispose()` closes its connections. The ORM also caches each mapper's flush statements
    (`Mapper._compiled_cache`, up to 100 a mapper) keyed by the engine's dialect, so with an
    engine per test every test's dialect and compiled INSERT/UPDATE/DELETE statements stayed
    in those caches: the second half of a `-n auto` worker's growth to ~4 GB. The caches are
    emptied here; the next test fills them again for its own dialect. (One engine per worker
    instead would keep the caches warm, but tests attach listeners to `engine`.)
    `tests/test_client_fixture_releases_its_engine.py` pins that nothing keeps it."""

    eng.dispose()
    for registry in (Base.registry, DemoBase.registry):
        for mapper in registry.mappers:
            cache = mapper.__dict__.get("_compiled_cache")
            if cache is not None:
                cache.clear()


@pytest.fixture()
def engine(_postgres_schema, request):
    eng = _make_engine()
    if _postgres_schema is None:
        _create_all(eng)
        yield eng
        _drop_all(eng)
        release_engine(eng)
        return
    _postgres_schema.reset()
    yield eng
    release_engine(eng)
    _postgres_schema.check_sessions_closed(request.node.nodeid)


@pytest.fixture(autouse=True)
def _seed_country_reference_list(engine):
    """Stand up the ``country`` ReferenceList in every test DB (KAN-32).

    Autouse, which is a departure from the house pattern of per-test
    ``_seed_list`` / ``_seed_value`` helpers. It is justified here:
    ``ContactAddressCreate.address_country`` defaults to ``"CH"``, so *every*
    test that creates a contact-with-address or writes an address now runs
    ``_validate_country_codes`` — and with the list absent that raises a
    500-class deployment fault (``get_active_reference_value_codes`` -> None),
    not a skippable 404. Seeding it once here keeps the whole suite honest
    without threading a fixture through hundreds of call sites.

    ``tests/platform/test_country_reference_list.py`` keeps one test that runs with
    the list dropped, pinning the deployment-fault behaviour.

    The rows are the real seed data (``load_country_seed()``), the same
    source the Alembic migration uses.
    """

    from sqlalchemy import insert

    from app.core.base import utcnow
    from app.core.uuid7 import uuid7
    from app.platform.reference.models.reference_data import ReferenceList, ReferenceValue
    from app.platform.reference_data_seed import load_country_seed

    now = utcnow()
    rows = load_country_seed()
    with engine.begin() as conn:
        list_id = uuid7()
        conn.execute(
            insert(ReferenceList.__table__).values(
                id=list_id, list_code="country", created_at=now, updated_at=now
            )
        )
        conn.execute(
            insert(ReferenceValue.__table__),
            [
                {
                    "id": uuid7(),
                    "list_id": list_id,
                    "value_code": code,
                    "label_de": de,
                    "label_fr": fr,
                    "label_it": it,
                    "label_en": en,
                    "sort_order": order,
                    "active": True,
                    "version": 1,
                    "created_at": now,
                    "updated_at": now,
                }
                for order, (code, de, fr, it, en) in enumerate(rows)
            ],
        )
    yield


@pytest.fixture(autouse=True)
def _seed_notification_catalogue(engine):
    """The notification catalogue (`notification_event`, KAN-216) in every
    test DB, as the platform migration seeds it in every deployed one: every
    security event source raises a notification inside its own transaction,
    and a code with no row raises (FR-A-47). The rows come from the code
    declaration (`notification_catalogue.CATALOGUE`);
    `tests/platform/test_migrated_notification_catalogue.py` pins that the migration
    seeds the same rows."""

    from sqlalchemy import insert

    from app.core.uuid7 import uuid7
    from app.platform.identity.models.notification import NotificationEvent
    from app.platform.identity.services.notification_catalogue import CATALOGUE

    with engine.begin() as conn:
        conn.execute(
            insert(NotificationEvent.__table__),
            [
                {
                    "id": uuid7(),
                    "code": spec.code.value,
                    "family": spec.family.value,
                    "default_timing": spec.default_timing.value,
                    "switchable": spec.switchable,
                    "title_key": spec.title_key,
                    "body_key": spec.body_key,
                }
                for spec in CATALOGUE
            ],
        )
    yield


@pytest.fixture(autouse=True)
def _token_dealer_groups(engine):
    """Test tokens carry their Betrieb's real dealer group, as a minted
    session does (KAN-424): `tests/token_support.py::dealer_group_of` reads
    it from this test's database."""

    from tests import token_support

    token_support.bind(engine)
    yield
    token_support.bind(None)


@pytest.fixture()
def db_session(engine) -> Session:
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


# KAN-1140: the `client` fixture's two dependency overrides are these module-level functions,
# never closures made per test. FastAPI (0.141) classifies every dependency callable through
# `lru_cache(maxsize=4096)` caches keyed by the callable itself, and never forgets one when an
# override is popped: a closure made per test kept that test's session factory, its engine and
# the engine's compiled-statement cache alive for the rest of the run — 5–20 MB a test, until a
# `-n auto` worker was OOM-killed near the end of the Postgres lane («worker 'gw0' crashed»).
# The test's factory lives in `_CLIENT_SESSION_FACTORY` only while its test runs.
# `tests/test_client_fixture_releases_its_engine.py` pins it.
_CLIENT_SESSION_FACTORY: list[sessionmaker] = []


def _client_session_factory() -> sessionmaker:
    return _CLIENT_SESSION_FACTORY[-1]


def _client_get_db():
    db = _client_session_factory()()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def client_on(engine) -> Iterator[TestClient]:
    """The `client` fixture's body: the app answering on `engine` until the block ends."""

    _CLIENT_SESSION_FACTORY.append(
        sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    )
    fastapi_app.dependency_overrides[get_db] = _client_get_db
    # KAN-200: a route's own-commit cross-context writes open their sessions
    # on this engine too, never on app.db's configured database.
    fastapi_app.dependency_overrides[get_session_factory] = _client_session_factory
    try:
        yield TestClient(fastapi_app)
    finally:
        _CLIENT_SESSION_FACTORY.pop()
        if not _CLIENT_SESSION_FACTORY:  # the outermost block: the app's own database again
            fastapi_app.dependency_overrides.pop(get_db, None)
            fastapi_app.dependency_overrides.pop(get_session_factory, None)


@pytest.fixture()
def client(engine) -> Iterator[TestClient]:
    with client_on(engine) as test_client:
        yield test_client


@pytest.fixture()
def contract_fixed_texts(engine) -> None:
    """KAN-1329: the two texts always on a Kaufvertrag (reservation of ownership, general terms),
    as the platform migration installs them in every deployed database. Without them no contract
    prints or is signed (409 `contract_text_missing`), so a test that does either needs them: the
    conftest of `sales`, `inventory`, `valuation` and `cross_context` asks for them for all of
    its tests, a test elsewhere by name. The other seeds stay `standard_text_seeds`'."""

    from sqlalchemy import insert

    from app.platform.documents.models.standard_text import StandardText, StandardTextSlot
    from app.platform.documents.services.standard_text import seed_rows

    fixed = (StandardTextSlot.TITLE_RETENTION, StandardTextSlot.GENERAL_TERMS)
    with engine.begin() as conn:
        conn.execute(insert(StandardText.__table__), [row for row in seed_rows() if row["slot"] in fixed])


@pytest.fixture()
def standard_text_seeds(engine) -> int:
    """KAN-208: the seeded standard-text library, installed as the migration
    installs it — every test starts with empty tables, so a test that needs
    the seeds asks for them."""

    from app.platform.documents.services.standard_text import install_platform_seeds

    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    try:
        added = install_platform_seeds(session)
        session.commit()
    finally:
        session.close()
    return added
