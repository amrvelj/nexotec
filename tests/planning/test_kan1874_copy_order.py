"""KAN-1874 (ADR-522 (4)): planning's copies of the breaks and the absences end in the owner's newest state
whatever order the facts arrive in, and the same version repairs a damaged copy."""

import datetime as dt
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import sessionmaker

from app.core.outbox_model import OutboxMessage
from app.core.person_day import DayPart, Period
from app.planning.consumers import handle_absence_message, handle_break_changed_message
from app.planning.models.fixed_break import FixedBreak
from app.planning.models.person_absence import CopiedAbsenceState, PersonAbsence
from app.planning.services.fixed_breaks import apply_break
from app.planning.services.person_absences import AbsenceCopy, apply_absence, copy_of
from app.worktime.models.absence import AbsenceState
from tests.postgres_only import ROW_LOCKS
from tests.worktime_support import absence_payload, break_payload

TENANT, PERSON, RECORD = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
REQUESTED, APPROVED = CopiedAbsenceState.REQUESTED, CopiedAbsenceState.APPROVED
WITHDRAWN = CopiedAbsenceState.WITHDRAWN


def _absence(db, version, state="approved", tenant=TENANT, **period):
    found = apply_absence(
        db, dealership_id=tenant, payload=absence_payload(PERSON, RECORD, version, state, **period)
    )
    db.commit()
    return found


def _held(db) -> PersonAbsence:
    db.expire_all()
    return db.scalars(select(PersonAbsence).where(PersonAbsence.tenant_id == TENANT)).one()


def test_the_states_of_an_absence_are_the_owners():
    assert {state.value for state in CopiedAbsenceState} == {state.value for state in AbsenceState}


def test_a_withdrawn_absence_stays_so_when_its_approval_arrives_late(db_session):
    """Cancelled before approved: the row is there from the first fact, and the older one changes nothing."""

    _, after = _absence(db_session, 3, "withdrawn")
    assert after.state is WITHDRAWN
    for version, state in ((2, "approved"), (1, "requested")):
        assert _absence(db_session, version, state, lastDay="2027-05-20") == (None, None)
    row = _held(db_session)
    assert (row.source_version, row.state, row.last_day) == (3, WITHDRAWN, dt.date(2027, 5, 7))


def test_a_newer_fact_replaces_the_whole_absence_and_says_what_stood_before(db_session):
    before, first = _absence(db_session, 1, "requested", everyone=False)
    assert before is None
    label = {"name": "Ferien", "nameTranslations": {"fr": "Vacances"}, "colour": "green"}
    assert first == AbsenceCopy(
        RECORD, PERSON, REQUESTED, Period(dt.date(2027, 5, 6), dt.date(2027, 5, 7)), label, None
    )
    before, after = _absence(
        db_session, 2, firstDay="2027-05-03", lastDay="2027-05-28", weekdays=[1, 3], excludedDays=["2027-05-12"],
        part="hours", startsAt="13:00:00", endsAt="15:30:00",
    )
    assert before == first
    series = Period(
        dt.date(2027, 5, 3), dt.date(2027, 5, 28), 0b101, frozenset({dt.date(2027, 5, 12)}), DayPart.HOURS,
        dt.time(13), dt.time(15, 30),
    )
    assert after == AbsenceCopy(RECORD, PERSON, APPROVED, series, label, label)
    assert copy_of(_held(db_session)) == after


def test_the_same_version_repairs_a_damaged_absence(db_session):
    _absence(db_session, 2)
    db_session.execute(update(PersonAbsence).values(state=WITHDRAWN, first_day=dt.date(2027, 5, 7)))
    db_session.commit()
    before, after = _absence(db_session, 2)
    assert (before.state, after.state) == (WITHDRAWN, APPROVED)
    assert _held(db_session).first_day == dt.date(2027, 5, 6)


def test_a_label_closed_since_is_no_longer_held_for_everybody(db_session):
    _absence(db_session, 1)
    _absence(db_session, 2, everyone=False)
    assert _held(db_session).everyone_label is None
    assert db_session.scalar(text("SELECT count(*) FROM planning_absence WHERE everyone_label IS NULL")) == 1


def _break(db, version, tenant=TENANT, **fields):
    applied = apply_break(db, dealership_id=tenant, payload=break_payload(RECORD, version, **fields))
    db.commit()
    return applied


def _held_break(db) -> FixedBreak:
    db.expire_all()
    return db.scalars(select(FixedBreak).where(FixedBreak.tenant_id == TENANT)).one()


def test_a_removed_break_stays_removed_when_an_older_fact_arrives_late(db_session):
    assert _break(db_session, 3, removed=True)
    assert not _break(db_session, 2, name="Pause")
    row = _held_break(db_session)
    assert (row.source_version, row.removed, row.name) == (3, True, "Znüni")


def test_a_newer_or_the_same_break_replaces_every_field(db_session):
    seat = uuid.uuid4()
    _break(db_session, 1)
    changed = {
        "name": "Mittag", "startsAt": "12:00:00", "endsAt": "13:00:00", "weekdays": [1, 7], "locationId": str(seat),
        "countsAsWorkingTime": True,
    }

    def held():
        row = _held_break(db_session)
        return (row.source_version, row.removed, row.name, row.starts_at, row.ends_at, row.weekdays, row.location_id,
                row.counts_as_working_time)

    assert held() == (1, False, "Znüni", dt.time(9), dt.time(9, 20), 0b0011111, None, False)
    assert _break(db_session, 2, **changed)
    wanted = (2, False, "Mittag", dt.time(12), dt.time(13), 0b1000001, seat, True)
    assert held() == wanted
    db_session.execute(update(FixedBreak).values(weekdays=127, location_id=None))
    db_session.commit()
    assert _break(db_session, 2, **changed)
    assert held() == wanted


def test_the_copies_are_kept_per_betrieb(db_session):
    other = uuid.uuid4()
    _absence(db_session, 1)
    _absence(db_session, 9, "withdrawn", tenant=other)
    _break(db_session, 1)
    _break(db_session, 9, tenant=other, removed=True)
    assert (_held(db_session).source_version, _held_break(db_session).source_version) == (1, 1)


@pytest.mark.parametrize(
    ("handler", "payload", "error"),
    [
        (handle_absence_message, absence_payload(PERSON, RECORD, 2, "on_holiday"), ValueError),
        (handle_absence_message, absence_payload(PERSON, RECORD, 2, lastDay="2027-05-01"), ValueError),
        (handle_absence_message, {"absenceId": str(RECORD)}, KeyError),
        (handle_break_changed_message, break_payload(RECORD, 2, weekdays=[]), ValueError),
        (handle_break_changed_message, {"breakId": str(RECORD)}, KeyError),
    ],
)
def test_a_fact_that_is_none_fails_and_leaves_the_copy(db_session, handler, payload, error):
    _absence(db_session, 1)
    _break(db_session, 1)
    message = OutboxMessage(id=uuid.uuid4(), event_type="worktime.x", tenant_id=TENANT, payload=payload)
    with pytest.raises(error):
        handler(db_session, message)
    db_session.rollback()
    message.tenant_id = None
    with pytest.raises(ValueError, match="has no tenant_id"):
        handler(db_session, message)
    assert (_held(db_session).source_version, _held_break(db_session).source_version) == (1, 1)


@ROW_LOCKS
def test_of_two_facts_at_once_the_older_never_wins(engine, db_session):
    """Without the lock the older one reads the copy before the newer one is committed, and overwrites it."""

    _absence(db_session, 1, "requested")
    newer, older = sessionmaker(bind=engine)(), sessionmaker(bind=engine)()
    try:
        apply_absence(newer, dealership_id=TENANT, payload=absence_payload(PERSON, RECORD, 3, "withdrawn"))
        backend = older.scalar(text("SELECT pg_backend_pid()"))
        with ThreadPoolExecutor(max_workers=1) as pool:
            late = pool.submit(
                apply_absence, older, dealership_id=TENANT, payload=absence_payload(PERSON, RECORD, 2)
            )
            try:
                _until_it_waits(db_session, backend)
            finally:
                newer.commit()
            assert late.result(timeout=10) == (None, None)
        older.commit()
    finally:
        for session in (newer, older):
            session.rollback()
            session.close()
    row = _held(db_session)
    assert (row.source_version, row.state) == (3, WITHDRAWN)


def _until_it_waits(db, backend: int) -> None:
    for _ in range(100):
        waits = db.scalar(text("SELECT wait_event_type = 'Lock' FROM pg_stat_activity WHERE pid = :pid"), {"pid": backend})
        db.rollback()
        if waits:
            return
        time.sleep(0.05)
    pytest.fail("the second fact did not wait for the first")
