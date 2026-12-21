"""KAN-1280 (UIR-13a, split from KAN-1262; ADR-380 (4); Anto, 2026-12-21, A):
a contact may hold no role at all — a private seller in a purchase is
neither a customer nor a supplier.

- A create with `roles: []` stores no role and no customer field; leaving
  `roles` out is still a customer (KAN-464).
- A PATCH with `roles: []` takes every role away; taking the customer role
  away closes its fields as before (Q1).
- The contact list's «Rollen» filter offers «Ohne Rolle» (`none`).
- The reconciliation check of Q1 still covers a contact with no role.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.contact.models.contact import Contact, ContactLifecycleStatus, ContactRole, ContactRoleAssignment
from app.contact.reconciliation import CHECKS
from app.contact.services.contact_grid import ContactRoleFilter
from app.core.reconciliation import StateCheck, find_rows_in_state
from tests.membership_support import bearer, create_dealership, create_user, token


def _manager(dealership: str, user_id: str | None = None) -> dict[str, str]:
    return bearer(token(tenant_id=dealership, is_dealer_manager=True, user_id=user_id))


def _created(client, dealership, *, actor: str | None = None, **fields) -> dict:
    payload = {
        "firstName": "Peter",
        "lastName": "Privat",
        "language": "de",
        "emails": [{"emailType": "personal", "emailAddress": f"peter-{uuid.uuid4().hex[:8]}@example.ch"}],
        **fields,
    }
    response = client.post(
        "/v1/contacts", json=payload, headers={**_manager(dealership, actor), "Idempotency-Key": str(uuid.uuid4())}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _patch(client, dealership, contact, **body):
    return client.patch(
        f"/v1/contacts/{contact['id']}", json=body, headers={**_manager(dealership), "If-Match": str(contact["version"])}
    )


def _open_roles(engine, contact_id: str) -> list[ContactRole]:
    session = sessionmaker(bind=engine)()
    try:
        return list(
            session.scalars(
                select(ContactRoleAssignment.role).where(
                    ContactRoleAssignment.contact_id == uuid.UUID(contact_id), ContactRoleAssignment.valid_to.is_(None)
                )
            )
        )
    finally:
        session.close()


def _grid_ids(client, dealership, filter_: str) -> set[str]:
    response = client.get("/v1/contacts", params={"filter": filter_, "limit": 50}, headers=_manager(dealership))
    assert response.status_code == 200, response.text
    return {row["id"] for row in response.json()["items"]}


def test_a_contact_may_be_created_with_no_role(client, engine):
    dealership = create_dealership(client)
    # A real user of the Betrieb, so the D-24 advisor default could resolve.
    actor = create_user(client, dealership)["id"]
    plain = _created(client, dealership, actor=actor, roles=[])
    assert plain["roles"] == []
    # No customer field: the neutral lifecycle and no D-24 advisor (Q1).
    assert plain["lifecycleStatus"] == "active"
    assert plain["advisorId"] is None
    assert _open_roles(engine, plain["id"]) == []

    # Left out, `roles` is still the customer role (KAN-464).
    customer = _created(client, dealership, actor=actor)
    assert customer["roles"] == ["customer"]


def test_a_contact_with_no_role_is_refused_a_customer_field(client):
    dealership = create_dealership(client)
    plain = _created(client, dealership, roles=[])
    response = _patch(client, dealership, plain, lifecycleStatus="prospect")
    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"] == {"reason": "customer_role_required", "field": "lifecycleStatus"}


def test_every_role_can_be_taken_away(client, engine):
    dealership = create_dealership(client)
    contact = _created(client, dealership, roles=["customer", "supplier"])
    assert contact["lifecycleStatus"] == "prospect"

    cleared = _patch(client, dealership, contact, roles=[])
    assert cleared.status_code == 200, cleared.text
    body = cleared.json()
    assert body["roles"] == []
    # Taking the customer role away closes its fields, as before (Q1).
    assert body["lifecycleStatus"] == "active"
    assert body["advisorId"] is None
    assert _open_roles(engine, contact["id"]) == []

    # And a role can be given again.
    given = _patch(client, dealership, body, roles=["supplier"])
    assert given.status_code == 200, given.text
    assert given.json()["roles"] == ["supplier"]


def test_the_role_filter_offers_ohne_rolle(client):
    dealership = create_dealership(client)
    plain = _created(client, dealership, roles=[])
    customer = _created(client, dealership)
    supplier = _created(client, dealership, roles=["supplier"])

    assert _grid_ids(client, dealership, "roles:is:none") == {plain["id"]}
    assert _grid_ids(client, dealership, "roles:isNot:none") == {customer["id"], supplier["id"]}
    assert _grid_ids(client, dealership, "roles:in:none,supplier") == {plain["id"], supplier["id"]}
    assert _grid_ids(client, dealership, "roles:is:customer") == {customer["id"]}

    schema = client.get("/v1/contacts/grid-schema", headers=_manager(dealership))
    assert schema.status_code == 200, schema.text
    roles = next(field for field in schema.json()["fields"] if field["field"] == "roles")
    assert [option["value"] for option in roles["options"]] == ["customer", "supplier", "none"]
    assert roles["options"][-1]["labelKey"] == "contactEnums.role.none"


def test_the_ohne_rolle_filter_does_not_reach_another_group(client):
    mine = create_dealership(client, "Garage Eins AG")
    theirs = create_dealership(client, "Garage Fremd AG")
    _created(client, theirs, roles=[])
    assert _grid_ids(client, mine, "roles:is:none") == set()


def test_the_filter_values_are_every_role_and_none():
    assert {member.value for member in ContactRoleFilter} == {role.value for role in ContactRole} | {"none"}


def test_reconciliation_still_reports_a_customer_field_on_a_contact_with_no_role(client, engine):
    dealership = create_dealership(client)
    clean = _created(client, dealership, roles=[])
    broken = _created(client, dealership, roles=[])
    check = next(
        c for c in CHECKS
        if isinstance(c, StateCheck) and c.label == "contact without the customer role carries a customer field"
    )
    session = sessionmaker(bind=engine)()
    try:
        row = session.get(Contact, uuid.UUID(broken["id"]))
        row.lifecycle_status = ContactLifecycleStatus.PROSPECT
        session.commit()
        found = {row_id for row_id, _ in find_rows_in_state(session, check)}
    finally:
        session.close()
    assert uuid.UUID(broken["id"]) in found
    assert uuid.UUID(clean["id"]) not in found
