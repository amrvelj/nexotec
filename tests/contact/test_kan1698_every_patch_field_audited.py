"""KAN-1698 — a PATCH that changes only `marketingConsent`, `source` or `sourceRef`
writes an audit row (before and after) and `contact.updated`.

The marketing consent is the revDSG legal basis of every marketing send
(D-17): who gave or withdrew it, and when, has to be in the contact's
«Verlauf». The second test keeps the list honest: every field `ContactUpdate`
accepts is audited, or named below with the reason it is audited elsewhere.
"""

import uuid

import pytest
from sqlalchemy import func, select

from app.contact.schemas.contact import ContactUpdate
from app.contact.services import contact as contact_service
from app.contact.services import contact_groups as contact_groups_service
from app.contact.services import roles as roles_service
from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, create_access_token
from app.core.outbox_model import OutboxMessage
from tests.dealership_support import valid_uid
from tests.token_support import dealer_group_of


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_dealer(client) -> str:
    token = create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        group_id=uuid.uuid4(),
        roles=frozenset({AccessRole.PLATFORM_ADMIN}),
        is_dealer_manager=False,
    )
    resp = client.post(
        "/v1/dealerships",
        json={
            "legalName": "Garage Musterbetrieb AG",
            "franchiseType": "independent",
            "address": {"street": "Bahnhofstrasse", "houseNumber": "1", "postalCode": "8001", "locality": "Zürich", "canton": "ZH"},
            "phone": "+41441234567",
            "uid": valid_uid(),
        },
        headers=_bearer(token),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _token(dealer_id: str) -> str:
    return create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=uuid.UUID(dealer_id),
        group_id=dealer_group_of(dealer_id),
        roles=frozenset({AccessRole.SALES}),
        is_dealer_manager=True,
    )


@pytest.mark.parametrize(
    ("body", "field", "before", "after"),
    [
        ({"marketingConsent": True}, "marketing_consent", False, True),
        ({"source": "phone"}, "source", "walk_in", "phone"),
        ({"sourceRef": "AS24-4711"}, "source_ref", None, "AS24-4711"),
    ],
)
def test_a_patch_of_the_field_alone_is_audited_and_published(client, db_session, body, field, before, after):
    dealer_id = _create_dealer(client)
    token = _token(dealer_id)
    created = client.post(
        "/v1/contacts",
        json={
            "firstName": "Ada", "lastName": "Byron", "language": "de", "source": "walk_in",
            "marketingConsent": False,
            "emails": [{"emailType": "personal", "emailAddress": "ada@example.ch"}],
        },
        headers=_bearer(token),
    )
    assert created.status_code == 201, created.text
    contact = created.json()
    contact_id = uuid.UUID(contact["id"])
    events_before = db_session.scalar(
        select(func.count()).select_from(OutboxMessage).where(
            OutboxMessage.event_type == "contact.updated", OutboxMessage.aggregate_id == contact_id
        )
    )

    resp = client.patch(
        f"/v1/contacts/{contact['id']}", json=body, headers={**_bearer(token), "If-Match": str(contact["version"])}
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["version"] == contact["version"] + 1
    updates = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == contact_id, AuditEvent.action == "update")
    ).all()
    assert len(updates) == 1
    assert updates[0].before == {field: before}
    assert updates[0].after == {field: after}
    events_after = db_session.scalar(
        select(func.count()).select_from(OutboxMessage).where(
            OutboxMessage.event_type == "contact.updated", OutboxMessage.aggregate_id == contact_id
        )
    )
    assert events_after == events_before + 1


# Fields `update_contact` takes out of its generic loop and audits under their
# own key; each is written to the same audit row as the loop's fields.
_AUDITED_OUTSIDE_THE_LOOP = {
    "tags": "full replace against the child table, audited as `tags`",
    "contact_groups": f"full replace, audited as `{contact_groups_service.AUDIT_FIELD}`",
    "roles": f"full replace, audited as `{roles_service.AUDIT_FIELD}`",
    "no_advertising": "KAN-1683: the mark, its day and its person, audited by no_advertising.set_mark",
}


def test_every_field_contact_update_accepts_is_audited_or_named():
    unaudited = {
        name
        for name in ContactUpdate.model_fields
        if name not in contact_service._AUDITED_FIELDS and name not in _AUDITED_OUTSIDE_THE_LOOP
    }
    assert unaudited == set(), (
        f"ContactUpdate accepts {sorted(unaudited)}, which a PATCH would change without an audit row or"
        " contact.updated: add it to _AUDITED_FIELDS (app/contact/services/contact.py), or name it here with the reason."
    )
