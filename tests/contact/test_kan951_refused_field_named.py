"""KAN-951 — a refused contact value is said by its field.

The screens say «IBAN: …», «E-Mail-Adresse: …», «Telefonnummer: …» from the
field a schema 422 names (`details.errors[].loc`, the camelCase body field,
`frontend/apps/dms/src/shared/fieldRefusal.ts`). These tests hold that
contract on the endpoints the screens call (the create dialog's in-row
phone check is held to the API's rule by `tests/test_kan951_e164_rule_shared.py`).
"""

import uuid

from app.core.auth import AccessRole, create_access_token
from tests.dealership_support import valid_uid
from tests.token_support import dealer_group_of


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _platform_token() -> str:
    return create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        group_id=uuid.uuid4(),
        roles=frozenset({AccessRole.PLATFORM_ADMIN}),
        is_dealer_manager=False,
    )


def _sales_token(client) -> str:
    dealer = client.post(
        "/v1/dealerships",
        json={
            "legalName": "Garage Musterbetrieb AG",
            "franchiseType": "independent",
            "address": {
                "street": "Bahnhofstrasse",
                "houseNumber": "1",
                "postalCode": "8001",
                "locality": "Zürich",
                "canton": "ZH",
            },
            "phone": "+41441234567",
            "uid": valid_uid(),
        },
        headers=_bearer(_platform_token()),
    )
    assert dealer.status_code == 201, dealer.text
    dealer_id = dealer.json()["id"]
    user = client.post(
        f"/v1/dealerships/{dealer_id}/users",
        json={
            "firstName": "Sam",
            "lastName": "Sales",
            "email": f"sam-{uuid.uuid4().hex[:8]}@example.ch",
            "role": "sales",
            "accessRoles": ["sales"],
            "isDealerManager": False,
            "authIdentityId": f"stub-sub-{uuid.uuid4()}",
        },
        headers=_bearer(_platform_token()),
    )
    assert user.status_code == 201, user.text
    return create_access_token(
        user_id=uuid.UUID(user.json()["id"]),
        tenant_id=uuid.UUID(dealer_id),
        group_id=dealer_group_of(dealer_id),
        roles=frozenset({AccessRole.SALES}),
        is_dealer_manager=True,
    )


def _refused_fields(resp) -> list[tuple]:
    assert resp.status_code == 422, resp.text
    return [tuple(e["loc"]) for e in resp.json()["error"]["details"]["errors"]]


def _create(client, token: str) -> dict:
    resp = client.post(
        "/v1/contacts",
        json={
            "firstName": "Ada",
            "lastName": "Byron",
            "language": "de",
            "emails": [{"emailType": "personal", "emailAddress": "ada@example.ch"}],
        },
        headers=_bearer(token),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_a_create_names_the_row_field_it_refuses(client):
    token = _sales_token(client)
    resp = client.post(
        "/v1/contacts",
        json={
            "firstName": "Ada",
            "lastName": "Byron",
            "language": "de",
            "emails": [{"emailType": "personal", "emailAddress": "keine-email"}],
            "phones": [{"phoneType": "mobile", "phoneE164": "+4112"}],
        },
        headers=_bearer(token),
    )
    assert set(_refused_fields(resp)) == {("body", "phones", 0, "phoneE164"), ("body", "emails", 0, "emailAddress")}


def test_a_channel_row_names_its_field(client):
    token = _sales_token(client)
    contact = _create(client, token)
    email = client.post(
        f"/v1/contacts/{contact['id']}/emails",
        json={"emailType": "work", "emailAddress": "keine-email"},
        headers=_bearer(token),
    )
    phone = client.post(
        f"/v1/contacts/{contact['id']}/phones",
        json={"phoneType": "mobile", "phoneE164": "+4112"},
        headers=_bearer(token),
    )
    assert _refused_fields(email) == [("body", "emailAddress")]
    assert _refused_fields(phone) == [("body", "phoneE164")]


def test_an_iban_patch_names_the_iban(client):
    token = _sales_token(client)
    contact = _create(client, token)
    resp = client.patch(
        f"/v1/contacts/{contact['id']}",
        json={"iban": "CH00 1234"},
        headers={**_bearer(token), "If-Match": str(contact["version"])},
    )
    assert _refused_fields(resp) == [("body", "iban")]
