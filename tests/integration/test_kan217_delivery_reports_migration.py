"""KAN-217 PR-8 (integration cadf5edfcc3f): an existing WhatsApp connection
gets its own verify token, `meta_whatsapp` takes the optional App Secret,
the new statuses are accepted — and the downgrade refuses while a reported
delivery or an App Secret reference exists, then goes down cleanly."""

import importlib.util
import os
import uuid
from pathlib import Path

import pytest

from app.integration.adapters.messaging_base import META_WHATSAPP
from app.integration.models.mail import DeliveryStatus
from app.integration.models.secret_ref import SecretSlot
from tests.integration.test_kan215_mail_migrations import _alembic, _execute, migrated_url

__all__ = ["migrated_url"]  # the module-scoped fixture, used by name

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")

_BEFORE = "integration@7b2e4d9a1c35"


def _migration():
    (path,) = sorted(
        (Path(__file__).resolve().parents[2] / "alembic" / "versions" / "integration").glob("cadf5edfcc3f_*.py")
    )
    spec = importlib.util.spec_from_file_location("kan217_delivery_reports_migration", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migrations_literals_are_the_applications_declaration():
    module = _migration()
    assert module._OPTIONAL_SLOTS == {META_WHATSAPP: [SecretSlot.APP_SECRET.value]}
    # KAN-1547's migration (e4b7c2d9a6f1) adds `unknown` after these and pins the
    # whole list to the application's declaration.
    (later,) = sorted(
        (Path(__file__).resolve().parents[2] / "alembic" / "versions" / "integration").glob("e4b7c2d9a6f1_*.py")
    )
    spec = importlib.util.spec_from_file_location("kan1547_delivery_migration", later)
    assert spec is not None and spec.loader is not None
    kan1547 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kan1547)
    assert module._STATUSES_AFTER == kan1547._STATUSES_BEFORE
    assert kan1547._STATUSES_AFTER == [status.value for status in DeliveryStatus]
    assert module._SLOTS_AFTER == [slot.value for slot in SecretSlot]


def _connection(url, code: str) -> uuid.UUID:
    connection = uuid.uuid4()
    _execute(
        url,
        "INSERT INTO integration_connection (id, version, created_at, updated_at, provider_id, scope, tenant_id, "
        f"display_name, environment, config, enabled, status) SELECT '{connection}', 1, now(), now(), id, 'tenant', "
        f"'{uuid.uuid4()}', '{code}', 'production', '{{}}', true, 'connected' FROM integration_provider "
        f"WHERE provider_code = '{code}'",
    )
    return connection


def test_an_existing_whatsapp_connection_gets_a_verify_token_and_reports_hold_the_downgrade(migrated_url):
    assert _alembic(migrated_url, "downgrade", _BEFORE).returncode == 0
    meta = _connection(migrated_url, "meta_whatsapp")
    twilio = _connection(migrated_url, "twilio")

    up = _alembic(migrated_url, "upgrade", "heads")
    assert up.returncode == 0, up.output[-3000:]

    tokens = dict(
        _execute(
            migrated_url,
            f"SELECT id, webhook_verify_token FROM integration_connection WHERE id IN ('{meta}', '{twilio}')",
        )
    )
    assert tokens[twilio] is None and len(tokens[meta]) == 43
    assert _execute(
        migrated_url,
        "SELECT provider_code, optional_secret_slots FROM integration_provider "
        "WHERE provider_code IN ('twilio', 'meta_whatsapp') ORDER BY provider_code",
    ) == [("meta_whatsapp", ["app_secret"]), ("twilio", [])]

    delivery = uuid.uuid4()
    _execute(
        migrated_url,
        "INSERT INTO integration_message_delivery (id, created_at, updated_at, tenant_id, channel, connection_id, "
        "recipients, body_text, document_type, author_user_id, status, sent_at, status_updated_at) VALUES "
        f"('{delivery}', now(), now(), '{uuid.uuid4()}', 'whatsapp', '{meta}', '[\"+41790000218\"]', 'Hallo', "
        f"'offer', '{uuid.uuid4()}', 'read', now(), now())",
        "INSERT INTO integration_secret_ref (id, created_at, updated_at, connection_id, slot, secret_ref) VALUES "
        f"('{uuid.uuid4()}', now(), now(), '{meta}', 'app_secret', 'ref/app')",
    )
    refused = _alembic(migrated_url, "downgrade", _BEFORE)
    assert refused.returncode != 0
    assert "1 delivery record(s) hold a reported status and 1 'app_secret'" in refused.output

    _execute(
        migrated_url,
        f"DELETE FROM integration_message_delivery WHERE id = '{delivery}'",
        "DELETE FROM integration_secret_ref WHERE slot = 'app_secret'",
        f"DELETE FROM integration_connection WHERE id IN ('{meta}', '{twilio}')",
    )
    assert _alembic(migrated_url, "downgrade", _BEFORE).returncode == 0
    assert _alembic(migrated_url, "upgrade", "heads").returncode == 0
