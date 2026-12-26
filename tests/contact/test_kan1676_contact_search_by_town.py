"""KAN-1676: the contact search finds a contact by its town, and by name and town together in either order.

The town is the one the list's column «Ort» shows: the usable domicile address (ADR-067). The global
search ⌘K and the pickers read the same `GET /v1/contacts?q=`. The duplicate check leaves towns out.
"""

import uuid

import pytest
from sqlalchemy import update

from app.contact.models.contact import Contact, ContactAddress
from app.core.auth import AccessRole
from app.core.base import utcnow
from tests.contact.test_contact import (
    VALID_CONTACT_ADDRESS,
    _bearer,
    _create_contact,
    _create_dealer,
    _create_dealer_full,
    _token,
)


def _address(town: str, **overrides) -> dict:
    return {**VALID_CONTACT_ADDRESS, "addressLocality": town, **overrides}


def _person(client, dealer_id: str, first: str, last: str, *towns: str) -> dict:
    return _create_contact(
        client, dealer_id, firstName=first, lastName=last, emails=[{"emailType": "personal", "emailAddress": f"{uuid.uuid4().hex}@example.ch"}],
        addresses=[_address(town) for town in towns],
    )


def _company(client, dealer_id: str, name: str, town: str) -> dict:
    return _create_contact(
        client, dealer_id, contactType="business", companyName=name, firstName=None, lastName=None,
        emails=[{"emailType": "work", "emailAddress": f"{uuid.uuid4().hex}@example.ch"}], addresses=[_address(town)],
    )


def _get(client, dealer_id: str, path: str, **params) -> list[dict]:
    token = _token(AccessRole.SALES, tenant_id=uuid.UUID(dealer_id))
    response = client.get(path, params=params, headers=_bearer(token))
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _found(client, dealer_id: str, q: str) -> set[str]:
    return {item["companyName"] or f"{item['firstName']} {item['lastName']}" for item in _get(client, dealer_id, "/v1/contacts", q=q)}


@pytest.fixture
def register(client) -> str:
    dealer_id = _create_dealer(client)
    _person(client, dealer_id, "Hans", "Meier", "Winterthur")
    _person(client, dealer_id, "Rita", "Huber", "Winterthur")
    _person(client, dealer_id, "Beat", "Meier", "Chur")
    _person(client, dealer_id, "Luc", "de Rham", "La Chaux-de-Fonds")
    _person(client, dealer_id, "Vreni", "Good", "Bad Ragaz")
    _person(client, dealer_id, "Ohne", "Adresse")
    _company(client, dealer_id, "Muster Garage AG", "Winterthur")
    _company(client, dealer_id, "Müller, Söhne & Co", "Biel/Bienne")
    _company(client, dealer_id, "Huber,Partner AG", "Wil, SG")
    return dealer_id


@pytest.mark.parametrize(
    ("typed", "found"),
    [
        ("Winterthur", {"Hans Meier", "Rita Huber", "Muster Garage AG"}),
        ("wintert", {"Hans Meier", "Rita Huber", "Muster Garage AG"}),
        ("Meier Winterthur", {"Hans Meier"}),
        ("Winterthur Meier", {"Hans Meier"}),
        ("mei winter", {"Hans Meier"}),
        ("Hans Meier Winterthur", {"Hans Meier"}),
        ("Winterthur, Meier Hans", {"Hans Meier"}),
        ("Meier, Hans, Winterthur", {"Hans Meier"}),
        ("Muster Garage AG Winterthur", {"Muster Garage AG"}),
        ("Winterthur Muster Garage AG", {"Muster Garage AG"}),
        ("La Chaux-de-Fonds", {"Luc de Rham"}),
        ("Luc de Rham La Chaux-de-Fonds", {"Luc de Rham"}),
        ("La Chaux-de-Fonds de Rham", {"Luc de Rham"}),
        ("Bad Ragaz", {"Vreni Good"}),
        ("Good Bad Ragaz", {"Vreni Good"}),
        ("Bad Ragaz Good", {"Vreni Good"}),
        # A comma counts neither in what is typed nor in what is stored.
        ("Müller, Söhne & Co Biel", {"Müller, Söhne & Co"}),
        ("Biel Müller, Söhne & Co", {"Müller, Söhne & Co"}),
        ("Müller, Söhne & Co, Biel/Bienne", {"Müller, Söhne & Co"}),
        ("Müller Söhne Biel", {"Müller, Söhne & Co"}),
        ("Huber,Partner AG Wil, SG", {"Huber,Partner AG"}),
        ("Wil, SG", {"Huber,Partner AG"}),
        # Both parts must be the same contact's.
        ("Huber Chur", set()),
        ("Meier Bern", set()),
        # A wildcard typed into the town is a character like any other.
        ("Winter_hur", set()),
        ("Meier Winter%", set()),
    ],
)
def test_a_contact_is_found_by_its_town_and_by_name_and_town_in_either_order(client, register, typed, found):
    assert _found(client, register, typed) == found


def test_the_town_searched_is_the_one_the_column_ort_shows(client, db_session):
    """Not a billing address, a second domicile, a closed or «Nicht verwenden» one, nor the frozen mirror."""

    dealer_id = _create_dealer(client)
    moved = _person(client, dealer_id, "Mia", "Moser", "Olten")
    manager = _bearer(_token(is_dealer_manager=True, tenant_id=uuid.UUID(dealer_id)))
    addresses = f"/v1/contacts/{moved['id']}/addresses"
    for body in (_address("Aarau", addressType="billing"), _address("Thun"), _address("Biel")):
        assert client.post(addresses, json=body, headers=manager).status_code == 201
    db_session.execute(update(Contact).where(Contact.id == uuid.UUID(moved["id"])).values(address_locality="Genf"))
    db_session.commit()

    def shown() -> set[str]:
        [row] = _get(client, dealer_id, "/v1/contacts", q="Moser")
        town = row["address"]["addressLocality"]
        return {t for t in ("Olten", "Aarau", "Thun", "Biel", "Genf") if t == town}

    def finding() -> set[str]:
        return {t for t in ("Olten", "Aarau", "Thun", "Biel", "Genf") if _found(client, dealer_id, t)}

    def change(town: str, body: dict) -> None:
        [row] = [a for a in client.get(addresses, headers=manager).json()["items"] if a["addressLocality"] == town]
        response = client.patch(f"{addresses}/{row['id']}", json=body, headers=manager)
        assert response.status_code == 200, response.text

    assert finding() == shown() == {"Olten"}
    change("Olten", {"validTo": utcnow().isoformat()})
    assert finding() == shown() == {"Thun"}
    change("Thun", {"doNotUse": True, "doNotUseReason": "Post kommt zurück"})
    assert finding() == shown() == {"Biel"}
    # A newer address flagged primary goes before the older one.
    newer = client.post(addresses, json=_address("Aarau"), headers=manager)
    assert newer.status_code == 201
    primary = ContactAddress.id == uuid.UUID(newer.json()["id"])
    mine = ContactAddress.contact_id == uuid.UUID(moved["id"])
    db_session.execute(update(ContactAddress).where(mine).values(is_primary=False))
    db_session.execute(update(ContactAddress).where(primary).values(is_primary=True))
    db_session.commit()
    assert finding() == shown() == {"Aarau"}
    # With no primary flagged, the oldest usable address is the one shown.
    db_session.execute(update(ContactAddress).where(mine).values(is_primary=False))
    db_session.commit()
    assert finding() == shown() == {"Biel"}


def test_a_short_list_names_who_is_called_so_before_who_lives_there(client):
    """⌘K and the pickers show the first 5 to 10 hits and name no sort: residents changed later never push
    a name hit out. A sort the request names is kept as it is."""

    dealer_id = _create_dealer(client)
    zora = _person(client, dealer_id, "Zora", "Frick", "Chur")["id"]
    _person(client, dealer_id, "Max", "Frick", "Chur")
    residents = [_person(client, dealer_id, f"Resident {n}", "Aebi", "Frick")["id"] for n in range(6)]

    short = _get(client, dealer_id, "/v1/contacts", q="Frick", limit=5)
    assert [c["lastName"] for c in short] == ["Frick", "Frick", "Aebi", "Aebi", "Aebi"]
    assert [c["id"] for c in short[1:]] == [zora, *residents[:2:-1]]
    sorted_by_change = _get(client, dealer_id, "/v1/contacts", q="Frick", limit=5, sort="updatedAt:desc")
    assert [c["id"] for c in sorted_by_change] == residents[:0:-1]


@pytest.mark.parametrize("limit", [1, 3])
def test_the_ranked_hits_page_without_a_gap_or_a_repeat(client, limit):
    dealer_id = _create_dealer(client)
    named = [_person(client, dealer_id, "Zora", "Frick", "Chur")["id"] for _ in range(2)]
    residents = [_person(client, dealer_id, "Rita", "Aebi", "Frick")["id"] for _ in range(3)]
    headers = _bearer(_token(AccessRole.SALES, tenant_id=uuid.UUID(dealer_id)))
    seen: list[str] = []
    cursor: dict[str, str] = {}
    while True:
        page = client.get("/v1/contacts", params={"q": "Frick", "limit": limit, **cursor}, headers=headers)
        assert page.status_code == 200, page.text
        seen += [c["id"] for c in page.json()["items"]]
        if page.json()["nextCursor"] is None:
            break
        cursor = {"cursor": page.json()["nextCursor"]}
    assert seen == [*named[::-1], *residents[::-1]]


@pytest.mark.parametrize("typed", ["Winterthur", "Meier Winterthur", "Winterthur Meier"])
def test_the_duplicate_check_does_not_report_everybody_from_one_town(client, register, typed):
    assert _get(client, register, "/v1/contacts/duplicate-check", q=typed) == []


def test_the_town_search_stays_in_the_dealer_group_and_hides_a_merged_contact(client, register):
    stranger = _create_dealer_full(client)["id"]
    assert _found(client, stranger, "Winterthur") == set()

    [survivor] = _get(client, register, "/v1/contacts", q="Hans Meier")
    [duplicate] = _get(client, register, "/v1/contacts", q="Rita Huber")
    merged = client.post(
        f"/v1/contacts/{duplicate['id']}/merge", json={"duplicateOfContactId": survivor["id"]},
        headers={**_bearer(_token(is_dealer_manager=True, tenant_id=uuid.UUID(register))), "If-Match": str(duplicate["version"])},
    )
    assert merged.status_code == 200, merged.text
    assert _found(client, register, "Winterthur") == {"Hans Meier", "Muster Garage AG"}
