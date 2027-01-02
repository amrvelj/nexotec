"""KAN-1876 (ADR-276): the schema built from the models and the migrated one refuse the same changes of a
presence, and the migration that has its end written once goes back and forth."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from tests.migration_support import migrated_copy, run_alembic
from tests.postgres_only import POSTGRES_SQL

pytestmark = POSTGRES_SQL

_BEFORE = "worktime@c47d1e92ab05"
_REFUSALS = "trg_worktime_presence_refuse_change"
_WRITTEN_ONCE = "trg_worktime_presence_end_written_once"


def triggers(of: Engine) -> dict[str, tuple[str, str]]:
    """The triggers of `worktime_presence` by name: when each runs, and what its function says."""

    with of.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT t.tgname, pg_get_triggerdef(t.oid), p.prosrc FROM pg_trigger t "
                "JOIN pg_proc p ON p.oid = t.tgfoid "
                "WHERE t.tgrelid = 'worktime_presence'::regclass AND NOT t.tgisinternal"
            )
        )
        return {name: (definition, body) for name, definition, body in rows}


@pytest.fixture()
def migrated():
    with migrated_copy() as url:
        engine = create_engine(url)
        try:
            yield url, engine
        finally:
            engine.dispose()


def test_both_schemas_carry_the_same_triggers(engine, migrated):
    built = triggers(engine)
    assert set(built) == {_REFUSALS, _WRITTEN_ONCE}
    assert triggers(migrated[1]) == built


def test_the_migration_goes_back_and_forth(migrated):
    url, engine = migrated
    at_head = triggers(engine)
    run_alembic(url, "downgrade", _BEFORE).expect_ok()
    assert triggers(engine) == {_REFUSALS: at_head[_REFUSALS]}
    with engine.connect() as connection:
        left = "SELECT count(*) FROM pg_proc WHERE proname = 'worktime_presence_end_written_once'"
        assert connection.execute(text(left)).scalar() == 0
    run_alembic(url, "upgrade", "heads").expect_ok()
    assert triggers(engine) == at_head
