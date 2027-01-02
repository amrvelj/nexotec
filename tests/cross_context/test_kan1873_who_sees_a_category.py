"""KAN-1873 (Z-D-11): who reads what an absence is. The person, the superior, a manager and who plans the
person read «Krankheit»; everybody else «Abwesend», and a Nexotec account always. Whom planning plans comes
from its rows, through `app/planned_people_registry.py`."""

import dataclasses
import subprocess
import sys
import uuid

import pytest

from app import worker
from app.core.auth import AccessRole, Principal
from app.core.base import utcnow
from app.core.permissions import ModuleCode
from app.planning.models.resource import Resource, ResourceKind
from app.planning.public import planned_user_ids
from app.platform.organisation.models.dealership import Dealership
from app.platform.public import list_people
from app.worktime.models.absence import AbsenceState
from app.worktime.models.category import AbsenceColour
from app.worktime.services import viewers
from app.worktime.services.absence_views import WITHHELD, AbsenceLabel, label_for, may_know_of, may_open
from app.worktime.services.viewers import viewer_of
from tests.startup_support import startup_env
from tests.worktime_absence_support import THU
from tests.worktime_support import Betrieb, absence, category

A = AccessRole


class House(Betrieb):
    """Marco (planned in the workshop) and Vera (sales, not planned), both led by Sandra."""

    def __init__(self, client, db):
        super().__init__(client, db)
        self.sandra = self.employee("Sandra", "Meier")
        self.marco = self.employee("Marco", "Rossi", lineManagerUserId=str(self.sandra))
        self.vera = self.employee("Vera", "Verkauf", lineManagerUserId=str(self.sandra))
        self.plan(self.marco)
        self.sickness = category(self.id, "Krankheit", colour=AbsenceColour.RED, name_translations={"fr": "Maladie"})
        self.holidays = category(self.id, "Ferien", visible_to_all=True)
        db.add_all([self.sickness, self.holidays])
        db.commit()

    def plan(self, user_id, *, at=None, is_active=True):
        betrieb = at or self
        self.db.add(
            Resource(
                tenant_id=betrieb.id, kind=ResourceKind.PERSON, user_id=user_id, user_label="x",
                user_label_refreshed_at=utcnow(), location_id=betrieb.seat, location_label="Hauptsitz",
                location_label_refreshed_at=utcnow(), is_active=is_active,
            )
        )
        self.db.flush()

    def viewer(self, *roles, user_id=None, modules=(ModuleCode.AFTERSALES,), **fields):
        principal = Principal(
            user_id=user_id or uuid.uuid4(), tenant_id=self.id, group_id=uuid.uuid4(), memberships=frozenset({self.id}),
            active_location_id=None, roles=frozenset(roles),
            **{
                "is_dealer_manager": False, "entitlements": frozenset(module.value for module in modules),
                "entitlements_version": self.db.get(Dealership, self.id).entitlements_version, **fields,
            },
        )
        return viewer_of(self.db, principal, people=list_people(self.db, dealership_id=self.id))

    def seen_by(self, viewer):
        """Of whom this reader is told «Krankheit»."""

        people = {"Marco": self.marco, "Vera": self.vera}
        return {name for name, user_id in people.items() if label_for(viewer, user_id, self.sickness) != WITHHELD}


@pytest.fixture()
def house(client, db_session, monkeypatch):
    monkeypatch.setattr(viewers, "_planned_people", planned_user_ids)
    return House(client, db_session)


def test_the_person_the_superior_and_the_manager_read_the_category(house):
    assert house.seen_by(house.viewer(A.TECHNICIAN, user_id=house.marco)) == {"Marco"}
    assert house.seen_by(house.viewer(A.SALES, user_id=house.sandra)) == {"Marco", "Vera"}
    assert house.seen_by(house.viewer(A.SALES, user_id=house.boss_id, is_dealer_manager=True)) == {"Marco", "Vera"}
    shown = label_for(house.viewer(A.TECHNICIAN, user_id=house.marco), house.marco, house.sickness)
    assert shown == AbsenceLabel("Krankheit", {"fr": "Maladie"}, "red")


@pytest.mark.parametrize("role", [A.SALES, A.INVENTORY, A.PARTS, A.FINANCE, A.TECHNICIAN, A.AUDITOR])
def test_a_colleague_reads_abwesend_and_nothing_that_tells_more(house, role):
    viewer = house.viewer(role)
    assert house.seen_by(viewer) == set()
    assert dataclasses.asdict(label_for(viewer, house.marco, house.sickness)) == {
        "name": None, "name_translations": None, "colour": None,
    }
    # What the Betrieb opens to everybody, everybody reads.
    assert label_for(viewer, house.marco, house.holidays).name == "Ferien"


def test_who_plans_reads_it_of_the_people_planned_and_of_no_others(house):
    assert house.seen_by(house.viewer(A.AFTERSALES)) == {"Marco"}
    # Not without the workshop module, nor with a session older than the Betrieb's modules.
    assert house.seen_by(house.viewer(A.AFTERSALES, modules=())) == set()
    assert house.seen_by(house.viewer(A.AFTERSALES, entitlements_version=99)) == set()


def test_only_an_active_planner_person_of_this_betrieb_is_planned(client, house):
    both = [house.marco, house.vera]
    house.plan(house.vera, at=Betrieb(client, house.db))
    assert planned_user_ids(house.db, dealership_id=house.id, user_ids=both) == {house.marco}
    house.plan(house.vera, is_active=False)
    assert planned_user_ids(house.db, dealership_id=house.id, user_ids=both) == {house.marco}
    assert planned_user_ids(house.db, dealership_id=house.id, user_ids=[house.vera]) == frozenset()
    assert planned_user_ids(house.db, dealership_id=house.id, user_ids=[]) == frozenset()


def test_nothing_registered_means_nobody_is_planned(house, monkeypatch):
    monkeypatch.setattr(viewers, "_planned_people", None)
    assert house.seen_by(house.viewer(A.AFTERSALES)) == set()


def test_a_nexotec_account_reads_no_category_whatever_it_holds(house):
    for fields in (
        {"is_dealer_manager": True}, {"user_id": house.sandra}, {"user_id": house.marco}, {"acting_for": house.boss_id},
    ):
        viewer = house.viewer(A.PLATFORM_ADMIN, A.AFTERSALES, **fields)
        assert house.seen_by(viewer) == set()
        assert label_for(viewer, house.marco, house.holidays) == WITHHELD
        assert not may_open(viewer, house.marco)


def test_the_whole_absence_opens_to_three_and_not_to_the_planner(house):
    readers = {
        "person": house.viewer(A.TECHNICIAN, user_id=house.marco),
        "superior": house.viewer(A.SALES, user_id=house.sandra),
        "manager": house.viewer(A.SALES, is_dealer_manager=True),
        "planner": house.viewer(A.AFTERSALES),
        "colleague": house.viewer(A.TECHNICIAN),
    }
    opens = {name for name, viewer in readers.items() if may_open(viewer, house.marco)}
    assert opens == {"person", "superior", "manager"}


def test_a_request_is_nobody_elses_business(house):
    near = [
        house.viewer(A.TECHNICIAN, user_id=house.marco), house.viewer(A.SALES, user_id=house.sandra),
        house.viewer(A.SALES, is_dealer_manager=True), house.viewer(A.AFTERSALES),
    ]
    colleague = house.viewer(A.SALES)

    def known_to(viewer, state):
        # «Ferien», which everybody may read by name once it is approved.
        return may_know_of(viewer, absence(house.holidays, house.marco, THU, state=state))

    for viewer in near:
        assert known_to(viewer, AbsenceState.REQUESTED) and known_to(viewer, AbsenceState.APPROVED)
    assert known_to(colleague, AbsenceState.APPROVED) and not known_to(colleague, AbsenceState.REQUESTED)
    for viewer in (*near, colleague):
        assert not known_to(viewer, AbsenceState.REFUSED) and not known_to(viewer, AbsenceState.WITHDRAWN)


def test_the_worker_hands_planning_over(monkeypatch):
    monkeypatch.setattr(viewers, "_planned_people", None)
    worker.register_process_registries()
    assert viewers._planned_people is planned_user_ids


def test_the_web_app_hands_planning_over(tmp_path):
    """In a process of its own: in this one another test may have registered it. It names its environment as a
    deployed process does, so it starts where there is no `.env` too (KAN-1924)."""

    code = (
        "import app.main\nfrom app.planning.public import planned_user_ids\n"
        "from app.worktime.services import viewers\nassert viewers._planned_people is planned_user_ids\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=tmp_path, env=startup_env(DMS_ENVIRONMENT="development"),
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode == 0, done.stderr
