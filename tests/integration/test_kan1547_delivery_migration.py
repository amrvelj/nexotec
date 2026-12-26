"""KAN-1547 (integration e4b7c2d9a6f1): `integration_message_delivery` accepts
`unknown` and a delivery without an author («automatisch»); the downgrade
refuses while one of either exists, then goes down cleanly."""

import os
import uuid

import pytest

from tests.integration.test_kan215_mail_migrations import _alembic, _execute, migrated_url

__all__ = ["migrated_url"]  # the module-scoped fixture, used by name

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")

_BEFORE = "integration@ab2382228f1e"


def _connection(url) -> uuid.UUID:
    connection = uuid.uuid4()
    _execute(
        url,
        "INSERT INTO integration_connection (id, version, created_at, updated_at, provider_id, scope, tenant_id, "
        f"display_name, environment, config, enabled, status) SELECT '{connection}', 1, now(), now(), id, 'tenant', "
        f"'{uuid.uuid4()}', 'twilio', 'production', '{{}}', true, 'connected' FROM integration_provider "
        "WHERE provider_code = 'twilio'",
    )
    return connection


def _delivery(url, *, connection: uuid.UUID, status: str, author: str) -> uuid.UUID:
    delivery = uuid.uuid4()
    _execute(
        url,
        "INSERT INTO integration_message_delivery (id, created_at, updated_at, tenant_id, channel, connection_id, "
        "recipients, body_text, document_type, author_user_id, status, sent_at) VALUES "
        f"('{delivery}', now(), now(), '{uuid.uuid4()}', 'sms', '{connection}', '[\"+41790001547\"]', 'Hallo', "
        f"'offer', {author}, '{status}', now())",
    )
    return delivery


def test_unknown_and_automatic_deliveries_are_accepted_and_hold_the_downgrade(migrated_url):
    connection = _connection(migrated_url)
    unknown = _delivery(migrated_url, connection=connection, status="unknown", author=f"'{uuid.uuid4()}'")
    automatic = _delivery(migrated_url, connection=connection, status="sent", author="NULL")

    refused = _alembic(migrated_url, "downgrade", _BEFORE)
    assert refused.returncode != 0
    assert "2 deliveries are of unknown outcome or have no author" in refused.output

    _execute(migrated_url, f"DELETE FROM integration_message_delivery WHERE id IN ('{unknown}', '{automatic}')")
    assert _alembic(migrated_url, "downgrade", _BEFORE).returncode == 0
    # Below the revision neither is accepted.
    with pytest.raises(Exception, match="ck_integration_message_delivery_status_enum"):
        _delivery(migrated_url, connection=connection, status="unknown", author=f"'{uuid.uuid4()}'")
    with pytest.raises(Exception, match="author_user_id"):
        _delivery(migrated_url, connection=connection, status="sent", author="NULL")
    _execute(migrated_url, f"DELETE FROM integration_connection WHERE id = '{connection}'")
    up = _alembic(migrated_url, "upgrade", "heads")
    assert up.returncode == 0, up.output[-3000:]
