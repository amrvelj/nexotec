"""KAN-1872 (ADR-522 (1)): worktime's seams. Its nightly reconciliation names each platform id
that names nothing, and its two label copies follow a rename within a day under the shared rules of
`.claude/rules/events-worker.md`. On Postgres."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app import worker
from app.core.daily_scheduler import _REGISTRY, registered_job_names
from app.core.ownership import OwnershipTransfer
from app.core.reconciliation import ReconciliationAlarm
from app.platform.identity.models.user import User, UserStatus
from app.platform.organisation.models.dealership import Location
from app.worktime import reconciliation
from app.worktime.models.absence import (
    AbsenceOccasion,
    AbsenceState,
    WorktimeAbsence,
    WorktimeAbsenceChange,
    WorktimeAbsenceHistory,
)
from app.worktime.models.category import WorktimeStartingSet
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.models.person import WorktimePerson
from app.worktime.models.presence import PresenceSource, WorktimePresence
from app.worktime.public import (
    WorktimeOwnershipProvider,
    oldest_break_location_label_age_seconds,
    oldest_person_label_age_seconds,
    refresh_break_location_labels,
    refresh_person_labels,
)
from app.worktime.services import labels
from tests import setup_checklist_support as s
from tests.identity_support import create_dealership
from tests.postgres_only import ROW_LOCKS
from tests.worktime_support import (
    absence,
    add_break,
    add_pattern,
    add_person,
    add_template,
    break_mark,
    category,
    presence,
    presence_correction,
)

_LONG_AGO = dt.timedelta(hours=30)


@pytest.fixture()
def kept(client, db_session):
    """A Betrieb with a person (Sandra Meier), a pattern, a template, a break everywhere and one at its seat."""

    tenant = uuid.UUID(create_dealership(client))
    user = s.manager(client, db_session, tenant, isDealerManager=False, firstName="Sandra", lastName="Meier")
    seat = db_session.scalar(select(Location).where(Location.tenant_id == tenant))
    person = add_person(db_session, tenant, uuid.UUID(user["id"]))
    add_pattern(db_session, person)
    add_template(db_session, tenant)
    add_break(db_session, tenant)
    at_seat = add_break(db_session, tenant, location_id=seat.id, label=seat.name)
    db_session.commit()
    return tenant, person.id, at_seat.id, seat.id


def _absent(db, tenant: uuid.UUID, user_id: uuid.UUID, **fields) -> WorktimeAbsence:
    """An absence with a change asked and a line of history."""

    kind = category(tenant, f"Pikett {uuid.uuid4()}")
    db.add(kind)
    db.flush()
    row = absence(kind, user_id, dt.date(2027, 5, 6), **fields)
    db.add(row)
    db.flush()
    now = dt.datetime.now(dt.UTC)
    db.add_all([
        WorktimeAbsenceChange(
            tenant_id=tenant, absence_id=row.id, cancels=True, state=AbsenceState.REQUESTED,
            asked_by=user_id, asked_by_name="Sandra Meier", asked_at=now,
        ),
        WorktimeAbsenceHistory(
            tenant_id=tenant, absence_id=row.id, occasion=AbsenceOccasion.REPORTED, happened_at=now,
            actor_id=user_id, actor_name="Sandra Meier", details={},
        ),
    ])
    db.flush()
    return row


def _backdate(db, model, row_id: uuid.UUID, stamp: str) -> dt.datetime:
    then = dt.datetime.now(dt.UTC) - _LONG_AGO
    row = db.get(model, row_id)
    setattr(row, stamp, then)
    row.updated_at = then
    db.commit()
    db.expire_all()
    return then


# --- reconciliation -----------------------------------------------------------------------


def _findings(db) -> set[tuple[str, uuid.UUID]]:
    with pytest.raises(ReconciliationAlarm) as alarm:
        reconciliation.run(db)
    return {(orphan.check_label, orphan.source_row_id) for orphan in alarm.value.orphans}


def test_clean_data_finds_nothing_a_person_who_left_included(db_session, kept):
    _, person_id, _, _ = kept
    db_session.get(User, db_session.get(WorktimePerson, person_id).user_id).status = UserStatus.DEACTIVATED
    db_session.commit()
    run = reconciliation.run(db_session)
    assert (run.context, run.orphans_found, run.checks_run) == ("worktime", 0, len(reconciliation.CHECKS))


def test_an_id_naming_nothing_is_reported(db_session, kept):
    _, person_id, break_id, _ = kept
    person, at_seat = db_session.get(WorktimePerson, person_id), db_session.get(WorktimeBreak, break_id)
    person.user_id = person.updated_by = at_seat.location_id = uuid.uuid4()
    db_session.commit()
    assert _findings(db_session) == {
        ("worktime_person.user_id -> user.id", person_id),
        ("worktime_person.updated_by -> user.id", person_id),
        ("worktime_break.location_id -> location.id", break_id),
        # Moved past the service, so its last state names the old location (KAN-1878).
        ("worktime_break its last state does not say", break_id),
    }


def test_every_user_an_absence_names_is_checked(db_session, kept):
    tenant, person_id, _, _ = kept
    nobody = uuid.uuid4()
    decided = {"decided_by": nobody, "decided_by_name": "?", "decided_at": dt.datetime.now(dt.UTC)}
    row = _absent(db_session, tenant, nobody, **decided)
    _absent(db_session, tenant, db_session.get(WorktimePerson, person_id).user_id)
    db_session.commit()
    findings = _findings(db_session)
    assert {label for label, _ in findings} == {
        "worktime_absence.user_id -> user.id",
        "worktime_absence.entered_by -> user.id",
        "worktime_absence.decided_by -> user.id",
        "worktime_absence_change.asked_by -> user.id",
        "worktime_absence_history.actor_id -> user.id",
    }
    assert len(findings) == 5 and ("worktime_absence.user_id -> user.id", row.id) in findings


def test_every_row_of_a_betrieb_that_does_not_exist_is_reported(client, db_session, kept):
    _, person_id, _, _ = kept
    nowhere = uuid.uuid4()
    person = add_person(db_session, nowhere, db_session.get(WorktimePerson, person_id).user_id)
    pattern = add_pattern(db_session, person)
    _corrected(db_session, _stamped(db_session, person), by=person.user_id)
    add_template(db_session, nowhere)
    db_session.add(break_mark(add_break(db_session, nowhere), person, dt.date(2027, 1, 4)))
    db_session.add(WorktimeStartingSet(tenant_id=nowhere, edition="x"))
    _absent(db_session, nowhere, db_session.get(WorktimePerson, person_id).user_id)
    db_session.commit()
    assert pattern.tenant_id == nowhere
    assert {label for label, _ in _findings(db_session)} == {
        f"worktime_{table}.tenant_id -> dealership.id"
        for table in (
            "person", "pattern", "pattern_day", "template", "template_day", "break", "break_state", "break_mark", "absence_category", "starting_set",
            "absence", "absence_change", "absence_history", "presence", "presence_correction",
        )
    }


_COME, _GO = (dt.datetime(2027, 1, 7, *at, tzinfo=dt.UTC) for at in ((6, 28, 45), (16, 5, 10)))
_UNACCOUNTED = "worktime_presence times without a stamp or a correction"


def _stamped(db, person: WorktimePerson, start=_COME, end=_GO, **fields) -> WorktimePresence:
    row = presence(person, start, end, **fields)
    db.add(row)
    db.flush()
    return row


def _corrected(db, row: WorktimePresence, *, by: uuid.UUID, **fields) -> None:
    db.add(presence_correction(row, by=by, **fields))
    db.flush()


def test_presence_times_nobody_accounts_for_are_reported(db_session, kept):
    """Those of the stamps, or of the last correction, are accounted for; an end stamped after a start was
    corrected is too."""

    _, person_id, _, _ = kept
    person = db_session.get(WorktimePerson, person_id)
    user, minute, hour = person.user_id, dt.timedelta(minutes=1), dt.timedelta(hours=1)
    start, end = _COME.replace(second=0), _GO.replace(second=0)
    entered = PresenceSource.ENTERED

    _stamped(db_session, person)
    _stamped(db_session, person, end=None)
    corrected = _stamped(db_session, person, started_at=start - hour, ended_at=end + hour)
    _corrected(db_session, corrected, by=user, new_started_at=start, new_ended_at=end, corrected_at=_COME)
    _corrected(db_session, corrected, by=user, corrected_at=_GO)
    start_only = _stamped(db_session, person, started_at=start - hour)
    _corrected(db_session, start_only, by=user, old_ended_at=None, new_ended_at=None)
    completed = _stamped(db_session, person, ended_at=end - hour, end_source=entered)
    _corrected(db_session, completed, by=user, old_ended_at=None)
    db_session.commit()
    assert reconciliation.run(db_session).orphans_found == 0

    wrong = [
        _stamped(db_session, person, started_at=start - minute),
        _stamped(db_session, person, started_at=start + minute),
        _stamped(db_session, person, ended_at=end - minute),
        _stamped(db_session, person, start_source=entered),
        _stamped(db_session, person, end_source=entered),
    ]
    for changes in (
        {"new_started_at": start - hour}, {"new_ended_at": end - hour},
        # The end was entered after the last correction, which knew none.
        {"new_ended_at": None, "old_ended_at": None},
    ):
        row = _stamped(db_session, person, end_source=entered)
        _corrected(db_session, row, by=user, **changes)
        wrong.append(row)
    reopened = _stamped(db_session, person, start=_COME + dt.timedelta(days=1), end=None)
    _corrected(db_session, reopened, by=user, new_ended_at=end + dt.timedelta(days=1))
    wrong.append(reopened)
    db_session.commit()
    assert _findings(db_session) == {(_UNACCOUNTED, row.id) for row in wrong}


def test_who_corrected_a_presence_is_checked(db_session, kept):
    _, person_id, _, _ = kept
    row = _stamped(db_session, db_session.get(WorktimePerson, person_id))
    _corrected(db_session, row, by=uuid.uuid4())
    row.updated_by = uuid.uuid4()
    db_session.commit()
    assert {label for label, _ in _findings(db_session)} == {
        "worktime_presence_correction.corrected_by -> user.id", "worktime_presence.updated_by -> user.id",
    }


# --- ownership ----------------------------------------------------------------------------


def test_a_leavers_patterns_are_nothing_to_hand_over(db_session, kept):
    tenant, person_id, _, _ = kept
    provider = WorktimeOwnershipProvider()
    user_id = db_session.get(WorktimePerson, person_id).user_id
    assert provider.list_open(db_session, dealership_id=tenant, user_id=user_id) == []
    transfer = OwnershipTransfer(module="worktime", group="patterns", to_user_id=None, to_label=None)
    with pytest.raises(ValueError, match="owns no group 'patterns'"):
        provider.transfer(
            lambda: db_session, dealership_id=tenant, from_user_id=user_id, transfer=transfer, actor_id=None, reason=None
        )


# --- the label refreshes ------------------------------------------------------------------


def test_a_renamed_user_is_relabelled_without_a_version_bump(db_session, kept):
    _, person_id, _, _ = kept
    then = _backdate(db_session, WorktimePerson, person_id, "user_label_refreshed_at")
    db_session.get(User, db_session.get(WorktimePerson, person_id).user_id).last_name = "Keller"
    db_session.commit()

    report = refresh_person_labels(db_session)

    assert (report.changed, report.restamped) == ([(person_id, "Sandra Meier", "Sandra Keller")], 0)
    db_session.expire_all()
    person = db_session.get(WorktimePerson, person_id)
    assert (person.user_label, person.version) == ("Sandra Keller", 1)
    assert person.user_label_refreshed_at > then and person.updated_at > then


def test_an_absence_follows_its_persons_name_too_and_its_age_is_watched(db_session, kept):
    tenant, person_id, _, _ = kept
    user = db_session.get(User, db_session.get(WorktimePerson, person_id).user_id)
    row_id = _absent(db_session, tenant, user.id).id
    user.last_name = "Keller"
    db_session.commit()
    _backdate(db_session, WorktimeAbsence, row_id, "user_label_refreshed_at")
    assert oldest_person_label_age_seconds(db_session) >= 30 * 3600

    report = refresh_person_labels(db_session)

    assert report.changed == [(person_id, "Sandra Meier", "Sandra Keller"), (row_id, "Sandra Meier", "Sandra Keller")]
    db_session.expire_all()
    row = db_session.get(WorktimeAbsence, row_id)
    # Who entered it keeps the name they had then.
    assert (row.user_label, row.entered_by_name, row.version) == ("Sandra Keller", "Sandra Meier", 1)
    assert oldest_person_label_age_seconds(db_session) < 3600


@pytest.mark.parametrize("deactivated", [False, True])
def test_a_current_label_and_a_leavers_are_only_restamped(db_session, kept, deactivated):
    _, person_id, _, _ = kept
    if deactivated:
        user = db_session.get(User, db_session.get(WorktimePerson, person_id).user_id)
        user.last_name, user.status = "Graf", UserStatus.DEACTIVATED
        db_session.commit()
    then = _backdate(db_session, WorktimePerson, person_id, "user_label_refreshed_at")

    report = refresh_person_labels(db_session)

    assert (report.changed, report.restamped) == ([], 1)
    db_session.expire_all()
    person = db_session.get(WorktimePerson, person_id)
    assert person.user_label == "Sandra Meier"
    assert person.user_label_refreshed_at > then
    assert abs((person.updated_at - then).total_seconds()) < 1


def test_a_renamed_location_reaches_its_break_and_a_break_everywhere_is_skipped(db_session, kept):
    _, _, break_id, seat = kept
    location = db_session.get(Location, seat)
    old, location.name = location.name, "Zürich Nord"
    db_session.commit()

    report = refresh_break_location_labels(db_session)

    assert (report.changed, report.restamped, report.unresolved) == ([(break_id, old, "Zürich Nord")], 0, [])
    db_session.expire_all()
    assert db_session.get(WorktimeBreak, break_id).version == 1


def test_an_id_naming_nothing_or_another_betriebs_location_is_left_alone(client, db_session, kept):
    _, person_id, break_id, _ = kept
    other = uuid.UUID(create_dealership(client))
    foreign = db_session.scalar(select(Location.id).where(Location.tenant_id == other))
    dangling = uuid.uuid4()
    db_session.get(WorktimePerson, person_id).user_id = dangling
    db_session.get(WorktimeBreak, break_id).location_id = foreign
    db_session.commit()
    then = _backdate(db_session, WorktimePerson, person_id, "user_label_refreshed_at")

    assert refresh_person_labels(db_session).unresolved == [(person_id, dangling)]
    report = refresh_break_location_labels(db_session)
    assert (report.changed, report.unresolved) == ([], [(break_id, foreign)])
    db_session.expire_all()
    assert abs((db_session.get(WorktimePerson, person_id).user_label_refreshed_at - then).total_seconds()) < 1


def test_the_job_walks_more_than_one_batch(db_session, kept, monkeypatch):
    tenant, _, _, seat = kept
    monkeypatch.setattr(labels, "_BATCH", 2)
    for _ in range(4):
        add_break(db_session, tenant, location_id=seat, label="Old")
    db_session.commit()
    report = refresh_break_location_labels(db_session)
    assert (len(report.changed), report.restamped) == (4, 1)


@ROW_LOCKS
def test_a_person_a_writer_holds_is_skipped_until_the_next_night(engine, db_session, kept):
    _, person_id, _, _ = kept
    holder, job_db = sessionmaker(bind=engine)(), sessionmaker(bind=engine)()
    try:
        holder.execute(text("SELECT id FROM worktime_person WHERE id = :id FOR NO KEY UPDATE"), {"id": person_id})
        # A job that waited would fail here instead of hanging the test.
        job_db.execute(text("SET lock_timeout = '3s'"))
        assert refresh_person_labels(job_db).restamped == 0
    finally:
        job_db.close()
        holder.rollback()
        holder.close()
    assert refresh_person_labels(db_session).restamped == 1


# --- the label-age alarm and the schedule ---------------------------------------------------


def test_the_heartbeat_records_the_stalest_stamp_of_both_labels(db_session, kept, monkeypatch):
    _, person_id, break_id, _ = kept
    _backdate(db_session, WorktimePerson, person_id, "user_label_refreshed_at")
    _backdate(db_session, WorktimeBreak, break_id, "location_label_refreshed_at")
    recorded: dict[str, float | None] = {}
    monkeypatch.setattr(worker, "record_label_age_seconds", lambda label, age: recorded.__setitem__(label, age))

    worker._heartbeat(db_session, worker.InProcessTransport(lambda: db_session))

    for label in ("worktime.person", "worktime.break_location"):
        age = recorded[label]
        assert age is not None and 30 * 3600 <= age < 31 * 3600, label


def test_the_label_ages_are_none_without_a_row(db_session):
    assert oldest_person_label_age_seconds(db_session) is None
    assert oldest_break_location_label_age_seconds(db_session) is None


@pytest.fixture
def _clean_registry():
    _REGISTRY.clear()
    yield
    _REGISTRY.clear()


def test_both_refreshes_run_before_reconciliation(_clean_registry):
    worker.register_daily_jobs()
    names = registered_job_names()
    for job in ("worktime.person_labels", "worktime.break_locations"):
        assert names.index(job) < names.index("reconciliation.run_all")
