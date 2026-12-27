"""KAN-914, criterion 9: a colleague without the flag who opens a Verwaltung address reads whom to
ask. `GET /v1/dealerships/{id}/betriebs-admins` answers the names of the Betrieb's Betriebs-Admins —
to every role, names only, never a Nexotec account, somebody who left or another Betrieb's."""

import uuid

import pytest
from sqlalchemy import update

from app.core.auth import AccessRole
from app.platform.identity.models.user import User, UserStatus
from tests.identity_support import PasswordLogin, cookie_headers
from tests.identity_support import create_dealership as make_betrieb
from tests.identity_support import create_user as make_user
from tests.membership_support import bearer, create_dealership, create_user, deactivate, grant, platform_admin, token
from tests.platform_tenant_support import create_legacy_staff


def _names(client, dealership_id: str, role: AccessRole = AccessRole.SALES) -> list[dict]:
    response = client.get(
        f"/v1/dealerships/{dealership_id}/betriebs-admins", headers=bearer(token(role, tenant_id=dealership_id))
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _accepted(db_session, *users: dict) -> None:
    """The invitation accepted: only somebody who is there can be asked."""

    db_session.execute(
        update(User).where(User.id.in_([uuid.UUID(user["id"]) for user in users])).values(status=UserStatus.ACTIVE)
    )
    db_session.commit()


@pytest.mark.parametrize("role", [role for role in AccessRole if role is not AccessRole.PLATFORM_ADMIN])
def test_every_role_reads_the_names_and_nothing_else(client, db_session, role):
    home = create_dealership(client)
    beat = create_user(client, home, firstName="Beat", lastName="Zürcher")
    anna = create_user(client, home, firstName="Anna", lastName="Ämmer")
    colleague = create_user(client, home, is_dealer_manager=False, firstName="Carla", lastName="Muster")
    _accepted(db_session, beat, anna, colleague)

    # By name, «Ä» beside «A»; no id, address, role or status travels with it.
    assert _names(client, home, role) == [{"displayName": "Anna Ämmer"}, {"displayName": "Beat Zürcher"}]


def test_a_manager_by_membership_is_named_until_it_ends(client, db_session):
    home = create_dealership(client, "Garage Nord AG")
    sister = create_dealership(client, "Garage Süd AG", group_of=home)
    user = create_user(client, home, firstName="Dario", lastName="Rossi")
    member = create_user(client, home, is_dealer_manager=False, firstName="Eva", lastName="Keller")
    own = create_user(client, sister, firstName="Sara", lastName="Bianchi")
    _accepted(db_session, user, member, own)
    assert grant(client, home, user, sister, is_dealer_manager=True).status_code == 201
    assert grant(client, home, member, sister).status_code == 201  # a member, not a Betriebs-Admin
    assert _names(client, sister) == [{"displayName": "Sara Bianchi"}, {"displayName": "Dario Rossi"}]

    ended = client.delete(
        f"/v1/dealerships/{home}/users/{user['id']}/memberships/{sister}", headers={**platform_admin(), "If-Match": "1"}
    )
    assert ended.status_code == 204, ended.text
    assert _names(client, sister) == [{"displayName": "Sara Bianchi"}]
    assert _names(client, home) == [{"displayName": "Dario Rossi"}]


def test_neither_nexotec_staff_nor_an_invited_or_deactivated_person_is_named(client, db_session):
    home = create_dealership(client)
    here = create_user(client, home, firstName="Anna", lastName="Muster")
    gone = create_user(client, home, firstName="Beat", lastName="Gegangen")
    create_user(client, home, firstName="Carla", lastName="Eingeladen")
    staff = create_legacy_staff(client, home, isDealerManager=True, firstName="Nexotec", lastName="Support")
    _accepted(db_session, here, gone, staff)
    assert deactivate(client, home, gone).status_code == 200

    assert _names(client, home) == [{"displayName": "Anna Muster"}]


def test_another_betriebs_names_are_not_there(client):
    mine, other = create_dealership(client), create_dealership(client)
    response = client.get(
        f"/v1/dealerships/{other}/betriebs-admins", headers=bearer(token(AccessRole.SALES, tenant_id=mine))
    )
    assert response.status_code == 404


def test_the_names_are_served_before_the_betrieb_is_activated(client, mailbox):
    """While the Betrieb is being set up a colleague meets the refusal page too."""

    login = PasswordLogin(client, mailbox)
    home = make_betrieb(client, trading=False)
    admin = make_user(client, home, firstName="Anna", lastName="Muster")
    colleague = make_user(client, home, firstName="Beat", lastName="Keller", isDealerManager=False)
    login.session_cookie(admin)  # accepts her invitation
    cookie = cookie_headers(login.session_cookie(colleague))

    assert client.get("/v1/contacts", headers=cookie).status_code == 404  # not activated: no work screen
    names = client.get(f"/v1/dealerships/{home}/betriebs-admins", headers=cookie)
    assert names.status_code == 200, names.text
    assert names.json() == {"items": [{"displayName": "Anna Muster"}]}
