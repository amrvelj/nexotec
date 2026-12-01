"""KAN-216 (FR-A-47): the catalogue the migrations seed is the catalogue the
code declares.

`notification_event` is seeded by a platform migration with literal rows (a
migration never reads the application's declaration, which moves on), while
`app/platform/identity/services/notification_catalogue.py` is what call sites name
and what the test schema is seeded from (`tests/conftest.py`). A module that
registers an event in one and forgets the other fails here: in production
`notify` would refuse the code, or a row would exist that nothing renders.

Runs `alembic upgrade heads` on a throwaway database next to the test
database, as `tests/test_migrated_enum_checks.py` does.
"""

import os
import pathlib
import subprocess
import sys
import uuid

import psycopg
import pytest
from sqlalchemy import create_engine, text

from app.platform.identity.services.notification_catalogue import CATALOGUE
from scripts.check_concurrent_alembic_upgrade import UPGRADE_TIMEOUT_S, libpq_url, sqlalchemy_url_for

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")


@pytest.fixture(scope="module")
def migrated_url():
    base = os.environ["DMS_TEST_DATABASE_URL"]
    name = "dms_kan216_" + uuid.uuid4().hex[:12]
    admin_url = libpq_url(base, "postgres")
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    try:
        url = sqlalchemy_url_for(base, name)
        upgrade = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "heads"],
            cwd=_REPO_ROOT,
            env=dict(os.environ, DMS_DATABASE_URL=url),
            capture_output=True,
            text=True,
            timeout=UPGRADE_TIMEOUT_S,
            check=False,
        )
        assert upgrade.returncode == 0, upgrade.stderr[-3000:]
        yield url
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _declared() -> set[tuple]:
    return {
        (s.code.value, s.family.value, s.default_timing.value, s.switchable, s.title_key, s.body_key)
        for s in CATALOGUE
    }


def test_the_migrated_catalogue_is_the_declared_one(migrated_url):
    engine = create_engine(migrated_url)
    try:
        with engine.connect() as conn:
            rows = {
                tuple(r)
                for r in conn.execute(
                    text("SELECT code, family, default_timing, switchable, title_key, body_key FROM notification_event")
                )
            }
    finally:
        engine.dispose()
    assert rows == _declared()
    # The security family of v1 (D-A-40, twelve) and the administration family's
    # events: an integration nearing its expiry (KAN-222), a checklist item regressed (KAN-214),
    # a status-page item no longer green (KAN-223), and Google Business Profile's own
    # «Nexotec's connection is interrupted» (KAN-776); the assignment family's first event,
    # a workshop job stopped while the person's clock ran on it (KAN-861).
    # KAN-866: its second, an order's planner bookings released by a decline, a delete or a stop.
    # KAN-814 part 2a: its third, a position a colleague marked done while the person's clock ran on it.
    # KAN-814 part 3b: its fourth, the person's clock corrected by somebody else (decision 81).
    # KAN-815: its fifth, a quality check of an order the person clocked on failed (decision 58).
    assert len(rows) == 21
