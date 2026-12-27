"""KAN-1668: how many workshop orders a contact has, open and done, and the list narrowed to them.

- One function sorts the states (criterion 1); a contact's orders are those naming it in any role (2).
- The counts (3), the list's `contactId` and `contactOrders` (4), a merged contact (6).
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import update

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
from app.aftersales.services.contact_orders import ContactOrders, standing_of, states_that_are
from app.core.auth import AccessRole
from app.core.permissions import ModuleCode
from tests.aftersales.service_order_support import (
    Betrieb,
    create_order,
    headers,
    make_betrieb,
    make_contact,
    make_vehicle,
)
from tests.aftersales.test_kan837_order_follows_merge import _deliver_contact, _merge_contact

DRAFT, ACCEPTED = ServiceOrderState.DRAFT, ServiceOrderState.ACCEPTED
READY, CANCELLED = ServiceOrderState.READY_FOR_BILLING, ServiceOrderState.CANCELLED


@pytest.fixture()
def betrieb(client, db_session) -> Betrieb:
    return make_betrieb(client, db_session)


def _order(client, db_session, betrieb: Betrieb, contact_id, state: ServiceOrderState = DRAFT, **roles) -> dict:
    response = create_order(client, betrieb, contact_id, make_vehicle(db_session), **{k: str(v) for k, v in roles.items()})
    assert response.status_code == 201, response.text
    if state is not DRAFT:
        db_session.execute(update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(response.json()["id"])).values(state=state))
        db_session.commit()
    return response.json()


def _get_counts(client, betrieb: Betrieb, *contact_ids, request_headers=None, **params):
    return client.get(
        "/v1/service-orders/contact-counts",
        params={"contactId": [str(each) for each in contact_ids], **params},
        headers=request_headers or headers(betrieb),
    )


def _counts(client, betrieb: Betrieb, *contact_ids, **params) -> list[tuple[str, int, int]]:
    response = _get_counts(client, betrieb, *contact_ids, **params)
    assert response.status_code == 200, response.text
    return [(row["contactId"], row["open"], row["done"]) for row in response.json()]


def _list(client, betrieb: Betrieb, **params):
    return client.get("/v1/service-orders", params=params, headers=headers(betrieb))


def _listed(client, betrieb: Betrieb, **params) -> set[str]:
    response = _list(client, betrieb, **params)
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["total"] == len(page["items"])
    return {row["id"] for row in page["items"]}


# --- criterion 1: one definition ---------------------------------------------------------------


def test_every_state_of_an_order_is_sorted():
    """A state added to `ServiceOrderState` raises here until somebody decided whether it is open, done
    or not counted."""

    sorted_states = {state: standing_of(state) for state in ServiceOrderState}
    assert sorted_states == {
        DRAFT: ContactOrders.OPEN, ACCEPTED: ContactOrders.OPEN, READY: ContactOrders.DONE, CANCELLED: None,
    }
    assert states_that_are(ContactOrders.OPEN) == [DRAFT, ACCEPTED]
    assert states_that_are(ContactOrders.DONE) == [READY]


# --- criteria 2 and 3: the counts --------------------------------------------------------------


def test_open_and_done_are_counted_and_a_cancelled_order_is_not(client, db_session, betrieb):
    contact = make_contact(db_session, betrieb, name="Meier AG")
    for state in (DRAFT, ACCEPTED, READY, READY, READY, CANCELLED):
        _order(client, db_session, betrieb, contact.id, state)
    assert _counts(client, betrieb, contact.id) == [(str(contact.id), 2, 3)]


def test_all_three_roles_count_and_two_roles_on_one_order_count_once(client, db_session, betrieb):
    meier, other = make_contact(db_session, betrieb, name="Meier AG"), make_contact(db_session, betrieb, name="Andere AG")
    # As ordering party (and, by default, invoice recipient), as invoice recipient alone, as driver alone.
    _order(client, db_session, betrieb, meier.id)
    _order(client, db_session, betrieb, other.id, invoiceRecipientContactId=meier.id)
    _order(client, db_session, betrieb, other.id, READY, driverContactId=meier.id)
    # All three on one.
    _order(client, db_session, betrieb, meier.id, READY, invoiceRecipientContactId=meier.id, driverContactId=meier.id)
    assert _counts(client, betrieb, meier.id, other.id) == [(str(meier.id), 2, 2), (str(other.id), 1, 1)]


def test_a_sister_betriebs_orders_of_the_same_contact_are_not_counted_and_not_listed(client, db_session, betrieb):
    """The contact is the group's, the order the Betrieb's (ADR-014)."""

    sister = make_betrieb(client, db_session, sister_of=betrieb)
    contact = make_contact(db_session, betrieb, name="Meier AG")
    mine = _order(client, db_session, betrieb, contact.id)
    theirs = [_order(client, db_session, sister, contact.id, state)["id"] for state in (DRAFT, READY)]
    assert _counts(client, betrieb, contact.id) == [(str(contact.id), 1, 0)]
    assert _counts(client, sister, contact.id) == [(str(contact.id), 1, 1)]
    assert _listed(client, betrieb, contactId=str(contact.id)) == {mine["id"]}
    assert _listed(client, sister, contactId=str(contact.id)) == set(theirs)


def test_a_betrieb_outside_the_group_learns_nothing_of_a_contact(client, db_session, betrieb):
    contact = make_contact(db_session, betrieb, name="Meier AG")
    _order(client, db_session, betrieb, contact.id)
    stranger = make_betrieb(client, db_session)
    assert _counts(client, stranger, contact.id) == [(str(contact.id), 0, 0)]
    assert _listed(client, stranger, contactId=str(contact.id)) == set()


def test_except_order_id_leaves_that_order_out(client, db_session, betrieb):
    contact = make_contact(db_session, betrieb, name="Meier AG")
    this = _order(client, db_session, betrieb, contact.id)
    assert _counts(client, betrieb, contact.id, exceptOrderId=this["id"]) == [(str(contact.id), 0, 0)]
    _order(client, db_session, betrieb, contact.id, READY)
    assert _counts(client, betrieb, contact.id, exceptOrderId=this["id"]) == [(str(contact.id), 0, 1)]


def test_one_to_fifty_ids_one_entry_each_in_the_order_asked_and_an_unknown_one_is_zero(client, db_session, betrieb):
    contact = make_contact(db_session, betrieb, name="Meier AG")
    _order(client, db_session, betrieb, contact.id)
    fifty = [uuid.uuid4() for _ in range(49)] + [contact.id]
    assert _counts(client, betrieb, *fifty) == [(str(each), 0, 0) for each in fifty[:-1]] + [(str(contact.id), 1, 0)]
    assert _counts(client, betrieb, contact.id, contact.id) == [(str(contact.id), 1, 0)]
    assert _get_counts(client, betrieb, *fifty, uuid.uuid4()).status_code == 422
    assert _get_counts(client, betrieb).status_code == 422


def test_who_reads_workshop_orders_reads_the_counts(client, db_session, betrieb):
    contact = make_contact(db_session, betrieb)
    for role in (AccessRole.AFTERSALES, AccessRole.PARTS, AccessRole.FINANCE, AccessRole.AUDITOR):
        assert _get_counts(client, betrieb, contact.id, request_headers=headers(betrieb, role)).status_code == 200, role
    for role in (AccessRole.SALES, AccessRole.TECHNICIAN):
        assert _get_counts(client, betrieb, contact.id, request_headers=headers(betrieb, role)).status_code == 403, role
    without = headers(betrieb, entitlements=frozenset({ModuleCode.SALES.value}))
    assert _get_counts(client, betrieb, contact.id, request_headers=without).status_code == 404


# --- criterion 4: the list ---------------------------------------------------------------------


def test_the_list_narrows_to_the_orders_the_counts_counted(client, db_session, betrieb):
    meier, other = make_contact(db_session, betrieb, name="Meier AG"), make_contact(db_session, betrieb, name="Andere AG")
    ordered = _order(client, db_session, betrieb, meier.id)["id"]
    paid = _order(client, db_session, betrieb, other.id, ACCEPTED, invoiceRecipientContactId=meier.id)["id"]
    driven = _order(client, db_session, betrieb, other.id, READY, driverContactId=meier.id)["id"]
    cancelled = _order(client, db_session, betrieb, meier.id, CANCELLED)["id"]
    _order(client, db_session, betrieb, other.id)

    narrowed = {"contactId": str(meier.id)}
    assert _counts(client, betrieb, meier.id) == [(str(meier.id), 2, 1)]
    assert _listed(client, betrieb, **narrowed, contactOrders="open") == {ordered, paid}
    assert _listed(client, betrieb, **narrowed, contactOrders="done") == {driven}
    # Without `contactOrders` every order of the contact, the cancelled ones too.
    assert _listed(client, betrieb, **narrowed) == {ordered, paid, driven, cancelled}


def test_the_narrowing_combines_with_chip_filter_search_and_sort(client, db_session, betrieb):
    meier, other = make_contact(db_session, betrieb, name="Meier AG"), make_contact(db_session, betrieb, name="Andere AG")
    first = _order(client, db_session, betrieb, meier.id)
    second = _order(client, db_session, betrieb, other.id, ACCEPTED, driverContactId=meier.id)
    third = _order(client, db_session, betrieb, meier.id, READY)
    _order(client, db_session, betrieb, other.id, READY)
    narrowed = {"contactId": str(meier.id)}

    assert _listed(client, betrieb, **narrowed, chip="ready_for_billing") == {third["id"]}
    assert _listed(client, betrieb, **narrowed, contactOrders="open", chip="ready_for_billing") == set()
    assert _listed(client, betrieb, **narrowed, contactOrders="open", filter="state:is:accepted") == {second["id"]}
    assert _listed(client, betrieb, **narrowed, q="Andere") == {second["id"]}

    # Page by page, sorted: the cursor keeps the narrowing's order.
    page = _list(client, betrieb, **narrowed, sort="orderNumber:desc", limit=2).json()
    rest = _list(client, betrieb, **narrowed, sort="orderNumber:desc", limit=2, cursor=page["nextCursor"]).json()
    assert [row["id"] for row in page["items"] + rest["items"]] == [third["id"], second["id"], first["id"]]
    assert page["total"] == 3


def test_contact_orders_without_its_contact_is_refused(client, betrieb):
    assert _list(client, betrieb, contactOrders="open").status_code == 400
    assert _list(client, betrieb, contactId=str(uuid.uuid4()), contactOrders="cancelled").status_code == 422
    assert _listed(client, betrieb, contactId=str(uuid.uuid4()), contactOrders="open") == set()


# --- criterion 6: a merged contact -------------------------------------------------------------


def test_after_a_merge_the_numbers_are_the_surviving_contacts(client, db_session, betrieb):
    duplicate = make_contact(db_session, betrieb, name="Meier")
    survivor = make_contact(db_session, betrieb, name="Meier AG")
    _order(client, db_session, betrieb, duplicate.id)
    _order(client, db_session, betrieb, duplicate.id, READY)
    # Both on one order: one order of the survivor's afterwards.
    _order(client, db_session, betrieb, survivor.id, driverContactId=duplicate.id)
    assert _counts(client, betrieb, survivor.id) == [(str(survivor.id), 1, 0)]

    duplicate_id, survivor_id = duplicate.id, survivor.id
    message = _merge_contact(db_session, duplicate_id=duplicate_id, survivor_id=survivor_id, group_id=betrieb.group_id)
    assert _deliver_contact(db_session, message)
    db_session.commit()
    assert _counts(client, betrieb, survivor_id, duplicate_id) == [(str(survivor_id), 2, 1), (str(duplicate_id), 0, 0)]
