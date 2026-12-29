"""KAN-1872: «every person's hours from before the migration are unchanged in the planner» —
worktime's d4a6190be27c and planning's 7e3d5f08a1b9, run for real on a throwaway Postgres database.

The old rule is written out here as it stood (one row per working weekday, no row at all: quiet), asked over
a grid of intervals before the upgrade, and the rule of today must give the same answers after it.
"""

from __future__ import annotations

import datetime as dt
import os
import pathlib
import subprocess
import sys
import uuid
from dataclasses import dataclass

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.core.relative_dates import session_zone
from app.planning import reconciliation
from app.planning.services.booking_rules import _working_hours_of, outside_working_hours
from app.planning.services.person_hours import hours_on, pattern_in_force
from app.worktime.public import pattern_states
from tests.migration_support import migrated_copy, run_alembic

_WORKTIME_BEFORE = "5b8e2c91d7f3"
_PLANNING_BEFORE = "8fb1233779c7"
_PLANNING_AFTER = "7e3d5f08a1b9"

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")

T = dt.time
# weekday, starts, ends, second starts, second ends
LUNCH = [(day, T(7, 30), T(12), T(13), T(17)) for day in range(1, 6)]
THROUGH = [(1, T(8), T(16, 30), None, None), (3, T(8), T(16, 30), None, None)]
WEEKEND = [(6, T(0), T(12), None, None), (7, T(18), T(23, 59), None, None)]
# 23:30 UTC on 14 June is already the 15th in Zurich.
LATE = dt.datetime(2026, 6, 14, 23, 30, tzinfo=dt.UTC)
NOON = dt.datetime(2026, 6, 1, 12, tzinfo=dt.UTC)


@dataclass(frozen=True)
class Seeded:
    resource_id: uuid.UUID
    tenant_id: uuid.UUID
    user_id: uuid.UUID
    label: str
    created_at: dt.datetime
    week: list


def _seed(engine) -> list[Seeded]:
    one, two, shared = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    people = [
        (one, shared, "Lea Meier", NOON, LUNCH, True),
        (two, shared, "Lea Meier", NOON, THROUGH, True),  # the same user in two Betriebe
        (one, uuid.uuid4(), "Ivo Nacht", LATE, WEEKEND, True),
        (one, uuid.uuid4(), "Max Muster", NOON, [], True),  # no hours entered
        (one, uuid.uuid4(), "Eva Weg", NOON, LUNCH[:3], False),  # deactivated in the planner
    ]
    seeded = []
    with engine.begin() as conn:
        for tenant, user, label, created_at, week, active in people:
            resource = uuid.uuid4()
            conn.execute(
                text(
                    "INSERT INTO planning_resource (id, tenant_id, kind, location_id, location_label, "
                    "location_label_refreshed_at, user_id, user_label, user_label_refreshed_at, is_active, sort_order, "
                    "version, created_at, updated_at) VALUES (:id, :tenant, 'person', :location, 'Hauptsitz', now(), "
                    ":user, :label, now(), :active, 0, 1, :created, :created)"
                ),
                {"id": resource, "tenant": tenant, "location": uuid.uuid4(), "user": user, "label": label,
                 "active": active, "created": created_at},
            )
            for weekday, starts, ends, second_starts, second_ends in week:
                conn.execute(
                    text(
                        "INSERT INTO planning_working_hours (id, tenant_id, resource_id, weekday, starts_at, ends_at, "
                        "second_starts_at, second_ends_at) VALUES (:id, :tenant, :resource, :weekday, :a, :b, :c, :d)"
                    ),
                    {"id": uuid.uuid4(), "tenant": tenant, "resource": resource, "weekday": weekday, "a": starts,
                     "b": ends, "c": second_starts, "d": second_ends},
                )
            seeded.append(Seeded(resource, tenant, user, label, created_at, week))
        conn.execute(
            text(
                "INSERT INTO planning_resource (id, tenant_id, kind, location_id, location_label, "
                "location_label_refreshed_at, name, is_active, sort_order, version, created_at, updated_at) "
                "VALUES (:id, :tenant, 'workplace', :location, 'Hauptsitz', now(), 'Lift', true, 0, 1, now(), now())"
            ),
            {"id": uuid.uuid4(), "tenant": one, "location": uuid.uuid4()},
        )
    return seeded


def _old_rule(week: list, starts_at: dt.datetime, ends_at: dt.datetime) -> bool:
    """`outside_working_hours` before KAN-1872."""

    if not week:
        return False
    zone = session_zone()
    by_weekday = {row[0]: row for row in week}

    def instant(day: dt.date, at: dt.time) -> dt.datetime:
        return dt.datetime.combine(day, at, tzinfo=zone).astimezone(dt.UTC)

    day = starts_at.astimezone(zone).date()
    while True:
        next_start = instant(day + dt.timedelta(days=1), T(0))
        start, end = max(starts_at, instant(day, T(0))), min(ends_at, next_start)
        if start < end:
            row = by_weekday.get(day.isoweekday())
            if row is None:
                return True
            intervals = [(row[1], row[2])] + ([(row[3], row[4])] if row[3] is not None else [])
            if not any(instant(day, a) <= start and end <= instant(day, b) for a, b in intervals):
                return True
        if next_start >= ends_at:
            return False
        day += dt.timedelta(days=1)


def _grid(week: list) -> list[tuple[dt.datetime, dt.datetime]]:
    """Intervals between every boundary of the week, 15 minutes either side, on a plain week, on the
    weeks of both clock changes, and across midnight. All after the resources were created: before
    that day no pattern is in force, and the planner is quiet."""

    zone = session_zone()
    quarter = dt.timedelta(minutes=15)
    times = sorted({at for row in week for at in row[1:] if at is not None} | {T(1, 30), T(9), T(12)})
    grid = []
    for monday in (dt.date(2026, 6, 22), dt.date(2026, 10, 19), dt.date(2027, 3, 22)):
        for offset in range(8):
            day = monday + dt.timedelta(days=offset)
            points = sorted(
                dt.datetime.combine(day, at, tzinfo=zone).astimezone(dt.UTC) + shift
                for at in times
                for shift in (-quarter, dt.timedelta(0), quarter)
            )
            grid += [(a, b) for i, a in enumerate(points) for b in points[i + 1 :] if a < b]
            midnight = dt.datetime.combine(day, T(0), tzinfo=zone).astimezone(dt.UTC)
            grid += [(midnight - 2 * quarter, midnight + quarter), (midnight, midnight + quarter)]
    return grid


def _old_rows(engine) -> set[tuple]:
    with engine.connect() as conn:
        return {
            tuple(row)
            for row in conn.execute(
                text(
                    "SELECT tenant_id, resource_id, weekday, starts_at, ends_at, second_starts_at, second_ends_at "
                    "FROM planning_working_hours"
                )
            )
        }


@pytest.fixture()
def before():
    """The database as it stood before the move, with people in it."""

    with migrated_copy() as url:
        engine = create_engine(url)
        try:
            # Taking worktime's copy back takes planning's revision back first.
            run_alembic(url, "downgrade", f"worktime@{_WORKTIME_BEFORE}").expect_ok()
            yield url, engine, _seed(engine)
        finally:
            engine.dispose()


def test_every_persons_hours_are_unchanged_in_the_planner(before, monkeypatch):
    url, engine, people = before
    grids = {person.resource_id: _grid(person.week) for person in people}
    old = {p.resource_id: [_old_rule(p.week, a, b) for a, b in grids[p.resource_id]] for p in people}
    assert {True, False} <= set(old[people[0].resource_id]), "the grid asks inside and outside"

    run_alembic(url, "upgrade", "heads").expect_ok()

    monkeypatch.setattr(reconciliation, "_OUTBOX_LAG_GRACE", dt.timedelta(hours=-1))  # nothing is in flight
    with Session(engine) as db:
        for person in people:
            patterns = _working_hours_of(db, person.tenant_id, [person.resource_id])[person.resource_id]
            new = [outside_working_hours(patterns, a, b) for a, b in grids[person.resource_id]]
            assert new == old[person.resource_id], person.label
            if not person.week:
                assert patterns == []
                continue
            [pattern] = patterns
            assert pattern.valid_from == person.created_at.astimezone(session_zone()).date()
            assert pattern_in_force(patterns, pattern.valid_from - dt.timedelta(days=1)) is None
            week = [hours_on(pattern, dt.date(2026, 6, 15) + dt.timedelta(days=n)) for n in range(7)]
            assert [
                (d.weekday, d.starts_at, d.ends_at, d.second_starts_at, d.second_ends_at) for d in week if d is not None
            ] == person.week

        # The owner and the planner's copy hold the same, and nothing was said or recorded as a change.
        states = {(s.tenant_id, s.user_id): s for s in pattern_states(db)}
        assert set(states) == {(p.tenant_id, p.user_id) for p in people if p.week}
        assert reconciliation._hours_unlike_the_owners(db) == []
        assert reconciliation._people_without_their_hours(db) == []
        assert db.execute(
            text("SELECT count(*), min(user_label), max(user_label) FROM worktime_person WHERE version = 1")
        ).one() == (4, "Eva Weg", "Lea Meier")
        assert db.scalars(text("SELECT DISTINCT stamps FROM worktime_pattern")).all() == [True]
        for table in ("outbox_message", "audit_event"):
            assert db.scalar(text(f"SELECT count(*) FROM {table} WHERE tenant_id = :t"), {"t": people[0].tenant_id}) == 0


def test_the_way_back_and_up_again(before):
    url, engine, people = before
    rows = _old_rows(engine)
    assert len(rows) == sum(len(person.week) for person in people)
    for targets in ([f"worktime@{_WORKTIME_BEFORE}"], [f"planning@{_PLANNING_BEFORE}", f"worktime@{_WORKTIME_BEFORE}"]):
        run_alembic(url, "upgrade", "heads").expect_ok()
        for target in targets:
            run_alembic(url, "downgrade", target).expect_ok()
            assert _old_rows(engine) == rows, target
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM worktime_person")) == 0
    # Planning alone, back and forward again over worktime's copy, which stays.
    run_alembic(url, "upgrade", "heads").expect_ok()
    run_alembic(url, "downgrade", f"planning@{_PLANNING_BEFORE}").expect_ok()
    assert _old_rows(engine) == rows
    run_alembic(url, "upgrade", "heads").expect_ok()
    with engine.connect() as conn:
        kept = conn.scalar(text("SELECT count(*) FROM worktime_person"))
        assert kept == conn.scalar(text("SELECT count(*) FROM planning_person_hours")) > 0


def test_the_way_back_keeps_the_hours_in_force_today(before):
    """Of a person whose pattern changed since: today's, week 1; not the one to come."""

    url, engine, people = before
    lea = people[0]
    run_alembic(url, "upgrade", "heads").expect_ok()
    day = ('{"week": %d, "weekday": %d, "startsAt": "09:00:00", "endsAt": "10:00:00", "secondStartsAt": null, '
           '"secondEndsAt": null}')
    pattern = '{"validFrom": "%s", "weekOneStartsOn": "2026-01-05", "twoWeeks": true, "days": [%s]}'
    patterns = "[" + ", ".join(
        [
            pattern % ("2099-01-01", day % (1, 5)),
            pattern % ("2026-01-05", day % (1, 1)),
            pattern % ("2026-02-02", ", ".join([day % (1, 2), day % (2, 3)])),
        ]
    ) + "]"
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE planning_person_hours SET patterns = CAST(:p AS json) WHERE tenant_id = :t AND user_id = :u"),
            {"p": patterns, "t": lea.tenant_id, "u": lea.user_id},
        )
    run_alembic(url, "downgrade", f"planning@{_PLANNING_BEFORE}").expect_ok()
    assert {row[2:] for row in _old_rows(engine) if row[1] == lea.resource_id} == {(2, T(9), T(10), None, None)}


def test_an_offline_script_copies_before_it_drops():
    run = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", f"{_PLANNING_BEFORE}:{_PLANNING_AFTER}", "--sql"],
        cwd=pathlib.Path(__file__).resolve().parents[2],
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert run.returncode == 0, run.stderr[-3000:]
    order = [
        run.stdout.index(step)
        for step in (
            "INSERT INTO worktime_pattern_day", "INSERT INTO planning_person_hours", "DROP TABLE planning_working_hours",
        )
    ]
    assert order == sorted(order)
