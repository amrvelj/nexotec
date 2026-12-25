"""KAN-1336: the set-up guide names the planner's people and workplaces.

A workshop order cannot be planned without them, and the guide never said so. Planning owns the
item; Platform derives it through the core port, registered by `app/checklist_registry.py`
(ADR-266, ADR-NEW-1336). Pinned: a Betrieb holding Aftersales has the item, open until one active
location holds both an active workplace and an active person who works in the Betrieb (a booking's
resources are at one active location), and open again when that ends; a Betrieb without Aftersales
has none; another Betrieb's resources complete nothing; it is a reminder that never holds
activation back and links to the tab that completes it."""

import uuid

import pytest
from sqlalchemy import select

from app.core.permissions import ModuleCode
from app.core.setup_checklist import checklist_contributions
from app.planning.models.resource import Resource, ResourceKind
from app.planning.services import resources
from app.platform.administration.services import setup_checklist
from app.platform.identity.models.user import User, UserStatus
from app.platform.organisation.models.dealership import Dealership, Location
from tests import setting_store_support
from tests import setup_checklist_support as s

ITEM = "planner_resources"
LINK = "/administration/workshop/planner-resources"


def _item(db, dealership_id: uuid.UUID):
    db.expire_all()
    dealership = db.get(Dealership, dealership_id)
    return {item.code: item for item in setup_checklist.derive(db, dealership).items}.get(ITEM)


def _seat(db, dealership_id: uuid.UUID) -> uuid.UUID:
    return db.scalar(select(Location.id).where(Location.tenant_id == dealership_id))


def _workplace(db, dealership_id: uuid.UUID, location_id: uuid.UUID, name: str = "Hebebühne 1") -> Resource:
    row = resources.create_workplace(
        db, dealership_id=dealership_id, actor_id=None, name=name, location_id=location_id
    )
    db.commit()
    return row


def _person(db, dealership_id: uuid.UUID, user: dict, location_id: uuid.UUID) -> Resource:
    row = resources.create_person(
        db, dealership_id=dealership_id, actor_id=None, user_id=uuid.UUID(user["id"]), location_id=location_id
    )
    db.commit()
    return row


@pytest.fixture()
def betrieb(client, db_session):
    dealership_id = s.pending_dealership(client, db_session, modules=(ModuleCode.AFTERSALES,))
    return dealership_id, s.manager(client, db_session, dealership_id)


def test_the_item_is_registered_by_the_composition_root():
    import app.checklist_registry  # noqa: F401 — the root registers on import

    contribution = {item.code: item for item in checklist_contributions()}[ITEM]
    assert contribution.applies_to_modules == frozenset({ModuleCode.AFTERSALES.value})
    assert contribution.blocks is None
    # Without them the planner refuses the work, so the guide never says «blocks nothing».
    assert contribution.refuses_its_use is True
    assert contribution.link == LINK


def test_it_is_open_until_a_person_and_a_workplace_stand_at_one_location(db_session, betrieb):
    dealership_id, boss = betrieb
    seat = _seat(db_session, dealership_id)
    assert _item(db_session, dealership_id).complete is False
    _workplace(db_session, dealership_id, seat)
    assert _item(db_session, dealership_id).complete is False, "a workplace without a person"
    _person(db_session, dealership_id, boss, seat)
    assert _item(db_session, dealership_id).complete is True


def test_a_person_alone_does_not_complete_it(db_session, betrieb):
    dealership_id, boss = betrieb
    _person(db_session, dealership_id, boss, _seat(db_session, dealership_id))
    assert _item(db_session, dealership_id).complete is False


def test_a_person_and_a_workplace_at_two_locations_do_not_complete_it(db_session, betrieb):
    """A booking's resources are at one location, so nobody could be planned at that workplace."""

    dealership_id, boss = betrieb
    north = setting_store_support.add_location(db_session, dealership_id, name="Nord")
    _workplace(db_session, dealership_id, _seat(db_session, dealership_id))
    _person(db_session, dealership_id, boss, north)
    assert _item(db_session, dealership_id).complete is False
    _workplace(db_session, dealership_id, north)
    assert _item(db_session, dealership_id).complete is True


@pytest.mark.parametrize("kind", list(ResourceKind))
def test_a_deactivated_resource_opens_it_again(db_session, betrieb, kind):
    dealership_id, boss = betrieb
    seat = _seat(db_session, dealership_id)
    row = {
        ResourceKind.WORKPLACE: _workplace(db_session, dealership_id, seat),
        ResourceKind.PERSON: _person(db_session, dealership_id, boss, seat),
    }[kind]
    assert _item(db_session, dealership_id).complete is True
    row.is_active = False
    db_session.commit()
    assert _item(db_session, dealership_id).complete is False


def test_resources_at_a_deactivated_location_do_not_count(db_session, betrieb):
    dealership_id, boss = betrieb
    north = setting_store_support.add_location(db_session, dealership_id, name="Nord")
    _workplace(db_session, dealership_id, north)
    _person(db_session, dealership_id, boss, north)
    assert _item(db_session, dealership_id).complete is True
    db_session.get(Location, north).is_active = False
    db_session.commit()
    assert _item(db_session, dealership_id).complete is False


def test_a_person_who_left_the_betrieb_does_not_count(client, db_session, betrieb):
    dealership_id, _ = betrieb
    lea = s.manager(client, db_session, dealership_id, isDealerManager=False)
    seat = _seat(db_session, dealership_id)
    _workplace(db_session, dealership_id, seat)
    _person(db_session, dealership_id, lea, seat)
    assert _item(db_session, dealership_id).complete is True
    db_session.get(User, uuid.UUID(lea["id"])).status = UserStatus.DEACTIVATED
    db_session.commit()
    assert _item(db_session, dealership_id).complete is False


def test_a_betrieb_without_aftersales_has_no_such_item(client, db_session):
    assert _item(db_session, s.pending_dealership(client, db_session)) is None


def test_another_betriebs_resources_complete_nothing(client, db_session, betrieb):
    mine, _ = betrieb
    theirs = s.pending_dealership(client, db_session, modules=(ModuleCode.AFTERSALES,))
    boss = s.manager(client, db_session, theirs)
    seat = _seat(db_session, theirs)
    _workplace(db_session, theirs, seat)
    _person(db_session, theirs, boss, seat)
    assert _item(db_session, mine).complete is False
    assert _item(db_session, theirs).complete is True


def test_activation_does_not_wait_for_it(client, db_session, betrieb):
    """KAN-1267 (ADR-380 (10)): a reminder, open on the guide with its link."""

    dealership_id, boss = betrieb
    headers = s.headers_for(boss, dealership_id)
    s.complete_checklist(db_session, dealership_id, boss)
    for row in db_session.scalars(select(Resource).where(Resource.tenant_id == dealership_id)):
        row.is_active = False
    db_session.commit()

    body = client.get(f"/v1/dealerships/{dealership_id}/setup-checklist", headers=headers).json()
    (still_open,) = [item for item in body["items"] if not item["complete"]]
    assert (still_open["code"], still_open["link"], still_open["blocks"]) == (ITEM, LINK, None)
    assert (still_open["requiredForActivation"], still_open["refusesItsUse"]) == (False, True)

    s.accept_both(client, dealership_id, s.publish_both(db_session), headers)
    activated = client.post(
        f"/v1/dealerships/{dealership_id}/activation",
        headers={**headers, "If-Match": str(body["version"]), "Idempotency-Key": str(uuid.uuid4())},
    )
    assert activated.status_code == 200, activated.text
    assert activated.json()["status"] == "active"
