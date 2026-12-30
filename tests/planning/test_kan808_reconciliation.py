"""KAN-808 PR-1a: planning's nightly reconciliation (rule 10, ADR-107) —
the platform ids its rows hold. Clean data finds nothing; a resource whose
location or user names nothing, a row of a Betrieb that does not exist, an
active person whose user was deactivated and an actor naming no user are
each reported, never repaired."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, update

from app.core.reconciliation import ReconciliationAlarm
from app.core.relative_dates import today_in_session_zone
from app.planning import reconciliation
from app.planning.models.fixed_break import FixedBreak
from app.planning.models.person_absence import PersonAbsence
from app.planning.models.person_hours import PersonHours
from app.planning.models.resource import Resource
from app.planning.services import lists, resources
from app.planning.services.fixed_breaks import apply_break
from app.planning.services.person_absences import apply_absence
from app.platform.identity.models.user import User, UserStatus
from app.platform.organisation.models.dealership import Location
from app.worktime.models.category import AbsenceColour
from app.worktime.models.person import WorktimePerson
from tests import setup_checklist_support as s
from tests.identity_support import create_dealership
from tests.planning_support import LONG_AGO, give_hours
from tests.worktime_support import absence, absence_payload, add_break, break_payload, category


@pytest.fixture()
def planned(client, db_session):
    """A Betrieb with a workplace (and its type) and a person, written by a real user."""

    dealership_id = uuid.UUID(create_dealership(client))
    boss = uuid.UUID(s.manager(client, db_session, dealership_id)["id"])
    colleague = uuid.UUID(s.manager(client, db_session, dealership_id, isDealerManager=False)["id"])
    seat = db_session.scalar(select(Location.id).where(Location.tenant_id == dealership_id))
    lift = lists.create_entry(db_session, lists.WORKPLACE_TYPES, dealership_id=dealership_id, actor_id=boss, name="Lift")
    workplace = resources.create_workplace(
        db_session, dealership_id=dealership_id, actor_id=boss, name="Bühne 1", location_id=seat,
        workplace_type_id=lift.id,
    )
    person = resources.create_person(
        db_session, dealership_id=dealership_id, actor_id=boss, user_id=colleague, location_id=seat
    )
    db_session.commit()
    return dealership_id, workplace.id, person.id, colleague


def _findings(db_session) -> set[tuple[str, uuid.UUID]]:
    with pytest.raises(ReconciliationAlarm) as alarm:
        reconciliation.run(db_session)
    return {(orphan.check_label, orphan.source_row_id) for orphan in alarm.value.orphans}


def test_clean_data_finds_nothing(db_session, planned):
    run = reconciliation.run(db_session)
    assert (run.context, run.orphans_found) == ("planning", 0)
    assert run.checks_run == len(reconciliation.CHECKS)


def test_a_location_or_a_user_naming_nothing_is_reported(db_session, planned):
    _, workplace_id, person_id, _ = planned
    db_session.get(Resource, workplace_id).location_id = uuid.uuid4()
    db_session.get(Resource, person_id).user_id = uuid.uuid4()
    db_session.commit()
    assert _findings(db_session) == {
        ("planning_resource.location_id -> location.id", workplace_id),
        ("planning_resource.user_id -> user.id", person_id),
    }


def test_a_row_of_a_betrieb_that_does_not_exist_is_reported(db_session, planned):
    stray = lists.create_entry(db_session, lists.QUALIFICATIONS, dealership_id=uuid.uuid4(), actor_id=None, name="X")
    db_session.commit()
    assert _findings(db_session) == {("planning_qualification.tenant_id -> dealership.id", stray.id)}


def test_an_active_person_whose_user_left_is_reported(db_session, planned):
    _, _, person_id, colleague = planned
    db_session.get(User, colleague).status = UserStatus.DEACTIVATED
    db_session.commit()
    assert _findings(db_session) == {("active person resource whose user is deactivated", person_id)}
    # Deactivated in the planner too: nothing left to report.
    db_session.get(Resource, person_id).is_active = False
    db_session.commit()
    assert reconciliation.run(db_session).orphans_found == 0


def test_an_actor_naming_no_user_is_reported(db_session, planned):
    _, workplace_id, _, _ = planned
    db_session.get(Resource, workplace_id).updated_by = uuid.uuid4()
    db_session.commit()
    assert _findings(db_session) == {("planning_resource.updated_by -> user.id", workplace_id)}


# --- the copy of the working hours (KAN-1872) -------------------------------------------------------

_DIFFERS = "planning_person_hours differs from worktime's patterns"
_MISSING = "person resource without the working hours worktime knows"
_DAYS = "planner person whose days differ from worktime's"


@pytest.fixture()
def with_hours(db_session, planned):
    """The person's hours, entered in worktime two hours ago and taken over by planning."""

    dealership_id, _, person_id, colleague = planned
    give_hours(db_session, dealership_id, colleague, LONG_AGO)
    _changed(db_session, hours_ago=2)
    return person_id, db_session.scalar(select(PersonHours.id))


def _changed(db, *, hours_ago: float, **values) -> None:
    moment = dt.datetime.now(dt.UTC) - dt.timedelta(hours=hours_ago)
    db.execute(update(WorktimePerson).values(updated_at=moment, **values))
    db.commit()


def test_a_copy_like_the_owners_is_no_finding(db_session, with_hours):
    assert reconciliation.run(db_session).orphans_found == 0


@pytest.mark.parametrize("damage", [{"patterns": []}, {"source_version": 7}])
def test_a_copy_unlike_the_owners_is_reported(db_session, with_hours, damage):
    _, copy_id = with_hours
    db_session.execute(update(PersonHours).values(**damage))
    db_session.commit()
    assert _findings(db_session) == {(_DIFFERS, copy_id)}


def test_a_change_not_delivered_is_reported_after_an_hour(db_session, with_hours):
    _, copy_id = with_hours
    _changed(db_session, hours_ago=0.5, version=2)
    assert reconciliation.run(db_session).orphans_found == 0
    _changed(db_session, hours_ago=1.5)
    assert _findings(db_session) == {(_DIFFERS, copy_id)}


def test_a_copy_the_owner_knows_nothing_of_is_reported(db_session, planned):
    dealership_id, _, _, colleague = planned
    copy = PersonHours(tenant_id=dealership_id, user_id=colleague, source_version=1, patterns=[])
    db_session.add(copy)
    db_session.commit()
    assert _findings(db_session) == {(_DIFFERS, copy.id)}


def test_a_planner_person_whose_hours_never_arrived_is_reported(db_session, with_hours):
    """No copy, so no copy's row to report: the finding is the person's resource."""

    person_id, copy_id = with_hours
    db_session.delete(db_session.get(PersonHours, copy_id))
    db_session.commit()
    _changed(db_session, hours_ago=0.5)
    assert reconciliation.run(db_session).orphans_found == 0
    _changed(db_session, hours_ago=1.5)
    assert _findings(db_session) == {(_MISSING, person_id)}


# --- the copies of the breaks and the absences (KAN-1874) -------------------------------------------


def test_a_copied_break_or_absence_naming_nothing_is_reported(db_session, planned):
    """The person's days differ from worktime's as well, so the resource is reported beside the row."""

    dealership_id, _, person_id, colleague = planned
    kind = category(
        dealership_id, "Ferien", name_translations={"fr": "Vacances"}, colour=AbsenceColour.GREEN, visible_to_all=True
    )
    db_session.add(kind)
    db_session.flush()
    away = absence(kind, colleague, *(today_in_session_zone()[0] + dt.timedelta(days=n) for n in (7, 8)))
    db_session.add(away)
    rest = add_break(db_session, dealership_id)
    apply_break(db_session, dealership_id=dealership_id, payload=break_payload(rest.id))
    days = {"firstDay": away.first_day.isoformat(), "lastDay": away.last_day.isoformat()}
    apply_absence(db_session, dealership_id=dealership_id, payload=absence_payload(colleague, away.id, **days))
    db_session.commit()
    assert reconciliation.run(db_session).orphans_found == 0

    copied_break, copied_absence = db_session.scalar(select(FixedBreak)), db_session.scalar(select(PersonAbsence))
    copied_break.location_id = copied_absence.user_id = uuid.uuid4()
    db_session.commit()
    assert _findings(db_session) == {
        ("planning_break.location_id -> location.id", copied_break.id),
        ("planning_absence.user_id -> user.id", copied_absence.id),
        (_DAYS, person_id),
    }

    copied_break.location_id, copied_absence.user_id = None, colleague
    copied_break.tenant_id = copied_absence.tenant_id = uuid.uuid4()
    db_session.commit()
    assert _findings(db_session) == {
        ("planning_break.tenant_id -> dealership.id", copied_break.id),
        ("planning_absence.tenant_id -> dealership.id", copied_absence.id),
        (_DAYS, person_id),
    }
