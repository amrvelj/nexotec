"""KAN-1788 (Anto, 2026-12-27, 1 A): the Sales list finds a deal by its cancelled contract's number.

Cancelling a contract made from an offer gives the deal's one row back to the offer (KAN-409), and
the row drops the contract's number. The search box still finds that row by the whole number, and
the row says which cancelled contract it was found by (`cancelledContractNumber`), only then."""

import uuid

import pytest

from app.core.auth import AccessRole, create_access_token
from app.sales.models.offer import OfferStatus
from app.sales.services.contract import cancel_contract, create_contract
from app.sales.services.contract_reopen import reopen_contract
from app.sales.services.deal import offers_of_a_cancelled_contract
from app.sales.services.deal_projection import upsert_deal_projection
from app.sales.services.offer import create_offer
from tests.token_support import dealer_group_of

ACTOR = uuid.uuid4()


def _list(client, tenant_id: uuid.UUID, **params) -> dict:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.SALES}),
    )
    response = client.get("/v1/sales/deals", params=params, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    return response.json()


def _found(client, tenant_id: uuid.UUID, **params) -> list[tuple[str, str | None]]:
    """Each row's id with the cancelled contract it says it was found by; the count holds the same rows."""

    body = _list(client, tenant_id, **params)
    assert body["total"] == len(body["items"])
    return [(row["id"], row["cancelledContractNumber"]) for row in body["items"]]


def _open_offer(db, tenant_id: uuid.UUID, *, contact: str = "Anna Meier", vehicle: str = "VW Golf 1.5 TSI"):
    offer = create_offer(db, tenant_id=tenant_id, actor_id=ACTOR)
    offer.contact_label, offer.vehicle_label, offer.status = contact, vehicle, OfferStatus.OPEN
    upsert_deal_projection(db, offer=offer)
    db.commit()
    return offer


def _cancelled(db, tenant_id: uuid.UUID, **labels):
    """A sent offer, and the contract made from it and cancelled again."""

    offer = _open_offer(db, tenant_id, **labels)
    contract = create_contract(db, tenant_id=tenant_id, offer=offer, actor_id=ACTOR)
    contract = cancel_contract(db, contract=contract, reason="financing fell through", actor_id=ACTOR)
    return offer, contract


def test_the_whole_number_of_a_cancelled_contract_finds_its_offers_one_row(client, db_session):
    tenant = uuid.uuid4()
    offer, contract = _cancelled(db_session, tenant)
    _cancelled(db_session, tenant)
    number = contract.contract_number

    for typed in (number, number.lower(), f" {number} "):
        assert _found(client, tenant, q=typed) == [(str(offer.id), number)]
    (row,) = _list(client, tenant, q=number)["items"]
    # The row is the offer's as before: it carries no contract.
    assert (row["entityType"], row["number"], row["status"]) == ("offer", offer.offer_number, "open")
    assert (row["contractId"], row["contractNumber"]) == (None, None)


def test_a_row_found_by_anything_else_says_nothing_of_the_cancelled_contract(client, db_session):
    tenant = uuid.uuid4()
    offer, _ = _cancelled(db_session, tenant)

    for params in ({}, {"q": offer.offer_number}, {"q": "meier"}, {"q": "Golf 1.5"}):
        assert _found(client, tenant, **params) == [(str(offer.id), None)]


def test_a_row_that_carries_the_typed_number_itself_says_nothing_either(client, db_session):
    """A Betrieb may number its offers and its contracts alike (`{year}-{counter}` for both)."""

    tenant = uuid.uuid4()
    offer, contract = _cancelled(db_session, tenant)
    offer.offer_number = contract.contract_number
    upsert_deal_projection(db_session, offer=offer)
    db_session.commit()

    assert _found(client, tenant, q=contract.contract_number) == [(str(offer.id), None)]


@pytest.mark.parametrize(
    "part", [lambda n: n[:-1], lambda n: n[2:], lambda n: n.replace("-", "_"), lambda n: "%"],
    ids=["without its last figure", "without its prefix", "an underscore", "a percent sign"],
)
def test_a_part_of_the_number_finds_nothing_and_no_letter_is_a_wildcard(client, db_session, part):
    tenant = uuid.uuid4()
    offer, contract = _cancelled(db_session, tenant)
    offer.offer_number = "OFFERTE-A"  # the default ranges count alike: `O-000001`, `C-000001`
    upsert_deal_projection(db_session, offer=offer)
    db_session.commit()

    assert _found(client, tenant, q=part(contract.contract_number)) == []


def test_another_betriebs_cancelled_contract_neither_lists_nor_marks_a_row(client, db_session):
    ours, theirs = uuid.uuid4(), uuid.uuid4()
    offer, contract = _cancelled(db_session, ours)
    _, other = _cancelled(db_session, theirs)
    # Each Betrieb counts for itself, so both hold this number.
    assert other.contract_number == contract.contract_number

    assert _found(client, ours, q=contract.contract_number) == [(str(offer.id), contract.contract_number)]
    assert _found(client, uuid.uuid4(), q=contract.contract_number) == []
    # The list is scoped again by itself; the lookup before it never leaves the Betrieb either.
    assert offers_of_a_cancelled_contract(db_session, tenant_id=ours, number=contract.contract_number) == {
        offer.id: contract.contract_number
    }


def test_the_count_and_the_pages_hold_the_row_beside_the_others_the_search_finds(client, db_session):
    tenant = uuid.uuid4()
    offer, contract = _cancelled(db_session, tenant)
    number = contract.contract_number
    noted = [_open_offer(db_session, tenant, vehicle=f"Ersatz zu {number} ({i})") for i in range(2)]
    _open_offer(db_session, tenant)

    seen, cursor = [], None
    for _ in range(3):
        body = _list(client, tenant, q=number, limit=1, sort="number:asc", **({"cursor": cursor} if cursor else {}))
        assert (body["total"], body["totalIsEstimate"], len(body["items"])) == (3, False, 1)
        seen.append((body["items"][0]["id"], body["items"][0]["cancelledContractNumber"]))
        cursor = body["nextCursor"]
    assert cursor is None
    assert seen == [(str(offer.id), number), (str(noted[0].id), None), (str(noted[1].id), None)]


def test_the_tabs_and_filters_narrow_it_as_they_do_every_search(client, db_session):
    tenant = uuid.uuid4()
    offer, contract = _cancelled(db_session, tenant)
    hit = [(str(offer.id), contract.contract_number)]

    assert _found(client, tenant, q=contract.contract_number, entityType="offer") == hit
    assert _found(client, tenant, q=contract.contract_number, entityType="contract") == []
    assert _found(client, tenant, q=contract.contract_number, filter="status:in:open") == hit
    assert _found(client, tenant, q=contract.contract_number, filter="status:in:cancelled") == []


def test_an_offer_contracted_again_is_found_by_both_its_contracts_in_one_row(client, db_session):
    tenant = uuid.uuid4()
    offer, first = _cancelled(db_session, tenant)
    second = create_contract(db_session, tenant_id=tenant, offer=offer, actor_id=ACTOR)

    (row,) = _list(client, tenant, q=first.contract_number)["items"]
    assert (row["id"], row["contractNumber"]) == (str(offer.id), second.contract_number)
    assert row["cancelledContractNumber"] == first.contract_number
    assert _found(client, tenant, q=second.contract_number) == [(str(offer.id), None)]


def test_a_cancelled_contract_that_keeps_its_row_or_is_reopened_needs_no_word(client, db_session):
    tenant = uuid.uuid4()
    direct = create_contract(db_session, tenant_id=tenant, offer=None, actor_id=ACTOR)
    direct = cancel_contract(db_session, contract=direct, reason="typed twice", actor_id=ACTOR)
    assert _found(client, tenant, q=direct.contract_number) == [(str(direct.id), None)]

    offer, contract = _cancelled(db_session, tenant)
    reopen_contract(
        db_session, contract=contract, version_seen=contract.version, group_id=dealer_group_of(str(tenant)), actor_id=ACTOR,
    )
    assert _found(client, tenant, q=contract.contract_number) == [(str(offer.id), None)]


@pytest.mark.parametrize("params", [{}, {"draftByNumber": "true"}])
def test_a_draft_stays_off_the_list(client, db_session, params):
    """Drafts never show on the grid (Anto, 2026-10-20). The screens make a contract from a sent offer
    only; one made from a draft through the API gives the row back to the draft."""

    tenant = uuid.uuid4()
    offer = create_offer(db_session, tenant_id=tenant, actor_id=ACTOR)
    contract = create_contract(db_session, tenant_id=tenant, offer=offer, actor_id=ACTOR)
    cancel_contract(db_session, contract=contract, reason="too early", actor_id=ACTOR)

    assert _found(client, tenant, q=contract.contract_number, **params) == []
