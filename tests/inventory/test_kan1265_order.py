"""KAN-1265 PR 9a-1: «Bestellung erfassen» — who the dealer ordered a car not yet bought from, when,
and the delivery date (Anto, 24.12.2026: the dealer enters it, on every car not yet bought). Over
HTTP, on Postgres.

- `PATCH /v1/inventory/stock-items/{id}/order` (If-Match on the stock item, the `stock_acquisition`
  row) takes `orderedFromContactId`, `orderDate`, `expectedDelivery`: a field left out is kept, an
  explicit null clears it. It answers the stock read, which names the supplier (`orderedFromLabel`).
- The supplier is a contact of the group, not merged; unlike the booking's, it needs no supplier
  role. The 422s are the booking's (`supplier_contact_unknown`, `supplier_contact_merged`).
- Refused (409) on a car whose purchase is booked (`order_purchase_booked`) and on a trade-in
  (`order_trade_in`: by its contract, or by the VIN its contract holds).
- Audited on the car: the first save of an order is one `order_recorded` row, every later one a row
  per changed field. A save that changes nothing steps no version and writes no row.
- The storno clears the booking's supplier, never the order's; the booking leaves the order alone.
"""

from __future__ import annotations

import datetime as dt
import uuid

from app.core.audit import list_audit_events
from app.core.auth import AccessRole
from app.inventory.models.stock_item import StockItem
from tests.inventory.test_kan1265_history import (
    _buy,
    _car,
    _contact,
    _garage,
    _headers,
    _in_session,
    _merge,
    _storno,
    _user,
)
from tests.stock_support import supplier_contact


def _path(item_id) -> str:
    return f"/v1/inventory/stock-items/{item_id}/order"


def _version(client, headers, item_id) -> int:
    response = client.get(f"/v1/inventory/stock-items/{item_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["version"]


def _order(client, headers, item_id, body: dict, *, version: int | None = None):
    v = _version(client, headers, item_id) if version is None else version
    return client.patch(_path(item_id), json=body, headers={**headers, "If-Match": str(v)})


def _rows(engine, item_id: uuid.UUID) -> list:
    def work(session):
        item = session.get(StockItem, item_id)
        return [
            row
            for row in list_audit_events(session, entity_type="stock_item", entity_id=item.id, tenant_id=item.tenant_id)
            if row.action.startswith("order_")
        ]

    return _in_session(engine, work)


def test_the_order_is_recorded_and_answered_with_the_suppliers_name(client, engine):
    betrieb = _garage(client, engine)
    peter = _user(engine, betrieb, "Peter", "Keller")
    headers = _headers(engine, betrieb, user_id=peter)
    item_id = _car(engine, betrieb, actor_id=None)
    amag = _contact(engine, betrieb, "Marco Amag")
    before = _version(client, headers, item_id)

    response = _order(
        client, headers, item_id,
        {"orderedFromContactId": str(amag), "orderDate": "2026-11-03", "expectedDelivery": "2027-01-25"},
        version=before,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["orderedFromContactId"] == str(amag)
    assert body["orderedFromLabel"] == "Marco Amag"
    assert (body["orderDate"], body["expectedDelivery"]) == ("2026-11-03", "2027-01-25")
    assert body["version"] == before + 1
    (row,) = _rows(engine, item_id)
    assert row.action == "order_recorded"
    assert row.actor_id == peter
    assert row.after == {
        "orderedFromContactId": str(amag), "orderedFromLabel": "Marco Amag",
        "orderDate": "2026-11-03", "expectedDelivery": "2027-01-25",
    }


def test_a_field_left_out_is_kept_and_an_explicit_null_clears_it(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    amag = _contact(engine, betrieb, "Marco Amag")
    _order(client, headers, item_id, {"orderedFromContactId": str(amag), "orderDate": "2026-11-03"})

    kept = _order(client, headers, item_id, {"expectedDelivery": "2027-01-25"}).json()
    assert (kept["orderedFromContactId"], kept["orderDate"], kept["expectedDelivery"]) == (
        str(amag), "2026-11-03", "2027-01-25",
    )

    cleared = _order(client, headers, item_id, {"orderedFromContactId": None, "orderDate": None}).json()
    assert (cleared["orderedFromContactId"], cleared["orderedFromLabel"], cleared["orderDate"]) == (None, None, None)
    assert cleared["expectedDelivery"] == "2027-01-25"


def test_later_saves_write_a_row_per_changed_field_with_before_and_after(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    amag = _contact(engine, betrieb, "Marco Amag")
    emil = _contact(engine, betrieb, "Emil Frey")
    _order(client, headers, item_id, {"orderDate": "2026-11-03"})

    _order(
        client, headers, item_id,
        {"orderedFromContactId": str(amag), "orderDate": "2026-11-04", "expectedDelivery": "2027-01-25"},
    )
    _order(client, headers, item_id, {"orderedFromContactId": str(emil), "orderDate": "2026-11-04"})

    rows = _rows(engine, item_id)
    assert [r.action for r in rows] == [
        "order_recorded",
        "order_supplier_changed", "order_date_changed", "order_delivery_changed",
        "order_supplier_changed",
    ]
    assert rows[0].after == {
        "orderedFromContactId": None, "orderedFromLabel": None, "orderDate": "2026-11-03", "expectedDelivery": None,
    }
    assert (rows[1].before, rows[1].after) == (
        {"orderedFromContactId": None, "orderedFromLabel": None},
        {"orderedFromContactId": str(amag), "orderedFromLabel": "Marco Amag"},
    )
    assert (rows[2].before, rows[2].after) == ({"orderDate": "2026-11-03"}, {"orderDate": "2026-11-04"})
    assert (rows[3].before, rows[3].after) == ({"expectedDelivery": None}, {"expectedDelivery": "2027-01-25"})
    assert rows[4].after == {"orderedFromContactId": str(emil), "orderedFromLabel": "Emil Frey"}


def test_a_save_that_changes_nothing_keeps_the_version_and_writes_no_row(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    amag = _contact(engine, betrieb, "Marco Amag")
    first = _order(client, headers, item_id, {"orderedFromContactId": str(amag), "orderDate": "2026-11-03"}).json()

    again = _order(
        client, headers, item_id, {"orderedFromContactId": str(amag), "orderDate": "2026-11-03"},
        version=first["version"],
    )
    empty = _order(client, headers, item_id, {}, version=first["version"])

    assert again.status_code == 200, again.text
    assert again.json()["version"] == first["version"]
    assert empty.json()["version"] == first["version"]
    assert len(_rows(engine, item_id)) == 1


def test_clearing_every_field_writes_a_row_each_and_a_new_order_is_recorded_again(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    amag = _contact(engine, betrieb, "Marco Amag")
    full = {"orderedFromContactId": str(amag), "orderDate": "2026-11-03", "expectedDelivery": "2027-01-25"}
    _order(client, headers, item_id, full)

    _order(client, headers, item_id, {"orderedFromContactId": None, "orderDate": None, "expectedDelivery": None})
    _order(client, headers, item_id, {"orderDate": "2026-12-01"})

    assert [r.action for r in _rows(engine, item_id)] == [
        "order_recorded", "order_supplier_changed", "order_date_changed", "order_delivery_changed", "order_recorded",
    ]


def test_a_car_whose_purchase_is_booked_is_refused_and_a_stornoed_one_takes_it_again(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    _buy(engine, item_id, actor_id=uuid.uuid4())

    refused = _order(client, headers, item_id, {"orderDate": "2026-11-03"})

    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"]["reason"] == "order_purchase_booked"
    assert _rows(engine, item_id) == []

    _storno(engine, item_id, actor_id=uuid.uuid4())
    assert _order(client, headers, item_id, {"orderDate": "2026-11-03"}).status_code == 200


def test_a_trade_in_is_refused_by_its_contract_and_by_the_vin_its_contract_holds(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    by_contract = _car(engine, betrieb, actor_id=None)
    by_vin = _car(engine, betrieb, actor_id=None)

    def as_trade_ins(session):
        session.get(StockItem, by_contract).pipeline_ref = f"contract:{uuid.uuid4()}:trade_in"
        session.get(StockItem, by_vin).trade_in_vin = "WVWZZZ1KZAW000001"
        session.commit()

    _in_session(engine, as_trade_ins)

    for item_id in (by_contract, by_vin):
        refused = _order(client, headers, item_id, {"orderDate": "2026-11-03"})
        assert refused.status_code == 409, refused.text
        assert refused.json()["error"]["details"]["reason"] == "order_trade_in"


def test_the_car_a_contract_ordered_takes_an_order(client, engine):
    betrieb = _garage(client, engine)
    item_id = _car(engine, betrieb, actor_id=None)

    def as_ordered(session):
        session.get(StockItem, item_id).pipeline_ref = f"contract:{uuid.uuid4()}:manual"
        session.commit()

    _in_session(engine, as_ordered)

    assert _order(client, _headers(engine, betrieb), item_id, {"orderDate": "2026-11-03"}).status_code == 200


def test_an_unknown_another_groups_or_a_merged_contact_is_refused(client, engine):
    betrieb = _garage(client, engine)
    other = _garage(client, engine, name="Garage Anders AG")
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    elsewhere = _contact(engine, other, "Hans Fremd")
    duplicate = _contact(engine, betrieb, "Marco Amag")
    _merge(engine, duplicate, into=_contact(engine, betrieb, "Marco Amag-Huber"))

    for contact_id, reason in (
        (uuid.uuid4(), "supplier_contact_unknown"),
        (elsewhere, "supplier_contact_unknown"),
        (duplicate, "supplier_contact_merged"),
    ):
        refused = _order(client, headers, item_id, {"orderedFromContactId": str(contact_id)})
        assert refused.status_code == 422, refused.text
        assert refused.json()["error"]["details"] == {"reason": reason, "field": "orderedFromContactId"}
    assert _rows(engine, item_id) == []


def test_a_business_without_the_supplier_role_is_accepted(client, engine):
    betrieb = _garage(client, engine)
    item_id = _car(engine, betrieb, actor_id=None)
    importer = _in_session(
        engine,
        lambda session: supplier_contact(
            session, tenant_id=uuid.UUID(betrieb), name="AMAG Import AG", business=True, roles=("customer",)
        ),
    )

    response = _order(client, _headers(engine, betrieb), item_id, {"orderedFromContactId": str(importer)})

    assert response.status_code == 200, response.text
    assert response.json()["orderedFromLabel"] == "AMAG Import AG"


def test_a_stale_if_match_is_409_and_a_sales_user_403_and_another_betriebs_car_404(client, engine):
    betrieb = _garage(client, engine)
    other = _garage(client, engine, name="Garage Anders AG")
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    version = _version(client, headers, item_id)

    stale = _order(client, headers, item_id, {"orderDate": "2026-11-03"}, version=version + 1)
    sales = _order(client, _headers(engine, betrieb, AccessRole.SALES), item_id, {"orderDate": "2026-11-03"}, version=version)
    foreign = client.patch(
        _path(item_id), json={"orderDate": "2026-11-03"}, headers={**_headers(engine, other), "If-Match": str(version)}
    )
    no_if_match = client.patch(_path(item_id), json={"orderDate": "2026-11-03"}, headers=headers)

    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["details"]["currentVersion"] == version
    assert sales.status_code == 403, sales.text
    assert foreign.status_code == 404, foreign.text
    assert no_if_match.status_code == 400, no_if_match.text
    assert _rows(engine, item_id) == []


def test_the_storno_and_the_booking_leave_the_order_alone(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    amag = _contact(engine, betrieb, "Marco Amag")
    _order(
        client, headers, item_id,
        {"orderedFromContactId": str(amag), "orderDate": "2026-11-03", "expectedDelivery": "2027-01-25"},
    )

    _buy(engine, item_id, actor_id=uuid.uuid4(), supplier="Emil Frey")
    _storno(engine, item_id, actor_id=uuid.uuid4())

    def order_of(session):
        item = session.get(StockItem, item_id)
        return (
            item.ordered_from_contact_id, item.ordered_from_label, item.order_date, item.expected_delivery,
            item.supplier_contact_id,
        )

    assert _in_session(engine, order_of) == (amag, "Marco Amag", dt.date(2026, 11, 3), dt.date(2027, 1, 25), None)
