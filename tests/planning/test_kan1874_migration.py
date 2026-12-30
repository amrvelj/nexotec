"""KAN-1874: planning's 91d4e6b2c7f0 back and forward again, on a throwaway Postgres database: a mark or an
overruled warning of an absent person has no place before it, and everything else stays."""

import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from tests.migration_support import migrated_copy, run_alembic

_BEFORE = "7e3d5f08a1b9"

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")

_RESOURCE = """
INSERT INTO planning_resource (id, tenant_id, kind, location_id, location_label, location_label_refreshed_at, user_id,
    user_label, user_label_refreshed_at, is_active, sort_order, version, created_at, updated_at)
VALUES (:id, :tenant, 'person', :any, 'Hauptsitz', now(), :any, 'Nico Baumann', now(), true, 0, 1, now(), now())
"""
_BOOKING = """
INSERT INTO planning_booking (id, tenant_id, kind, status, starts_at, ends_at, reference_type, reference_id,
    reference_label, reference_label_refreshed_at, replan_cause, replan_since, replan_caused_by_resource_id, version,
    created_at, updated_at)
VALUES (:id, :tenant, 'drop_off', 'booked', now(), now() + interval '1 hour', 'aftersales.order', :any, 'SO-1', now(),
    :cause, now(), :resource, 3, now(), now())
"""
_WARNING = """
INSERT INTO planning_overruled_warning (id, tenant_id, booking_id, code, resource_id, change, booked_starts_at,
    booked_ends_at, overruled_by, overruled_by_name, overruled_at)
VALUES (:id, :tenant, :booking, :code, :resource, 'booked', now(), now() + interval '1 hour', :any, 'Anna Chef', now())
"""


@pytest.fixture()
def migrated():
    with migrated_copy() as url:
        engine = create_engine(url)
        try:
            yield url, engine
        finally:
            engine.dispose()


def _seed(engine) -> dict[str, uuid.UUID]:
    ids = {name: uuid.uuid4() for name in ("tenant", "any", "resource", "absent", "moved")}
    shared = {"tenant": ids["tenant"], "any": ids["any"]}
    with engine.begin() as conn:
        conn.execute(text(_RESOURCE), {**shared, "id": ids["resource"]})
        for name, cause in (("absent", "person_absent"), ("moved", "resource_moved")):
            conn.execute(
                text(_BOOKING), {**shared, "id": ids[name], "cause": cause, "resource": ids["resource"]}
            )
            for code in ("person_absent", "outside_working_hours"):
                conn.execute(
                    text(_WARNING),
                    {**shared, "id": uuid.uuid4(), "booking": ids[name], "code": code, "resource": ids["resource"]},
                )
    return ids


def _marks(engine) -> dict[uuid.UUID, tuple]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT id, status, replan_cause, replan_since IS NULL, replan_caused_by_resource_id FROM planning_booking")
        )
        return {row[0]: tuple(row[1:]) for row in rows}


def _codes(engine) -> list[str]:
    with engine.connect() as conn:
        return list(conn.scalars(text("SELECT code FROM planning_overruled_warning ORDER BY code")))


def test_the_way_back_clears_what_an_absence_marked_and_keeps_the_rest(migrated):
    url, engine = migrated
    ids = _seed(engine)
    assert _marks(engine)[ids["absent"]] == ("booked", "person_absent", False, ids["resource"])

    run_alembic(url, "downgrade", f"planning@{_BEFORE}").expect_ok()
    kept = {ids["absent"]: ("booked", None, True, None), ids["moved"]: ("booked", "resource_moved", False, ids["resource"])}
    assert _marks(engine) == kept
    assert _codes(engine) == ["outside_working_hours"] * 2
    with pytest.raises(IntegrityError):
        _seed(engine)
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT to_regclass('planning_absence') IS NULL AND to_regclass('planning_break') IS NULL"))

    run_alembic(url, "upgrade", "heads").expect_ok()
    assert _marks(engine) == kept
    _seed(engine)


def test_a_mark_of_an_absence_names_the_person(migrated):
    _, engine = migrated
    ids = _seed(engine)
    with pytest.raises(IntegrityError, match="ck_planning_booking_replan"), engine.begin() as conn:
        conn.execute(
            text("UPDATE planning_booking SET replan_caused_by_resource_id = NULL WHERE id = :id"), {"id": ids["absent"]}
        )
