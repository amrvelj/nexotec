"""KAN-817 migration 5b1e9c7d2a40, run for real on a throwaway Postgres database: the upgrade
adds the departure's columns and the check that holds a departure and its kind together; the
downgrade drops them and keeps `departed_at` (KAN-813's column); upgrading again marks such a
departed stay a handover instead of failing on the check."""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import uuid

import psycopg
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from scripts.check_concurrent_alembic_upgrade import UPGRADE_TIMEOUT_S, libpq_url, sqlalchemy_url_for
from tests.aftersales.service_order_support import insert_order

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_BEFORE = "126e0dd0693e"  # the aftersales head before KAN-817
_AFTER = "5b1e9c7d2a40"

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")


def _alembic(url: str, *args: str) -> None:
    run = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=_REPO_ROOT,
        env=dict(os.environ, DMS_DATABASE_URL=url),
        capture_output=True,
        text=True,
        timeout=UPGRADE_TIMEOUT_S,
        check=False,
    )
    assert run.returncode == 0, run.stderr[-3000:]


@pytest.fixture
def scratch_url():
    base = os.environ["DMS_TEST_DATABASE_URL"]
    name = "dms_kan817_" + uuid.uuid4().hex[:12]
    admin_url = libpq_url(base, "postgres")
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    try:
        yield sqlalchemy_url_for(base, name)
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _columns(engine) -> set[str]:
    with engine.connect() as conn:
        return set(
            conn.scalars(
                text("SELECT column_name FROM information_schema.columns WHERE table_name = 'service_stay'")
            )
        )


def _insert_stay(engine, *, departed: bool) -> uuid.UUID:
    stay_id = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO service_stay (id, tenant_id, vehicle_id, vehicle_label, vehicle_label_refreshed_at, "
                "location_id, location_label, location_label_refreshed_at, arrived_at, arrival_channel, "
                "arrival_mileage, departed_at, created_at, updated_at) VALUES (:id, :tenant, :vehicle, 'VW', now(), "
                ":location, 'Aarau', now(), now() - interval '1 hour', 'desk', 1, "
                + ("now()" if departed else "NULL")
                + ", now(), now())"
            ),
            {"id": stay_id, "tenant": uuid.uuid4(), "vehicle": uuid.uuid4(), "location": uuid.uuid4()},
        )
    return stay_id


def test_the_departure_columns_come_and_go_and_a_round_trip_keeps_the_check(scratch_url):
    _alembic(scratch_url, "upgrade", "heads")
    engine = create_engine(scratch_url)
    try:
        # The order through today's model, at the heads (KAN-862's later migration adds a column of the
        # order's); it has its record, so that migration's downgrade keeps it.
        with Session(engine) as session:
            order_id = insert_order(session, tenant_id=uuid.uuid4(), contact_id=uuid.uuid4(), vehicle_id=uuid.uuid4())
        _alembic(scratch_url, "downgrade", f"aftersales@{_BEFORE}")
        assert "departure_kind" not in _columns(engine)
        departed = _insert_stay(engine, departed=True)
        running = _insert_stay(engine, departed=False)
        festhalten = _insert_stay(engine, departed=True)
        with engine.begin() as conn:
            conn.execute(text("UPDATE service_order SET state = 'cancelled' WHERE id = :id"), {"id": order_id})
            conn.execute(
                text("INSERT INTO service_order_stay (id, tenant_id, service_order_id, stay_id, joined_at, created_at, "
                     "updated_at) VALUES (:id, :tenant, :order, :stay, now(), now(), now())"),
                {"id": uuid.uuid4(), "tenant": uuid.uuid4(), "order": order_id, "stay": festhalten},
            )

        _alembic(scratch_url, "upgrade", f"aftersales@{_AFTER}")
        assert {"departure_kind", "taken_by_kind", "taken_by_name", "departure_record"} <= _columns(engine)
        with engine.connect() as conn:
            kinds = dict(conn.execute(text("SELECT id, departure_kind FROM service_stay")).all())
        # A departure that lost its kind in the downgrade gets it back: a stay all of whose orders
        # are cancelled left by «festhalten», any other by a handover; a running stay has none.
        assert kinds == {departed: "handover", running: None, festhalten: "cancelled_order"}
        with engine.begin() as conn, pytest.raises(Exception, match="ck_service_stay_departure_kind"):
            conn.execute(text("UPDATE service_stay SET departed_at = now() WHERE id = :id"), {"id": running})
    finally:
        engine.dispose()
