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
from app.worktime.models.category import WorktimeStartingSet
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.models.person import WorktimePerson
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
from tests.worktime_support import add_break, add_pattern, add_person, add_template, category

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
    }


def test_every_row_of_a_betrieb_that_does_not_exist_is_reported(client, db_session, kept):
    _, person_id, _, _ = kept
    nowhere = uuid.uuid4()
    pattern = add_pattern(db_session, add_person(db_session, nowhere, db_session.get(WorktimePerson, person_id).user_id))
    add_template(db_session, nowhere)
    add_break(db_session, nowhere)
    db_session.add_all([category(nowhere), WorktimeStartingSet(tenant_id=nowhere, edition="x")])
    db_session.commit()
    assert pattern.tenant_id == nowhere
    assert {label for label, _ in _findings(db_session)} == {
        f"worktime_{table}.tenant_id -> dealership.id"
        for table in ("person", "pattern", "pattern_day", "template", "template_day", "break", "absence_category", "starting_set")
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
