"""KAN-1516 (build slice 10, AS10-13, decision O-5; ADR-515): Contact's read "candidates for a
typed person" — `GET /v1/contacts/candidates`.

The candidate part of slice 10's check 1136: the typed e-mail equals one contact's → that contact
is picked beforehand; two contacts share the typed phone → none is picked. A caller of another
group gets nothing. (The plate part of 1136 — "a known plate with an unknown person picks no car" —
is the matching screen's, AS10-14, over Vehicle's own routes.)
"""

import uuid

from app.core.auth import AccessRole
from tests.contact.test_contact import (
    _bearer,
    _contact_payload,
    _create_contact,
    _create_dealer,
    _create_dealer_full,
    _token,
)


def _person(client, dealer_id: str, first: str, last: str, *, email: str | None = None, phone: str | None = None) -> dict:
    emails = [{"emailType": "personal", "emailAddress": email or f"{uuid.uuid4().hex}@example.ch"}]
    phones = [{"phoneType": "mobile", "phoneE164": phone}] if phone else []
    return _create_contact(client, dealer_id, firstName=first, lastName=last, emails=emails, phones=phones)


def _candidates(client, dealer_id: str, *, role: AccessRole = AccessRole.AFTERSALES, group_id=None, **params):
    token = _token(role, tenant_id=uuid.UUID(dealer_id), group_id=group_id)
    return client.get("/v1/contacts/candidates", params=params, headers=_bearer(token))


def _ok(client, dealer_id: str, **params) -> dict:
    response = _candidates(client, dealer_id, **params)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_typed_email_of_one_contact_picks_it(client):
    dealer = _create_dealer(client)
    keller = _person(client, dealer, "Anna", "Keller", email="anna.keller@example.ch", phone="+41791110001")
    _person(client, dealer, "Beat", "Keller", phone="+41791110002")

    body = _ok(client, dealer, email="  Anna.Keller@Example.CH ", phone="079 999 00 00", firstName="Anna", lastName="Keller")

    assert body["pickedId"] == keller["id"]
    assert body["items"][0]["id"] == keller["id"]
    assert body["items"][0]["matchedOn"] == ["email", "name"]
    assert body["items"][0]["primaryEmail"] == "anna.keller@example.ch"


def test_two_contacts_that_share_the_typed_phone_pick_nobody(client):
    dealer = _create_dealer(client)
    first = _person(client, dealer, "Hans", "Meier", phone="+41791234567")
    second = _person(client, dealer, "Rita", "Meier", phone="+41791234567")

    body = _ok(client, dealer, phone="079 123 45 67", email="unknown@example.ch", firstName="Peter", lastName="Muster")

    assert body["pickedId"] is None
    assert {item["id"] for item in body["items"]} == {first["id"], second["id"]}
    assert all(item["matchedOn"] == ["phone"] for item in body["items"])


def test_one_contact_with_the_typed_phone_is_picked_when_the_email_fits_nobody(client):
    dealer = _create_dealer(client)
    huber = _person(client, dealer, "Rita", "Huber", phone="+41791234500")

    body = _ok(client, dealer, phone="0041 79 123 45 00", email="new@example.ch")

    assert body["pickedId"] == huber["id"]


def test_an_email_two_contacts_carry_picks_nobody_whatever_the_phone_says(client):
    dealer = _create_dealer(client)
    _person(client, dealer, "Eva", "Graf", email="familie.graf@example.ch", phone="+41790000011")
    _person(client, dealer, "Urs", "Graf", email="familie.graf@example.ch")

    body = _ok(client, dealer, email="familie.graf@example.ch", phone="+41790000011")

    assert body["pickedId"] is None
    assert len(body["items"]) == 2


def test_a_name_alone_fits_but_never_picks_and_comes_after_email_or_phone_hits(client):
    dealer = _create_dealer(client)
    namesake = _person(client, dealer, "Peter", "Muster")
    by_phone = _person(client, dealer, "Paul", "Anders", phone="+41795550000")

    body = _ok(client, dealer, phone="+41 79 555 00 00", email="", firstName=" peter ", lastName="MUSTER")

    assert [item["id"] for item in body["items"]] == [by_phone["id"], namesake["id"]]
    assert body["items"][1]["matchedOn"] == ["name"]
    assert body["pickedId"] == by_phone["id"]


def test_a_last_name_alone_or_a_short_phone_fits_nobody(client):
    dealer = _create_dealer(client)
    _person(client, dealer, "Hans", "Meier", phone="+41791234567")

    assert _ok(client, dealer, lastName="Meier")["items"] == []
    assert _ok(client, dealer, phone="4567")["items"] == []
    assert _ok(client, dealer) == {"items": [], "pickedId": None}


def test_a_contact_of_a_sister_betrieb_fits_group_wide(client):
    first = _create_dealer_full(client)
    sister = _create_dealer(client, dealerGroupId=first["dealerGroupId"])
    group_id = uuid.UUID(first["dealerGroupId"])
    token = _token(is_dealer_manager=True, tenant_id=uuid.UUID(first["id"]), group_id=group_id)
    created = client.post(
        "/v1/contacts",
        json=_contact_payload(
            firstName="Sara", lastName="Brunner", emails=[{"emailType": "personal", "emailAddress": "sara.brunner@example.ch"}]
        ),
        headers=_bearer(token),
    )
    assert created.status_code == 201, created.text

    response = _candidates(client, sister, group_id=group_id, email="sara.brunner@example.ch")

    assert response.status_code == 200, response.text
    assert response.json()["pickedId"] == created.json()["id"]


def test_a_caller_of_another_group_gets_nothing(client):
    dealer = _create_dealer(client)
    _person(client, dealer, "Anna", "Keller", email="anna.keller@example.ch", phone="+41791110001")
    stranger = _create_dealer(client)

    body = _ok(client, stranger, email="anna.keller@example.ch", phone="+41791110001", firstName="Anna", lastName="Keller")

    assert body == {"items": [], "pickedId": None}


def test_a_merged_contact_is_no_candidate(client, db_session):
    from sqlalchemy import update

    from app.contact.models.contact import Contact, ContactLifecycleStatus

    dealer = _create_dealer(client)
    gone = _person(client, dealer, "Alt", "Kunde", email="alt.kunde@example.ch")
    db_session.execute(
        update(Contact).where(Contact.id == uuid.UUID(gone["id"])).values(lifecycle_status=ContactLifecycleStatus.MERGED)
    )
    db_session.commit()

    assert _ok(client, dealer, email="alt.kunde@example.ch")["items"] == []


def test_the_read_is_staff_only(client):
    """No public caller: without a token the read answers 401 (O-4, "never reachable from a public route")."""

    response = client.get("/v1/contacts/candidates", params={"email": "x@example.ch"})

    assert response.status_code == 401, response.text
