"""KAN-1637 (integration b6d1f8a3c5e7): `integration_connection.last_failure`.
A connection that had failed before keeps its text and gets no guessed kind;
only our kinds are accepted; the downgrade drops the column and goes back up."""

import os
import uuid

import pytest

from tests.integration.test_kan215_mail_migrations import _alembic, _execute, migrated_url

__all__ = ["migrated_url"]  # the module-scoped fixture, used by name

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")

_BEFORE = "integration@e4b7c2d9a6f1"


def test_an_earlier_failure_keeps_its_text_without_a_kind_and_the_column_goes_down_and_up(migrated_url):
    down = _alembic(migrated_url, "downgrade", _BEFORE)
    assert down.returncode == 0, down.output[-3000:]
    connection = uuid.uuid4()
    _execute(
        migrated_url,
        "INSERT INTO integration_connection (id, version, created_at, updated_at, provider_id, scope, tenant_id, "
        f"display_name, environment, config, enabled, status, last_error) SELECT '{connection}', 1, now(), now(), id, "
        f"'tenant', '{uuid.uuid4()}', 'auto-i-dat', 'sandbox', '{{}}', true, 'error', 'HTTP 503' "
        "FROM integration_provider WHERE provider_code = 'auto_i_dat'",
    )

    up = _alembic(migrated_url, "upgrade", "heads")
    assert up.returncode == 0, up.output[-3000:]

    row = f"FROM integration_connection WHERE id = '{connection}'"
    assert _execute(migrated_url, f"SELECT last_error, last_failure {row}") == [("HTTP 503", None)]
    _execute(migrated_url, f"UPDATE integration_connection SET last_failure = 'no_answer' WHERE id = '{connection}'")
    with pytest.raises(Exception, match="ck_integration_connection_last_failure_enum"):
        _execute(migrated_url, f"UPDATE integration_connection SET last_failure = 'nope' WHERE id = '{connection}'")

    down = _alembic(migrated_url, "downgrade", _BEFORE)
    assert down.returncode == 0, down.output[-3000:]
    assert _execute(migrated_url, f"SELECT last_error {row}") == [("HTTP 503",)]
    up = _alembic(migrated_url, "upgrade", "heads")
    assert up.returncode == 0, up.output[-3000:]
    _execute(migrated_url, f"DELETE {row}")
