import uuid

import pytest

from app.core.auth import AccessRole, create_access_token
from tests.dealership_support import valid_uid
from tests.identity_support import PasswordLogin
from tests.platform_tenant_support import create_legacy_staff, ensure_platform_tenant
from tests.token_support import dealer_group_of

VALID_ADDRESS = {
    "street": "Bahnhofstrasse",
    "houseNumber": "1",
    "postalCode": "8001",
    "locality": "Zürich",
    "canton": "ZH",
}


def _token(
    role: AccessRole | None = None,
    tenant_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    *,
    is_dealer_manager: bool = False,
) -> str:
    _tid = tenant_id or uuid.uuid4()
    return create_access_token(
        user_id=user_id or uuid.uuid4(),
        tenant_id=_tid,
        group_id=dealer_group_of(str(_tid)),
        roles=frozenset({role}) if role is not None else frozenset(),
        is_dealer_manager=is_dealer_manager,
    )


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_dealer(client) -> str:
    token = _token(AccessRole.PLATFORM_ADMIN)
    payload = {
        "legalName": "Garage Musterbetrieb AG",
        "franchiseType": "independent",
        "address": VALID_ADDRESS,
        "phone": "+41441234567",
        "uid": valid_uid(),
    }
    response = client.post("/v1/dealerships", json=payload, headers=_bearer(token))
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _user_payload(**overrides):
    payload = {
        "firstName": "Anna",
        "lastName": "Muster",
        "email": "anna@example.ch",
        "role": "admin",
        "accessRoles": ["sales"],
        "isDealerManager": True,
        "authIdentityId": f"stub-sub-{uuid.uuid4()}",
    }
    payload.update(overrides)
    return payload


def _create_user(client, dealer_id: str, platform_admin_token: str, **overrides):
    response = client.post(
        f"/v1/dealerships/{dealer_id}/users",
        json=_user_payload(**overrides),
        headers=_bearer(platform_admin_token),
    )
    assert response.status_code == 201, response.text
    return response.json()


# --- bootstrap flow: platform_admin creates Dealer + initial admin User -----


def test_platform_admin_bootstraps_dealer_and_initial_admin_user(client):
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_id = _create_dealer(client)

    user = _create_user(client, dealer_id, platform_admin_token)
    assert user["dealershipId"] == dealer_id
    assert user["status"] == "invited"
    assert user["isDealerManager"] is True
    assert user["accessRoles"] == ["sales"]


def test_dealer_admin_can_add_staff_within_own_tenant(client):
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_id = _create_dealer(client)
    admin_user = _create_user(client, dealer_id, platform_admin_token)

    dealer_admin_token = create_access_token(
        user_id=uuid.UUID(admin_user["id"]),
        tenant_id=uuid.UUID(dealer_id),
        group_id=uuid.uuid4(),
        roles=frozenset(),
        is_dealer_manager=True,
    )
    response = client.post(
        f"/v1/dealerships/{dealer_id}/users",
        json=_user_payload(email="bob@example.ch", role="sales", accessRole="sales"),
        headers=_bearer(dealer_admin_token),
    )
    assert response.status_code == 201


def test_dealer_admin_cannot_add_staff_to_other_dealer(client):
    dealer_id = _create_dealer(client)
    other_dealer_admin_token = _token(is_dealer_manager=True)  # different, random tenant_id

    response = client.post(
        f"/v1/dealerships/{dealer_id}/users",
        json=_user_payload(email="intruder@example.ch"),
        headers=_bearer(other_dealer_admin_token),
    )
    assert response.status_code == 404


@pytest.mark.parametrize("role", [AccessRole.SALES, AccessRole.INVENTORY, AccessRole.AUDITOR])
def test_non_admin_roles_cannot_create_users(client, role):
    dealer_id = _create_dealer(client)
    token = _token(role, tenant_id=uuid.UUID(dealer_id))
    response = client.post(
        f"/v1/dealerships/{dealer_id}/users", json=_user_payload(email="x@example.ch"), headers=_bearer(token)
    )
    assert response.status_code == 403


def test_creating_user_under_nonexistent_dealer_is_404(client):
    token = _token(AccessRole.PLATFORM_ADMIN)
    response = client.post(
        f"/v1/dealerships/{uuid.uuid4()}/users", json=_user_payload(), headers=_bearer(token)
    )
    assert response.status_code == 404


# --- duplicate email --------------------------------------------------------


def test_duplicate_email_is_rejected(client):
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_id = _create_dealer(client)
    _create_user(client, dealer_id, platform_admin_token, email="dup@example.ch")

    response = client.post(
        f"/v1/dealerships/{dealer_id}/users",
        json=_user_payload(email="dup@example.ch"),
        headers=_bearer(platform_admin_token),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"
    # KAN-1830: a stable reason, so the screen can say why (the form at «E-Mail»).
    assert response.json()["error"]["details"]["reason"] == "user_email_taken"
    assert response.json()["error"]["details"]["field"] == "email"


def test_duplicate_email_across_different_dealers_is_still_rejected(client):
    """Email is globally unique per spec, not unique-per-tenant."""
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_a = _create_dealer(client)
    dealer_b = _create_dealer(client)
    _create_user(client, dealer_a, platform_admin_token, email="shared@example.ch")

    response = client.post(
        f"/v1/dealerships/{dealer_b}/users",
        json=_user_payload(email="shared@example.ch"),
        headers=_bearer(platform_admin_token),
    )
    assert response.status_code == 409
    # KAN-1830: the same reason; nothing in the refusal names the other Betrieb or the person.
    details = response.json()["error"]["details"]
    assert details["reason"] == "user_email_taken"
    assert dealer_a not in response.text
    assert set(details) == {"reason", "field", "email"}


def test_changing_an_invited_users_address_to_a_taken_one_says_it_is_taken(client):
    """KAN-1830: the change of an address (an invited user's, D-A-16) refuses a taken one with the
    create's reason, not as a stale version."""

    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_a = _create_dealer(client)
    dealer_b = _create_dealer(client)
    _create_user(client, dealer_a, platform_admin_token, email="taken@example.ch")
    invited = _create_user(client, dealer_b, platform_admin_token, email="free@example.ch")

    response = client.patch(
        f"/v1/dealerships/{dealer_b}/users/{invited['id']}",
        json={"email": "taken@example.ch"},
        headers={**_bearer(platform_admin_token), "If-Match": str(invited["version"])},
    )
    assert response.status_code == 409, response.text
    details = response.json()["error"]["details"]
    assert details["reason"] == "user_email_taken"
    assert "currentVersion" not in details


# --- cross-tenant isolation ---------------------------------------------------


def test_get_user_cross_tenant_is_404(client):
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_id = _create_dealer(client)
    user = _create_user(client, dealer_id, platform_admin_token)

    other_token = _token(is_dealer_manager=True)  # different random tenant_id
    response = client.get(f"/v1/dealerships/{dealer_id}/users/{user['id']}", headers=_bearer(other_token))
    assert response.status_code == 404


# --- lifecycle (KAN-200, Users → Lifecycle): deactivation is its own step ----


def _deactivate(client, dealer_id: str, user: dict, token: str, *, if_match: int = 1, **body):
    return client.post(
        f"/v1/dealerships/{dealer_id}/users/{user['id']}/deactivate",
        json={"reason": "left the company", "transfers": [], **body},
        headers={**_bearer(token), "If-Match": str(if_match), "Idempotency-Key": str(uuid.uuid4())},
    )


def test_terminating_employment_through_patch_is_sent_to_the_deactivation_step(client):
    """FR-A-37: revoking access is the deactivation step (reassignment
    included), so a PATCH that would deactivate — by status or by a
    termination — is refused and points there."""

    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_id = _create_dealer(client)
    user = _create_user(client, dealer_id, platform_admin_token, isDealerManager=False)

    for body in ({"employmentStatus": "terminated"}, {"status": "deactivated"}):
        response = client.patch(
            f"/v1/dealerships/{dealer_id}/users/{user['id']}",
            json=body,
            headers={**_bearer(platform_admin_token), "If-Match": "1"},
        )
        assert response.status_code == 409, response.text
        assert response.json()["error"]["details"] == {"reason": "use_deactivate_endpoint"}
    unchanged = client.get(
        f"/v1/dealerships/{dealer_id}/users/{user['id']}", headers=_bearer(platform_admin_token)
    ).json()
    assert unchanged["status"] == "invited" and unchanged["employmentStatus"] == "active" and unchanged["version"] == 1


def test_deactivation_can_end_the_employment_and_reactivation_brings_both_back(client, mailbox):
    """Users → Lifecycle: `Deactivated → Active` (reactivation allowed). A
    terminated employment returns with the user, in the same PATCH; alone it
    is refused, as is any other edit of a deactivated user."""

    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_id = _create_dealer(client)
    user = _create_user(client, dealer_id, platform_admin_token, isDealerManager=False)
    PasswordLogin(client, mailbox).accept_invitation(user)  # an active user: reactivation returns them to active
    user["version"] += 1

    response = _deactivate(
        client, dealer_id, user, platform_admin_token, if_match=user["version"], employmentStatus="terminated"
    )
    assert response.status_code == 200, response.text
    body = response.json()["user"]
    assert body["status"] == "deactivated"
    assert body["employmentStatus"] == "terminated"
    assert body["deactivatedAt"] is not None
    assert body["deactivationReason"] == "left the company"
    assert response.json()["transfers"] == []

    headers = _bearer(platform_admin_token)
    # Any edit but a reactivation is refused while deactivated.
    for change in ({"employmentStatus": "active"}, {"firstName": "Annina"}, {"status": "suspended"}):
        refused = client.patch(
            f"/v1/dealerships/{dealer_id}/users/{user['id']}", json=change, headers={**headers, "If-Match": "3"}
        )
        assert refused.status_code == 409, (change, refused.text)
    # Reactivating as terminated is a contradiction (422).
    contradiction = client.patch(
        f"/v1/dealerships/{dealer_id}/users/{user['id']}",
        json={"status": "active"},
        headers={**headers, "If-Match": "3"},
    )
    assert contradiction.status_code == 422, contradiction.text

    back = client.patch(
        f"/v1/dealerships/{dealer_id}/users/{user['id']}",
        json={"status": "active", "employmentStatus": "active"},
        headers={**headers, "If-Match": "3"},
    )
    assert back.status_code == 200, back.text
    assert back.json()["status"] == "active"
    assert back.json()["employmentStatus"] == "active"
    assert back.json()["deactivatedAt"] is None
    assert back.json()["deactivationReason"] is None


# --- audit logging -----------------------------------------------------------


def test_role_and_status_changes_are_audit_logged(client):
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_id = _create_dealer(client)
    user = _create_user(client, dealer_id, platform_admin_token, isDealerManager=False)

    assert _deactivate(client, dealer_id, user, platform_admin_token, employmentStatus="terminated").status_code == 200

    log = client.get(f"/v1/dealerships/{dealer_id}/audit-log", headers=_bearer(platform_admin_token))
    items = log.json()["items"]
    user_events = [item for item in items if item["entityId"] == user["id"]]
    assert any(e["action"] == "create" for e in user_events)
    update_event = next(e for e in user_events if e["action"] == "update")
    assert update_event["after"]["employment_status"] == "terminated"
    assert update_event["after"]["status"] == "deactivated"
    assert update_event["reason"] == "left the company"


# --- pagination + filtering ---------------------------------------------------


def test_list_users_filters_by_role_and_status(client):
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_id = _create_dealer(client)
    _create_user(
        client, dealer_id, platform_admin_token, email="a@example.ch", role="sales", accessRoles=["sales"]
    )
    _create_user(
        client,
        dealer_id,
        platform_admin_token,
        email="b@example.ch",
        role="technician",
        accessRoles=["inventory"],
    )

    response = client.get(f"/v1/dealerships/{dealer_id}/users?role=sales", headers=_bearer(platform_admin_token))
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["role"] == "sales"


def test_list_users_with_an_unknown_role_is_an_empty_page_not_a_500(client):
    """`?role=` is a free string. KAN-86's StoredEnum must treat a value
    that is no UserRole as matching nothing — as sqlalchemy.Enum did —
    never raise while the query is built."""

    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_id = _create_dealer(client)
    _create_user(
        client, dealer_id, platform_admin_token, email="a@example.ch", role="sales", accessRoles=["sales"]
    )

    response = client.get(
        f"/v1/dealerships/{dealer_id}/users?role=no-such-role", headers=_bearer(platform_admin_token)
    )

    assert response.status_code == 200, response.text
    assert response.json()["items"] == []


# --- last-manager invariant (WP-2 PR-2, Roles & Permissions rule 7 / RP-1) ----


def test_demoting_the_dealerships_only_manager_is_rejected(client):
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_id = _create_dealer(client)
    user = _create_user(client, dealer_id, platform_admin_token)  # isDealerManager=True by default
    assert user["isDealerManager"] is True

    response = client.patch(
        f"/v1/dealerships/{dealer_id}/users/{user['id']}",
        json={"isDealerManager": False},
        headers={**_bearer(platform_admin_token), "If-Match": "1"},
    )
    assert response.status_code == 400


def test_deactivating_the_dealerships_only_manager_is_rejected(client):
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_id = _create_dealer(client)
    user = _create_user(client, dealer_id, platform_admin_token)

    response = _deactivate(client, dealer_id, user, platform_admin_token)
    assert response.status_code == 400


def test_demoting_a_manager_is_allowed_when_another_active_manager_remains(client):
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_id = _create_dealer(client)
    first = _create_user(client, dealer_id, platform_admin_token, email="a@example.ch")
    second = _create_user(client, dealer_id, platform_admin_token, email="b@example.ch")
    assert first["isDealerManager"] is True and second["isDealerManager"] is True

    response = client.patch(
        f"/v1/dealerships/{dealer_id}/users/{first['id']}",
        json={"isDealerManager": False},
        headers={**_bearer(platform_admin_token), "If-Match": "1"},
    )
    assert response.status_code == 200
    assert response.json()["isDealerManager"] is False


# --- a manager by membership counts as the dealership's manager (KAN-98) --------


def _grant_membership(db_session, *, user_id: str, dealership_id: str, is_dealer_manager: bool) -> None:
    from app.platform.identity.models.dealership_membership import DealershipMembership

    db_session.add(
        DealershipMembership(
            user_id=uuid.UUID(user_id), dealership_id=uuid.UUID(dealership_id), is_dealer_manager=is_dealer_manager
        )
    )
    db_session.commit()


def test_demoting_the_last_home_manager_is_allowed_when_a_manager_by_membership_remains(client, db_session):
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_a = _create_dealer(client)
    dealer_b = _create_dealer(client)
    home_manager_of_b = _create_user(client, dealer_b, platform_admin_token, email="b@example.ch")
    sister_manager = _create_user(client, dealer_a, platform_admin_token, email="a@example.ch")
    _grant_membership(db_session, user_id=sister_manager["id"], dealership_id=dealer_b, is_dealer_manager=True)

    response = client.patch(
        f"/v1/dealerships/{dealer_b}/users/{home_manager_of_b['id']}",
        json={"isDealerManager": False},
        headers={**_bearer(platform_admin_token), "If-Match": "1"},
    )
    assert response.status_code == 200


@pytest.mark.parametrize(
    ("membership_is_manager", "member_status", "member_is_home_manager"),
    [
        (False, "active", False),
        # The original defect, moved into the count: A's manager holding a
        # plain membership in B is not B's manager.
        (False, "active", True),
        (True, "deactivated", False),
    ],
)
def test_a_plain_or_inactive_membership_does_not_count_as_another_manager(
    client, db_session, membership_is_manager, member_status, member_is_home_manager
):
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_a = _create_dealer(client)
    dealer_b = _create_dealer(client)
    home_manager_of_b = _create_user(client, dealer_b, platform_admin_token, email="b@example.ch")
    member = _create_user(
        client, dealer_a, platform_admin_token, email="a@example.ch", isDealerManager=member_is_home_manager
    )
    # dealer_a needs a manager of its own before `member` can be deactivated there.
    _create_user(client, dealer_a, platform_admin_token, email="a.mgr@example.ch")
    if member_status == "deactivated":
        assert _deactivate(client, dealer_a, member, platform_admin_token).status_code == 200
    elif member_status != "active":
        response = client.patch(
            f"/v1/dealerships/{dealer_a}/users/{member['id']}",
            json={"status": member_status},
            headers={**_bearer(platform_admin_token), "If-Match": "1"},
        )
        assert response.status_code == 200, response.text
    _grant_membership(
        db_session, user_id=member["id"], dealership_id=dealer_b, is_dealer_manager=membership_is_manager
    )

    response = client.patch(
        f"/v1/dealerships/{dealer_b}/users/{home_manager_of_b['id']}",
        json={"isDealerManager": False},
        headers={**_bearer(platform_admin_token), "If-Match": "1"},
    )
    assert response.status_code == 400


def test_manager_emails_include_an_active_manager_by_membership_only(client, db_session):
    from app.platform.public import list_dealer_manager_emails

    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_a = _create_dealer(client)
    dealer_b = _create_dealer(client)
    _create_user(client, dealer_b, platform_admin_token, email="home.b@example.ch")
    sister_manager = _create_user(client, dealer_a, platform_admin_token, email="sister.mgr@example.ch")
    plain_member = _create_user(client, dealer_a, platform_admin_token, email="plain@example.ch")
    _grant_membership(db_session, user_id=sister_manager["id"], dealership_id=dealer_b, is_dealer_manager=True)
    _grant_membership(db_session, user_id=plain_member["id"], dealership_id=dealer_b, is_dealer_manager=False)
    # Created users start `invited`; warnings go to active managers only.
    from app.platform.identity.models.user import User, UserStatus

    db_session.query(User).update({User.status: UserStatus.ACTIVE})
    db_session.commit()

    assert sorted(list_dealer_manager_emails(db_session, dealership_id=uuid.UUID(dealer_b))) == [
        "home.b@example.ch",
        "sister.mgr@example.ch",
    ]
    # A's manager list is A's home managers only — a membership elsewhere grants nothing here.
    assert sorted(list_dealer_manager_emails(db_session, dealership_id=uuid.UUID(dealer_a))) == [
        "plain@example.ch",
        "sister.mgr@example.ch",
    ]


def test_deactivating_a_sister_dealerships_last_manager_by_membership_is_rejected(client, db_session):
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    dealer_a = _create_dealer(client)
    dealer_b = _create_dealer(client)
    home_manager_of_b = _create_user(client, dealer_b, platform_admin_token, email="b@example.ch")
    sister_manager = _create_user(client, dealer_a, platform_admin_token, email="a@example.ch")
    _create_user(client, dealer_a, platform_admin_token, email="a.mgr@example.ch")  # A keeps a manager
    _grant_membership(db_session, user_id=sister_manager["id"], dealership_id=dealer_b, is_dealer_manager=True)
    demoted = client.patch(
        f"/v1/dealerships/{dealer_b}/users/{home_manager_of_b['id']}",
        json={"isDealerManager": False},
        headers={**_bearer(platform_admin_token), "If-Match": "1"},
    )
    assert demoted.status_code == 200

    response = _deactivate(client, dealer_a, sister_manager, platform_admin_token)
    assert response.status_code == 400
    assert response.json()["error"]["details"] == {"reason": "last_manager_elsewhere"}  # never names the sister dealership


# --- KAN-97: platform_admin is Nexotec staff only --------------------------
# A dealer manager passes require_write("dealership_users"), so the service
# layer is what stops them granting platform_admin, removing it, or editing
# (and so taking over) an account that holds it.


def _manager_token(dealer_id: str) -> str:
    return _token(tenant_id=uuid.UUID(dealer_id), is_dealer_manager=True)


def _list_user_emails(client, dealer_id: str) -> list[str]:
    response = client.get(
        f"/v1/dealerships/{dealer_id}/users", headers=_bearer(_token(AccessRole.PLATFORM_ADMIN))
    )
    assert response.status_code == 200, response.text
    return [u["email"] for u in response.json()["items"]]


def _get_user(client, dealer_id: str, user_id: str) -> dict:
    response = client.get(
        f"/v1/dealerships/{dealer_id}/users/{user_id}", headers=_bearer(_token(AccessRole.PLATFORM_ADMIN))
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_manager_cannot_create_a_platform_admin_user(client):
    dealer_id = _create_dealer(client)
    _create_user(client, dealer_id, _token(AccessRole.PLATFORM_ADMIN))

    response = client.post(
        f"/v1/dealerships/{dealer_id}/users",
        json=_user_payload(email="escalate@example.ch", accessRoles=["sales", "platform_admin"]),
        headers=_bearer(_manager_token(dealer_id)),
    )

    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "forbidden"
    assert "escalate@example.ch" not in _list_user_emails(client, dealer_id)


def test_manager_cannot_grant_platform_admin_to_an_existing_user(client):
    dealer_id = _create_dealer(client)
    user = _create_user(client, dealer_id, _token(AccessRole.PLATFORM_ADMIN))

    response = client.patch(
        f"/v1/dealerships/{dealer_id}/users/{user['id']}",
        json={"accessRoles": ["sales", "platform_admin"]},
        headers={**_bearer(_manager_token(dealer_id)), "If-Match": "1"},
    )

    assert response.status_code == 403, response.text
    after = _get_user(client, dealer_id, user["id"])
    assert after["accessRoles"] == ["sales"]
    assert after["version"] == 1


def test_manager_cannot_remove_platform_admin(client):
    dealer_id = _create_dealer(client)
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    _create_user(client, dealer_id, platform_admin_token, email="manager@example.ch")
    # A staff account homed in this Betrieb from before KAN-221 (the KAN-199 report).
    staff = create_legacy_staff(client, dealer_id, email="staff@example.ch")

    response = client.patch(
        f"/v1/dealerships/{dealer_id}/users/{staff['id']}",
        json={"accessRoles": ["sales"]},
        headers={**_bearer(_manager_token(dealer_id)), "If-Match": "1"},
    )

    assert response.status_code == 403, response.text
    after = _get_user(client, dealer_id, staff["id"])
    assert after["accessRoles"] == ["platform_admin"]
    assert after["version"] == 1


@pytest.mark.parametrize(
    "change",
    [
        {"authIdentityId": "stub-sub-taken-over"},
        {"email": "taken-over@example.ch"},
        {"status": "deactivated"},
        {"accessRoles": ["platform_admin"]},  # unchanged roles: still an edit of a staff account
    ],
)
def test_manager_cannot_edit_a_user_who_holds_platform_admin(client, change):
    # Option 1 (Anto, 2026-10-04): changing the login identity or email of a
    # staff account is an account takeover, so a non-platform_admin may not
    # edit such a user at all — not just its roles.
    dealer_id = _create_dealer(client)
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    _create_user(client, dealer_id, platform_admin_token, email="manager@example.ch")
    # A staff account homed in this Betrieb from before KAN-221 (the KAN-199 report).
    staff = create_legacy_staff(client, dealer_id, email="staff@example.ch")

    response = client.patch(
        f"/v1/dealerships/{dealer_id}/users/{staff['id']}",
        json=change,
        headers={**_bearer(_manager_token(dealer_id)), "If-Match": "1"},
    )

    assert response.status_code == 403, response.text
    after = _get_user(client, dealer_id, staff["id"])
    assert after == staff


def test_platform_admin_can_grant_and_remove_platform_admin(client):
    """KAN-221 PR-1: staff are created in the platform tenant; there the role
    is never taken away (the tenant homes staff only), and in a dealer's
    Betrieb it is never granted. A staff account homed in a Betrieb from
    before loses it there — the move's own step."""

    dealer_id = _create_dealer(client)
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    _create_user(client, dealer_id, platform_admin_token, email="manager@example.ch")
    platform_id = ensure_platform_tenant(client)

    created = _create_user(
        client, platform_id, platform_admin_token, email="staff@example.ch", accessRoles=["platform_admin"]
    )
    assert created["accessRoles"] == ["platform_admin"]
    kept = client.patch(
        f"/v1/dealerships/{platform_id}/users/{created['id']}",
        json={"accessRoles": ["sales"]},
        headers={**_bearer(platform_admin_token), "If-Match": "1"},
    )
    assert kept.status_code == 422, kept.text
    assert kept.json()["error"]["details"]["reason"] == "platform_tenant_holds_staff_only"

    other = _create_user(client, dealer_id, platform_admin_token, email="other@example.ch")
    granted = client.patch(
        f"/v1/dealerships/{dealer_id}/users/{other['id']}",
        json={"accessRoles": ["sales", "platform_admin"]},
        headers={**_bearer(platform_admin_token), "If-Match": "1"},
    )
    assert granted.status_code == 422, granted.text
    assert granted.json()["error"]["details"]["reason"] == "platform_admin_outside_platform_tenant"

    legacy = create_legacy_staff(client, dealer_id, email="legacy@example.ch")
    removed = client.patch(
        f"/v1/dealerships/{dealer_id}/users/{legacy['id']}",
        json={"accessRoles": ["sales"]},
        headers={**_bearer(platform_admin_token), "If-Match": "1"},
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["accessRoles"] == ["sales"]


def test_manager_can_still_edit_roles_of_ordinary_users(client):
    dealer_id = _create_dealer(client)
    user = _create_user(client, dealer_id, _token(AccessRole.PLATFORM_ADMIN))

    response = client.patch(
        f"/v1/dealerships/{dealer_id}/users/{user['id']}",
        json={"accessRoles": ["sales", "inventory"]},
        headers={**_bearer(_manager_token(dealer_id)), "If-Match": "1"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["accessRoles"] == ["inventory", "sales"]


# --- KAN-136: an explicit null on a NOT NULL field is a 422, never a 500 -----


@pytest.mark.parametrize(
    "field",
    [
        "accessRoles", "firstName", "lastName", "email", "role", "isDealerManager",
        "employmentStatus", "authIdentityId", "status",
    ],
)
def test_patching_a_not_null_field_to_null_is_a_422_and_changes_nothing(client, field):
    """`accessRoles: null` reached `sorted(... for role in None)` (500); the
    other fields reached the NOT NULL constraint on commit, which update_user
    reported as 409 "email already exists". Each is refused at the schema
    with the standard 422 body, and the row and its version stay as they were."""

    dealer_id = _create_dealer(client)
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    user = _create_user(client, dealer_id, platform_admin_token)

    response = client.patch(
        f"/v1/dealerships/{dealer_id}/users/{user['id']}",
        json={field: None},
        headers={**_bearer(platform_admin_token), "If-Match": str(user["version"])},
    )

    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "unprocessable_entity"
    assert field in error["details"]["errors"][0]["msg"]
    assert _get_user(client, dealer_id, user["id"]) == user


def test_patching_phone_to_null_still_clears_it(client):
    """phone is the one nullable column: null keeps meaning "clear it"."""

    dealer_id = _create_dealer(client)
    platform_admin_token = _token(AccessRole.PLATFORM_ADMIN)
    user = _create_user(client, dealer_id, platform_admin_token, phone="+41791234567")

    response = client.patch(
        f"/v1/dealerships/{dealer_id}/users/{user['id']}",
        json={"phone": None},
        headers={**_bearer(platform_admin_token), "If-Match": str(user["version"])},
    )

    assert response.status_code == 200, response.text
    assert response.json()["phone"] is None
