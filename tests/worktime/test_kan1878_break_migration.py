"""KAN-1878: the breaks there are get their first state, and the migration goes back and forth."""

import datetime as dt
import uuid

from sqlalchemy import create_engine, text

from tests.migration_support import migrated_copy, run_alembic
from tests.postgres_only import POSTGRES_SQL

pytestmark = POSTGRES_SQL

_BEFORE = "worktime@5e8b20d7c4f3"
_BREAK = (
    "INSERT INTO worktime_break (id, tenant_id, name, starts_at, ends_at, weekdays, location_id, location_label, "
    "location_label_refreshed_at, counts_as_working_time, version, created_at, updated_at) VALUES "
    "(:id, :tenant, :name, '09:00', '09:20', 31, :location, :label, :at, :paid, :version, now(), now())"
)
_STATES = (
    "SELECT break_id, tenant_id, version, valid_from, removed, name, starts_at, ends_at, weekdays, location_id, "
    "counts_as_working_time FROM worktime_break_state ORDER BY name"
)


def test_existing_breaks_hold_since_ever_and_a_removed_one_does_not_come_back():
    tenant, seat = uuid.uuid4(), uuid.uuid4()
    znueni, zvieri = uuid.uuid4(), uuid.uuid4()
    with migrated_copy() as url:
        engine = create_engine(url)
        try:
            run_alembic(url, "downgrade", _BEFORE).expect_ok()
            with engine.begin() as db:
                now = dt.datetime.now(dt.UTC)
                everywhere = {"location": None, "label": None, "at": None, "paid": False, "version": 1}
                here = {"location": seat, "label": "Zürich", "at": now, "paid": True, "version": 4}
                db.execute(text(_BREAK), {"id": znueni, "tenant": tenant, "name": "Znüni", **everywhere})
                db.execute(text(_BREAK), {"id": zvieri, "tenant": tenant, "name": "Zvieri", **here})
            run_alembic(url, "upgrade", "heads").expect_ok()
            ever, nine, twenty = dt.date(1900, 1, 1), dt.time(9), dt.time(9, 20)
            first = [
                (znueni, tenant, 1, ever, False, "Znüni", nine, twenty, 31, None, False),
                (zvieri, tenant, 4, ever, False, "Zvieri", nine, twenty, 31, seat, True),
            ]
            with engine.begin() as db:
                assert [tuple(row) for row in db.execute(text(_STATES))] == first
                db.execute(text("UPDATE worktime_break SET removed_at = now(), version = 5 WHERE id = :id"), {"id": zvieri})
            run_alembic(url, "downgrade", _BEFORE).expect_ok()
            with engine.connect() as db:
                assert db.execute(text("SELECT id FROM worktime_break")).scalars().all() == [znueni]
                left = "SELECT count(*) FROM pg_proc WHERE proname LIKE 'worktime_break%refuse_change'"
                assert db.execute(text(left)).scalar() == 0
            run_alembic(url, "upgrade", "heads").expect_ok()
            with engine.connect() as db:
                assert [tuple(row) for row in db.execute(text(_STATES))] == first[:1]
        finally:
            engine.dispose()
