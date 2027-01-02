"""KAN-1876: two taps at once, each in a session of its own, are one «Kommen» and one «Gehen». On Postgres."""

import datetime as dt
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.worktime.models.presence import PresenceSource, WorktimePresence
from app.worktime.services.clock import now
from app.worktime.services.stamps import Direction, stamp
from tests.postgres_only import ROW_LOCKS
from tests.race_support import LOCK_WAIT_SECONDS, wait_until_a_backend_waits_on_a_lock
from tests.worktime_support import add_pattern, add_person, presence

pytestmark = ROW_LOCKS

DESKTOP, PHONE = PresenceSource.DESKTOP, PresenceSource.PHONE


@pytest.fixture()
def person(db_session):
    person = add_person(db_session, uuid.uuid4(), uuid.uuid4())
    add_pattern(db_session, person, valid_from=dt.date(2026, 1, 1))
    db_session.commit()
    return person


def _all(db) -> list[WorktimePresence]:
    db.expire_all()
    return list(db.scalars(select(WorktimePresence)))


@pytest.mark.parametrize("direction", list(Direction))
def test_the_second_tap_waits_for_the_first_and_finds_what_it_wrote(engine, db_session, person, direction):
    who = {"dealership_id": person.tenant_id, "user_id": person.user_id, "direction": direction}
    if direction is Direction.GO:
        row = stamp(db_session, **{**who, "direction": Direction.COME}, source=PHONE).presence
        db_session.commit()
        who["presence_id"] = row.id
    phone, desktop = sessionmaker(bind=engine)(), sessionmaker(bind=engine)()
    try:
        if direction is Direction.GO:
            # The desktop has the open presence in its session already: it must read it afresh.
            shown = desktop.get(WorktimePresence, row.id)
            assert shown.ended_at is None
        first = stamp(phone, **who, source=PHONE)
        with ThreadPoolExecutor(max_workers=1) as pool:
            tapped = pool.submit(stamp, desktop, **who, source=DESKTOP)
            try:
                wait_until_a_backend_waits_on_a_lock(engine, "the second tap did not wait for the first")
            finally:
                phone.commit()
            second = tapped.result(timeout=LOCK_WAIT_SECONDS)
        desktop.commit()
        assert (first.written, second.written) == (True, False)
        assert first.presence.id == second.presence.id
        assert second.presence.ended_at == first.presence.ended_at
    finally:
        for session in (phone, desktop):
            session.rollback()
            session.close()
    [row] = _all(db_session)
    assert row.start_source is PHONE
    assert row.end_source is (PHONE if direction is Direction.GO else None)


def test_eight_taps_at_the_same_moment_open_one_presence(engine, db_session, person):
    taps = 8
    together = threading.Barrier(taps, timeout=LOCK_WAIT_SECONDS)
    open_session = sessionmaker(bind=engine)

    def tap(number: int) -> tuple[uuid.UUID, bool]:
        with open_session() as db:
            together.wait()
            found = stamp(
                db, dealership_id=person.tenant_id, user_id=person.user_id, direction=Direction.COME,
                source=PHONE if number % 2 else DESKTOP,
            )
            result = (found.presence.id, found.written)
            db.commit()
            return result

    with ThreadPoolExecutor(max_workers=taps) as pool:
        answers = list(pool.map(tap, range(taps)))

    [row] = _all(db_session)
    assert {presence_id for presence_id, _ in answers} == {row.id}
    assert sum(written for _, written in answers) == 1


def test_past_every_service_the_database_refuses_a_second_open_presence(db_session, person):
    at = now()
    db_session.add(presence(person, at))
    db_session.commit()
    db_session.add(presence(person, at))
    with pytest.raises(IntegrityError, match="uq_worktime_presence_open"):
        db_session.flush()
    db_session.rollback()
