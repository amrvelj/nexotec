"""KAN-1705 (D-A-52): Nexotec staff working in a Betrieb read its Verwaltung and
none of its customer data. The agreed labour rates name a contact (the
three-column pattern), so the list and every answer carrying an agreement
leave the contact's name and id out for a staff session — and only those two
fields; the Betrieb's own roles read them as before.

Reproduced first on main 5e87174b: the staff list answered 200 with
«Helvetia Versicherungen AG», while the same session got 404 on the contact."""

import datetime as dt
import uuid

import pytest

from app.contact.models.contact import Contact, ContactLifecycleStatus
from app.core.auth import AccessRole, Principal, create_access_token, get_current_principal
from app.core.permissions import ModuleCode
from app.main import app
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from app.platform.organisation.services import labour_rates as rates_service
from tests import setup_checklist_support as s
from tests.identity_support import create_dealership, platform_admin_headers
from tests.token_support import dealer_group_of

_NAME = "Helvetia Versicherungen AG"


def _headers(user_id: str, dealership_id: uuid.UUID, *, roles=frozenset(), manager=True) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.UUID(user_id), tenant_id=dealership_id, group_id=dealer_group_of(dealership_id),
        roles=frozenset(roles), is_dealer_manager=manager,
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def agreed(client, db_session):
    """A Betrieb with Aftersales, one category and two agreements with an insurer: one in force,
    one to come (which may be withdrawn)."""

    dealership_id = uuid.UUID(create_dealership(client))
    db_session.add(ModuleEntitlement(dealership_id=dealership_id, module=ModuleCode.AFTERSALES))
    db_session.commit()
    boss = s.manager(client, db_session, dealership_id)
    headers = _headers(boss["id"], dealership_id)
    put = client.put(
        f"/v1/dealerships/{dealership_id}/setting-values/labour_rates.rates_entered",
        json={"value": {"choice": "net"}}, headers={**headers, "If-Match": "0"},
    )
    assert put.status_code == 200, put.text
    category = client.post(
        f"/v1/dealerships/{dealership_id}/labour-rate-categories", json={"name": "Mechanik"}, headers=headers
    )
    assert category.status_code == 201, category.text
    insurer = Contact(
        group_id=dealer_group_of(dealership_id), contact_number=f"K-{uuid.uuid4().hex[:10]}",
        contact_type="business", company_name=_NAME, language="de", lifecycle_status=ContactLifecycleStatus.ACTIVE,
    )
    db_session.add(insurer)
    db_session.commit()
    created = []
    for valid_from in (rates_service.today(), rates_service.today() + dt.timedelta(days=30)):
        response = client.post(
            f"/v1/dealerships/{dealership_id}/labour-rate-agreements",
            json={"contactId": str(insurer.id), "categoryId": category.json()["id"],
                  "validFrom": valid_from.isoformat(), "amount": "120.00", "entered": "net"},
            headers=headers,
        )
        assert response.status_code == 201, response.text
        created.append(response.json())
    return dealership_id, boss, insurer, created


def _list(client, dealership_id, headers):
    response = client.get(f"/v1/dealerships/{dealership_id}/labour-rate-agreements", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_staff_read_the_agreements_without_the_contact(client, db_session, agreed):
    dealership_id, boss, insurer, _ = agreed
    staff = platform_admin_headers()

    # The reproduction's other half: the contact itself is not found for this session.
    assert client.get(f"/v1/contacts/{insurer.id}", headers=staff).status_code == 404

    own = _list(client, dealership_id, _headers(boss["id"], dealership_id))
    seen = _list(client, dealership_id, staff)

    assert [row["contactLabel"] for row in own] == [_NAME, _NAME]
    assert [row["contactId"] for row in own] == [str(insurer.id)] * 2
    assert [(row["contactId"], row["contactLabel"]) for row in seen] == [(None, None)] * 2
    assert _NAME not in str(seen) and str(insurer.id) not in str(seen)
    # Everything else of the labour rates stays as it is for staff (criterion 1).
    strip = lambda rows: [{k: v for k, v in row.items() if k not in {"contactId", "contactLabel"}} for row in rows]
    assert strip(seen) == strip(own)


def test_a_withdraw_by_staff_answers_without_the_contact(client, db_session, agreed):
    dealership_id, _, insurer, created = agreed
    to_come = created[1]

    response = client.post(
        f"/v1/dealerships/{dealership_id}/labour-rate-agreements/{to_come['id']}/withdraw",
        headers={**platform_admin_headers(), "If-Match": str(to_come["version"])},
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "withdrawn"
    assert (response.json()["contactId"], response.json()["contactLabel"]) == (None, None)
    assert _NAME not in response.text and str(insurer.id) not in response.text


@pytest.mark.parametrize("role", [AccessRole.AFTERSALES, AccessRole.PARTS, AccessRole.FINANCE])
def test_the_betriebs_own_roles_read_the_contact_as_before(client, db_session, agreed, role):
    dealership_id, _, insurer, _ = agreed
    colleague = s.manager(client, db_session, dealership_id)

    rows = _list(client, dealership_id, _headers(colleague["id"], dealership_id, roles={role}, manager=False))

    assert [(row["contactId"], row["contactLabel"]) for row in rows] == [(str(insurer.id), _NAME)] * 2


# KAN-221 PR-3 fixes the token's roles: the user's (as its tests state it) or staff's own.
@pytest.mark.parametrize("roles", [frozenset(), frozenset({AccessRole.PLATFORM_ADMIN})], ids=["users", "staffs"])
def test_a_support_session_reads_the_contact_as_the_user_it_supports(client, db_session, agreed, roles):
    """KAN-1711: `acting_for` is a support session (D-A-05, D-A-24): a reason, a banner, a log — the
    staff member sees what the manager he acts for sees."""

    dealership_id, boss, insurer, _ = agreed
    acting = Principal(
        user_id=uuid.uuid4(), tenant_id=dealership_id, group_id=dealer_group_of(dealership_id),
        memberships=frozenset({dealership_id}), active_location_id=None, roles=roles, is_dealer_manager=True,
        mfa=True, acting_for=uuid.UUID(boss["id"]),
    )
    app.dependency_overrides[get_current_principal] = lambda: acting
    try:
        rows = _list(client, dealership_id, {})
    finally:
        app.dependency_overrides.pop(get_current_principal, None)

    assert [(row["contactId"], row["contactLabel"]) for row in rows] == [(str(insurer.id), _NAME)] * 2
