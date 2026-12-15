"""KAN-1017: the shared migration-test helper (`tests/migration_support.py`) does what the
subprocess it replaces did — a copy at the heads, Alembic's own output, a failure as an exit
status — and leaves the test run's logging as it found it."""

from __future__ import annotations

import logging
import os

import psycopg
import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from tests import migration_support
from tests.migration_support import migrated_copy, run_alembic

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")


def _heads() -> set[str]:
    return set(ScriptDirectory.from_config(Config(str(migration_support._ALEMBIC_INI))).get_heads())


def _versions(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return set(conn.scalars(text("SELECT version_num FROM alembic_version")))
    finally:
        engine.dispose()


def _exists(name: str) -> bool:
    with psycopg.connect(migration_support._admin_url()) as admin:
        return admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone() is not None


def test_a_copy_stands_at_every_head_and_each_copy_is_its_own_database():
    with migrated_copy() as first, migrated_copy() as second:
        assert _versions(first) == _heads()
        assert make_url(first).database != make_url(second).database
        engine = create_engine(first)
        try:
            with engine.begin() as conn:
                conn.execute(text("CREATE TABLE kan1017_probe (id int)"))
        finally:
            engine.dispose()
        engine = create_engine(second)
        try:
            with engine.connect() as conn:
                assert conn.execute(text("SELECT to_regclass('kan1017_probe')")).scalar_one() is None
        finally:
            engine.dispose()


def test_the_template_is_built_once_per_worker_and_copies_wait_for_the_end_of_the_session():
    with migrated_copy():
        template = migration_support._TEMPLATE.name
    with migrated_copy() as url:
        assert migration_support._TEMPLATE.name == template
        name = make_url(url).database
    # Not dropped one by one: DROP DATABASE waits for a checkpoint (the module's docstring).
    assert name in migration_support._TO_DROP and _exists(name)
    assert name.startswith(f"{make_url(os.environ['DMS_TEST_DATABASE_URL']).database}_mig_")


def test_a_command_reports_what_the_command_line_prints_and_a_failure_is_an_exit_status():
    with migrated_copy() as url:
        down = run_alembic(url, "downgrade", "aftersales@-1").expect_ok()
        assert down.returncode == 0
        assert "INFO  [alembic.runtime.migration] Running downgrade" in down.output
        assert _versions(url) != _heads()

        refused = run_alembic(url, "upgrade", "no_such_revision")
        assert refused.returncode == 1
        assert "no_such_revision" in refused.output and "Traceback" in refused.output
        with pytest.raises(AssertionError):
            refused.expect_ok()

        assert run_alembic(url, "upgrade", "heads").expect_ok().returncode == 0
        assert _versions(url) == _heads()


def test_a_migration_that_prints_is_heard():
    # KAN-519's migration prints its report (test_kan519_footer_placeholder_migration.py asserts on it).
    with migration_support.scratch_database() as url:
        run = run_alembic(url, "upgrade", "platform@7d3e9b2c4a18").expect_ok()
    assert "KAN-519: 0 carried-over footer text(s) removed" in run.output


def test_the_test_runs_logging_is_left_as_it_was():
    root = logging.getLogger()
    alembic_logger = logging.getLogger("alembic")
    handlers, level = list(root.handlers), alembic_logger.level
    alembic_handlers, propagate = list(alembic_logger.handlers), alembic_logger.propagate
    with migrated_copy() as url:
        run_alembic(url, "downgrade", "aftersales@-1").expect_ok()
        run_alembic(url, "upgrade", "nope")
    assert root.handlers == handlers
    assert alembic_logger.level == level
    assert alembic_logger.handlers == alembic_handlers and alembic_logger.propagate == propagate


def test_a_killed_runs_scratch_databases_are_dropped_before_the_next_creates_its_first(monkeypatch):
    # KAN-1017 review: deferred drops never happen when a run is killed; the next run sweeps them.
    own = make_url(os.environ["DMS_TEST_DATABASE_URL"]).database
    leftover = f"{own}_mig_{'0' * 12}"
    foreign = f"{own}_x_mig_{'0' * 12}"  # another worker's or checkout's name: never swept
    with psycopg.connect(migration_support._admin_url(), autocommit=True) as admin:
        for name in (leftover, foreign):
            admin.execute(f'CREATE DATABASE "{name}"')
    try:
        with migrated_copy() as ours:
            monkeypatch.setattr(migration_support, "_SWEPT", False)
            with migration_support.scratch_database():
                assert not _exists(leftover)
                assert _exists(foreign)
                # what this process still holds is never swept: its copy and its template
                assert _exists(make_url(ours).database) and _exists(migration_support._TEMPLATE.name)
    finally:
        with psycopg.connect(migration_support._admin_url(), autocommit=True) as admin:
            for name in (leftover, foreign):
                admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_a_migration_waiting_on_a_lock_the_test_holds_fails_instead_of_hanging(monkeypatch):
    # KAN-1017 review: the subprocess had a 300 s timeout; in process, a database setting does it.
    with migrated_copy() as url:
        engine = create_engine(url)
        try:
            with engine.connect() as conn:
                assert conn.execute(text("SHOW lock_timeout")).scalar_one() == migration_support.LOCK_TIMEOUT
        finally:
            engine.dispose()

    monkeypatch.setattr(migration_support, "LOCK_TIMEOUT", "1s")
    with migrated_copy() as url:
        engine = create_engine(url)
        try:
            with engine.connect() as holder:
                holder.execute(text("LOCK TABLE alembic_version IN ACCESS EXCLUSIVE MODE"))
                run = run_alembic(url, "downgrade", "aftersales@-1")
                holder.rollback()
        finally:
            engine.dispose()
    assert run.returncode == 1
    assert "lock timeout" in run.output


# --- KAN-1122: a test that runs DDL takes its `engine` from a migrated copy ----------------------


def test_a_migrated_test_engine_starts_where_the_shared_schema_starts_at_the_heads():
    with migration_support.migrated_test_engine() as engine:
        with engine.connect() as conn:
            occupied = list(conn.scalars(migration_support._OCCUPIED_TABLES))
            tables = set(conn.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")))
        assert engine.url.database.startswith(f"{make_url(os.environ['DMS_TEST_DATABASE_URL']).database}_mig_")
        # the migrations' seed rows are gone (a copy holds them: the reference lists, the Betrieb ...)
        assert occupied == []
        assert {"reference_list", "dealership", "notification_event"} <= tables
        assert _versions(engine.url.render_as_string(hide_password=False)) == _heads()  # kept: a test downgrades


@pytest.fixture()
def engine(engine, request):
    """This module's own use of `engine_for`, so the two tests below see what a test module sees."""

    with migration_support.engine_for(request, engine) as chosen:
        yield chosen


@pytest.fixture()
def migrated_database():
    """Asked for by a test that runs DDL: it runs on a migrated copy (`engine`)."""


def _database_of(engine) -> str:
    with engine.connect() as conn:
        return conn.execute(text("SELECT current_database()")).scalar_one()


def _countries(db_session) -> int:
    return db_session.execute(
        text(
            "SELECT count(*) FROM reference_value v JOIN reference_list l ON l.id = v.list_id "
            "WHERE l.list_code = 'country'"
        )
    ).scalar_one()


def test_a_test_asking_for_a_migrated_database_runs_on_a_copy_with_the_autouse_seeds(
    engine, db_session, migrated_database
):
    own = make_url(os.environ["DMS_TEST_DATABASE_URL"]).database
    assert _database_of(engine).startswith(f"{own}_mig_")
    assert db_session.get_bind() is engine
    # The autouse fixtures ran on the copy, into its emptied tables: one country list, as on the
    # shared schema, and the notification catalogue.
    assert _countries(db_session) > 0
    assert db_session.execute(text("SELECT count(*) FROM reference_list WHERE list_code = 'country'")).scalar_one() == 1
    assert db_session.execute(text("SELECT count(*) FROM notification_event")).scalar_one() > 0
    assert db_session.execute(text("SELECT count(*) FROM dealership")).scalar_one() == 0


def test_a_test_not_asking_keeps_the_shared_schema(engine):
    assert _database_of(engine) == make_url(os.environ["DMS_TEST_DATABASE_URL"]).database


def test_a_session_left_open_in_a_transaction_on_a_copy_fails_its_test_and_is_ended():
    """The harness's session check holds on a copy too (KAN-1122): `migrated_test_engine` fails the
    test that leaves a session in a transaction, and ends that session."""

    with (
        pytest.raises(RuntimeError, match="open in a transaction on its migrated copy"),
        migration_support.migrated_test_engine() as eng,
    ):
        held = eng.connect()
        held.execute(text("SELECT 1"))  # begins the transaction it never ends
        name = held.execute(text("SELECT current_database()")).scalar_one()
    with psycopg.connect(migration_support._admin_url(), autocommit=True) as admin:
        left = admin.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = %s AND state LIKE 'idle in transaction%%'",
            (name,),
        ).fetchone()[0]
    assert left == 0
    held.invalidate()


def test_a_closed_session_on_a_copy_passes():
    with migration_support.migrated_test_engine() as eng, eng.connect() as conn:
        conn.execute(text("SELECT 1"))
