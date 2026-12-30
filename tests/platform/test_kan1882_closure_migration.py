"""KAN-1882 migration f18a7c3b9e52 on a throwaway Postgres database, down, up, down and up: the closures
there are become Betriebsferien, and the downgrade takes the extra free days away."""

import os
import uuid

import pytest
from sqlalchemy import create_engine, text

from tests.migration_support import migrated_copy, run_alembic

_BEFORE, _REVISION = "b60d2f8e417a", "f18a7c3b9e52"

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")

_CHECKS = text(
    "SELECT conname FROM pg_constraint WHERE conrelid = 'location_closure'::regclass AND contype = 'c' "
    "AND conname LIKE 'ck_%'"
)
_COLUMNS = text(
    "SELECT column_name, is_nullable, column_default FROM information_schema.columns "
    "WHERE table_name = 'location_closure' AND column_name IN ('kind', 'day_part', 'every_year') ORDER BY 1"
)
_ROWS = text("SELECT reason, kind, day_part, every_year FROM location_closure ORDER BY reason")


def _insert(conn, location_id, reason, first, last, **more):
    names = ["id", "location_id", "reason", "starts_on", "ends_on", *more]
    conn.execute(
        text(
            f"INSERT INTO location_closure ({', '.join(names)}, version, created_at, updated_at) "
            f"VALUES ({', '.join(':' + name for name in names)}, 1, now(), now())"
        ),
        {"id": uuid.uuid4(), "location_id": location_id, "reason": reason, "starts_on": first, "ends_on": last, **more},
    )


def test_existing_closures_become_betriebsferien_and_the_way_back_drops_free_days():
    with migrated_copy() as url:
        run_alembic(url, "downgrade", _BEFORE).expect_ok()
        engine = create_engine(url)
        try:
            with engine.begin() as conn:
                assert conn.execute(_COLUMNS).all() == []
                assert conn.scalars(_CHECKS).all() == ["ck_location_closure_period"]
                site = uuid.uuid4()
                conn.execute(
                    text(
                        "INSERT INTO location (id, tenant_id, name, location_types, is_active, public_page_code, "
                        "version, created_at, updated_at) "
                        "SELECT :id, id, 'Zürich', '[]', true, 'kan1882-page-code-0001', 1, now(), now() "
                        "FROM dealership LIMIT 1"
                    ),
                    {"id": site},
                )
                _insert(conn, site, "Inventar", "2026-12-31", "2026-12-31")
                _insert(conn, site, "Sommer", "2027-07-19", "2027-07-30")

            run_alembic(url, "upgrade", _REVISION).expect_ok()
            ferien = [("Inventar", "company_holidays", "whole", False), ("Sommer", "company_holidays", "whole", False)]
            with engine.begin() as conn:
                assert [tuple(row) for row in conn.execute(_ROWS)] == ferien
                # The defaults were for the rows there were.
                assert [tuple(row) for row in conn.execute(_COLUMNS)] == [
                    ("day_part", "NO", None), ("every_year", "NO", None), ("kind", "NO", None)
                ]
                assert set(conn.scalars(_CHECKS)) == {
                    f"ck_location_closure_{name}"
                    for name in ("period", "kind_enum", "day_part_enum", "company_holidays", "single_day")
                }
                free = {"kind": "extra_free_day", "day_part": "whole", "every_year": False}
                _insert(conn, site, "Berchtoldstag", "2027-01-02", "2027-01-02", **{**free, "every_year": True})
                _insert(conn, site, "Sechseläuten", "2027-04-19", "2027-04-19", **{**free, "day_part": "afternoon"})

            run_alembic(url, "downgrade", _BEFORE).expect_ok()
            with engine.begin() as conn:
                assert conn.scalars(text("SELECT reason FROM location_closure ORDER BY reason")).all() == [
                    "Inventar", "Sommer"
                ]
            run_alembic(url, "upgrade", _REVISION).expect_ok()
            with engine.begin() as conn:
                assert [tuple(row) for row in conn.execute(_ROWS)] == ferien
        finally:
            engine.dispose()
