"""KAN-1339 migration 7d1f4b9e2c36, run for real on a throwaway Postgres database: an environment
that already holds vehicle records starts with the first fill still to come, so its list falls back to
the group's own rows; an empty one has nothing to fill, and says so."""

import os
import uuid

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from app.vehicle.services.group_vehicle import group_vehicle_fill_recorded
from tests.migration_support import migrated_copy, run_alembic
from tests.vin_support import unique_vin

_BEFORE = "5b2d9e8c4f17"  # the vehicle head before KAN-1339
_AFTER = "7d1f4b9e2c36"

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")


def test_only_an_environment_without_a_vehicle_starts_as_filled():
    with migrated_copy() as url:
        engine = create_engine(url)
        try:
            with Session(engine) as session:
                assert group_vehicle_fill_recorded(session)

            run_alembic(url, "downgrade", f"vehicle@{_BEFORE}").expect_ok()
            assert not {"vehicle_group_vehicle", "vehicle_group_vehicle_fill"} & set(inspect(engine).get_table_names())
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO vehicle_mdm (id, vin, identifier_kind, vehicle_number, catalogue_match_status, "
                        "vehicle_status, version, created_at, updated_at) VALUES (:id, :vin, 'vin', 'F-133901', "
                        "'unverified', 'active', 1, now(), now())"
                    ),
                    {"id": uuid.uuid4(), "vin": unique_vin()},
                )
            run_alembic(url, "upgrade", f"vehicle@{_AFTER}").expect_ok()

            with Session(engine) as session:
                assert not group_vehicle_fill_recorded(session)
        finally:
            engine.dispose()
