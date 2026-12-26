"""KAN-1265 PR 13a: the purchase draft, «Später weitermachen» (Anto, 26.12.2026, rulings oo, pp, qq, rr).
Over HTTP, on Postgres.

- The draft belongs to the car (oo): any user allowed to book saves and continues it; who began it stays.
  Its prices follow the price rights (null «ohne Preise»).
- `PUT …/purchase-draft` saves the whole form; `If-Match` is the draft's own version (0 while none), the
  car's version never moves; a save that changes nothing steps nothing; a half-typed VIN is kept.
- Only a car not yet bought takes one; the booking removes it in its transaction, a refused booking keeps it (pp).
- `DELETE` («Entwurf verwerfen») is the one trace in the «Verlauf» (qq); a save leaves none.
- A removed draft's row keeps the car's counter (ADR-456): a stale `If-Match` never matches the next draft.
- The stock read names who began it and when (rr), on the list too.
"""

from __future__ import annotations

import uuid

from app.core.auth import AccessRole
from app.inventory.models.stock_item import StockItem
from tests.inventory.test_kan1265_history import (
    _car,
    _garage,
    _headers,
    _history,
    _in_session,
    _merge,
    _storno,
    _user,
)
from tests.platform.test_kan872_role_read_access import _manager, _set
from tests.stock_support import supplier_contact


def _url(item_id) -> str:
    return f"/v1/inventory/stock-items/{item_id}/purchase-draft"


def _read(client, headers, item_id) -> dict:
    response = client.get(f"/v1/inventory/stock-items/{item_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _save(client, headers, item_id, body: dict, *, version: int):
    return client.put(_url(item_id), json=body, headers={**headers, "If-Match": str(version)})


def _discard(client, headers, item_id, *, version: int):
    return client.delete(_url(item_id), headers={**headers, "If-Match": str(version)})


def _contact(engine, betrieb: str, name: str = "Peter Graf") -> uuid.UUID:
    return _in_session(engine, lambda s: supplier_contact(s, tenant_id=uuid.UUID(betrieb), name=name))


def _book(client, engine, headers, betrieb: str, item_id, **overrides):
    body = {
        "supplierContactId": str(_contact(engine, betrieb)),
        "supplierIsVatRegistered": False,
        "purchasePrice": "20000.00",
        "purchaseDate": "2026-12-20",
        "odometerKm": 42_000,
        "keyCount": 2,
        **overrides,
    }
    version = _read(client, headers, item_id)["version"]
    return client.post(
        f"/v1/inventory/stock-items/{item_id}/purchase", json=body, headers={**headers, "If-Match": str(version)}
    )


def test_a_first_save_creates_the_draft_naming_who_began_it_and_leaves_the_cars_version(client, engine):
    betrieb = _garage(client, engine)
    peter = _user(engine, betrieb, "Peter", "Keller")
    headers = _headers(engine, betrieb, user_id=peter)
    item_id = _car(engine, betrieb, actor_id=None)
    car_version = _read(client, headers, item_id)["version"]
    assert _read(client, headers, item_id)["purchaseDraft"] is None

    saved = _save(
        client, headers, item_id, {"purchasePrice": "18500.00", "odometerKm": 61_000, "tyres": "summer_mounted"}, version=0
    )

    assert saved.status_code == 200, saved.text
    draft = saved.json()
    assert draft["version"] == 1
    assert draft["startedBy"] == str(peter)
    assert draft["startedByLabel"] == "Peter Keller"
    assert (draft["purchasePrice"], draft["odometerKm"], draft["tyres"]) == ("18500.00", 61_000, "summer_mounted")
    assert draft["keyCount"] is None and draft["supplierContactId"] is None
    car = _read(client, headers, item_id)
    assert car["version"] == car_version
    assert car["purchaseDraft"] == {
        "version": 1,
        "startedAt": draft["startedAt"],
        "startedBy": str(peter),
        "startedByLabel": "Peter Keller",
        "updatedAt": draft["updatedAt"],
    }
    assert client.get(_url(item_id), headers=headers).json() == draft


def test_a_colleague_continues_it_and_who_began_it_stays(client, engine):
    betrieb = _garage(client, engine)
    peter = _user(engine, betrieb, "Peter", "Keller")
    marco = _user(engine, betrieb, "Marco", "Bernasconi")
    item_id = _car(engine, betrieb, actor_id=None)
    assert _save(client, _headers(engine, betrieb, user_id=peter), item_id, {"keyCount": 2}, version=0).status_code == 200

    # The whole form: a field left out is empty.
    continued = _save(
        client, _headers(engine, betrieb, user_id=marco), item_id, {"purchasePrice": "9900.00"}, version=1
    )

    assert continued.status_code == 200, continued.text
    draft = continued.json()
    assert draft["version"] == 2
    assert (draft["startedBy"], draft["startedByLabel"], draft["updatedBy"]) == (str(peter), "Peter Keller", str(marco))
    assert (draft["purchasePrice"], draft["keyCount"]) == ("9900.00", None)


def test_a_stale_if_match_is_refused_and_a_save_that_changes_nothing_steps_nothing(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    assert _save(client, headers, item_id, {"keyCount": 2}, version=0).status_code == 200

    # A second «first» save, and an old version, are stale.
    assert _save(client, headers, item_id, {"keyCount": 3}, version=0).status_code == 409
    assert _save(client, headers, item_id, {"keyCount": 3}, version=1).status_code == 200
    assert _save(client, headers, item_id, {"keyCount": 4}, version=1).status_code == 409

    same = _save(client, headers, item_id, {"keyCount": 3}, version=2)
    assert same.status_code == 200, same.text
    assert same.json()["version"] == 2


def test_the_form_is_kept_as_typed_within_the_columns_bounds(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)

    # A half-typed VIN and a price the booking would refuse are kept: the booking judges them.
    saved = _save(client, headers, item_id, {"vin": " wvw zzz1k ", "purchasePrice": "0.00"}, version=0)
    assert saved.status_code == 200, saved.text
    assert (saved.json()["vin"], saved.json()["purchasePrice"]) == ("WVWZZZ1K", "0.00")
    empty = _save(client, headers, item_id, {}, version=1)
    assert empty.status_code == 200 and empty.json()["vin"] is None

    for refused in (
        {"keyCount": 21},
        {"odometerKm": -1},
        {"takeOverCondition": "x" * 2001},
        {"purchasePrice": 18500},
        {"purchasePrice": "12345678901.00"},
        {"vin": "W" * 18},
        {"tyres": "none"},
    ):
        response = _save(client, headers, item_id, refused, version=2)
        assert response.status_code == 422, (refused, response.text)


def test_the_supplier_must_be_a_contact_of_the_group_and_a_merged_one_reads_as_its_survivor(client, engine):
    betrieb = _garage(client, engine)
    other = _garage(client, engine, name="Garage Anderswo AG")
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)

    foreign = _save(client, headers, item_id, {"supplierContactId": str(_contact(engine, other))}, version=0)
    assert foreign.status_code == 422, foreign.text
    assert foreign.json()["error"]["details"]["reason"] == "supplier_contact_unknown"

    duplicate = _contact(engine, betrieb, "Peter Graf (alt)")
    survivor = _contact(engine, betrieb, "Peter Graf")
    # No supplier role is needed before the booking.
    business = _in_session(
        engine, lambda s: supplier_contact(s, tenant_id=uuid.UUID(betrieb), name="Import AG", business=True, roles=())
    )
    assert _save(client, headers, item_id, {"supplierContactId": str(business)}, version=0).status_code == 200
    saved = _save(client, headers, item_id, {"supplierContactId": str(duplicate)}, version=1)
    assert saved.json()["supplierLabel"] == "Peter Graf (alt)"
    _merge(engine, duplicate, survivor)

    read = client.get(_url(item_id), headers=headers).json()
    assert (read["supplierContactId"], read["supplierLabel"]) == (str(survivor), "Peter Graf")
    merged = _save(client, headers, item_id, {"supplierContactId": str(duplicate)}, version=2)
    assert merged.status_code == 422 and merged.json()["error"]["details"]["reason"] == "supplier_contact_merged"


def test_the_booking_removes_the_draft_and_a_refused_booking_keeps_it(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    assert _save(client, headers, item_id, {"keyCount": 2}, version=0).status_code == 200

    refused = _book(client, engine, headers, betrieb, item_id, purchasePrice="0.00")
    assert refused.status_code == 422, refused.text
    assert client.get(_url(item_id), headers=headers).status_code == 200

    booked = _book(client, engine, headers, betrieb, item_id)
    assert booked.status_code == 200, booked.text
    assert booked.json()["purchaseDraft"] is None
    gone = client.get(_url(item_id), headers=headers)
    assert gone.status_code == 404
    # The booking took its place without a trace of its own.
    assert "purchase_draft_discarded" not in [e["kind"] for e in _history(client, headers, item_id)]


def test_a_bought_car_or_one_that_left_stock_takes_no_draft_and_a_storno_opens_it_again(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    assert _book(client, engine, headers, betrieb, item_id).status_code == 200

    bought = _save(client, headers, item_id, {"keyCount": 2}, version=0)
    assert bought.status_code == 409 and bought.json()["error"]["details"]["reason"] == "purchase_draft_purchase_booked"

    _storno(engine, item_id, actor_id=None)
    assert _save(client, headers, item_id, {"keyCount": 2}, version=0).status_code == 200

    def leave_stock(session):
        from app.core.base import utcnow

        session.get(StockItem, item_id).left_stock_at = utcnow()
        session.commit()

    _in_session(engine, leave_stock)
    left = _save(client, headers, item_id, {"keyCount": 3}, version=1)
    assert left.status_code == 409 and left.json()["error"]["details"]["reason"] == "purchase_draft_left_stock"


def test_discarding_is_the_one_trace_in_the_verlauf_and_a_save_leaves_none(client, engine):
    betrieb = _garage(client, engine)
    peter = _user(engine, betrieb, "Peter", "Keller")
    headers = _headers(engine, betrieb, user_id=peter)
    item_id = _car(engine, betrieb, actor_id=None)
    for version, keys in enumerate((1, 2, 3)):
        assert _save(client, headers, item_id, {"keyCount": keys}, version=version).status_code == 200
    assert [e["kind"] for e in _history(client, headers, item_id)] == ["intake"]

    assert _discard(client, headers, item_id, version=2).status_code == 409
    discarded = _discard(client, headers, item_id, version=3)

    assert discarded.status_code == 204, discarded.text
    entries = _history(client, headers, item_id)
    assert [e["kind"] for e in entries] == ["intake", "purchase_draft_discarded"]
    assert entries[1]["actorLabel"] == "Peter Keller"
    assert _read(client, headers, item_id)["purchaseDraft"] is None
    again = _discard(client, headers, item_id, version=3)
    assert again.status_code == 404
    # A new draft starts empty, by whoever begins it, its version counting on past the discarded one's.
    anna = _headers(engine, betrieb, user_id=_user(engine, betrieb, "Anna", "Meier"))
    fresh = _save(client, anna, item_id, {}, version=0)
    assert fresh.status_code == 200, fresh.text
    assert (fresh.json()["version"], fresh.json()["keyCount"], fresh.json()["startedByLabel"]) == (5, None, "Anna Meier")


def test_a_stale_if_match_from_a_removed_draft_never_matches_the_next_one(client, engine):
    """ADR-456: were the next draft to restart at version 1, a colleague still holding the discarded
    draft's version 1 would overwrite it whole, or discard it — the lost update If-Match prevents."""

    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    stale = _save(client, headers, item_id, {"keyCount": 1}, version=0).json()["version"]
    assert _discard(client, headers, item_id, version=stale).status_code == 204
    current = _save(client, headers, item_id, {"keyCount": 2, "odometerKm": 61_000}, version=0).json()

    assert current["version"] != stale
    overwrite = _save(client, headers, item_id, {"keyCount": 9}, version=stale)
    assert overwrite.status_code == 409, overwrite.text
    assert _discard(client, headers, item_id, version=stale).status_code == 409
    kept = client.get(_url(item_id), headers=headers).json()
    assert (kept["version"], kept["keyCount"], kept["odometerKm"]) == (current["version"], 2, 61_000)

    # The same after a booking and its storno: the booking's removal steps the counter too.
    assert _book(client, engine, headers, betrieb, item_id).status_code == 200
    _storno(engine, item_id, actor_id=None)
    assert _save(client, headers, item_id, {"keyCount": 1}, version=current["version"]).status_code == 409
    after_storno = _save(client, headers, item_id, {"keyCount": 1}, version=0)
    assert after_storno.status_code == 200 and after_storno.json()["version"] > current["version"] + 1


def test_leaving_stock_removes_a_draft_left_on_the_car(client, engine):
    """pp's backstop: the invoice that takes the car out of stock removes a draft a write slipped onto it."""

    from app.core.base import utcnow
    from app.inventory.models.stock_item_purchase_draft import StockItemPurchaseDraft
    from app.inventory.services.invoicing_gate import apply_finance_invoice_issued

    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    assert _save(client, headers, item_id, {"keyCount": 2, "purchasePrice": "18000.00"}, version=0).status_code == 200
    assert _book(client, engine, headers, betrieb, item_id).status_code == 200

    def slip_a_draft_back(session):
        draft = session.query(StockItemPurchaseDraft).filter_by(stock_item_id=item_id).one()
        draft.removed_at, draft.key_count = None, 2
        session.commit()

    def invoice(session):
        apply_finance_invoice_issued(session, tenant_id=uuid.UUID(betrieb), stock_item_id=item_id, invoice_ref="R-1")
        session.commit()

    _in_session(engine, slip_a_draft_back)
    assert client.get(_url(item_id), headers=headers).status_code == 200
    _in_session(engine, invoice)

    assert _read(client, headers, item_id)["leftStockAt"] is not None
    assert client.get(_url(item_id), headers=headers).status_code == 404

    def row(session):
        draft = session.query(StockItemPurchaseDraft).filter_by(stock_item_id=item_id).one()
        return draft.removed_at is not None and draft.removed_at <= utcnow(), draft.key_count, draft.purchase_price

    assert _in_session(engine, row) == (True, None, None)


def test_its_prices_follow_the_price_rights_and_a_reader_may_not_write_it(client, engine):
    betrieb = _garage(client, engine)
    manager = _manager(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    body = {"purchasePrice": "18500.00", "additionalCosts": "350.00", "keyCount": 2}
    assert _save(client, _headers(engine, betrieb), item_id, body, version=0).status_code == 200
    reader = _headers(engine, betrieb, AccessRole.AUDITOR)  # reads Bestand, writes nothing

    with_prices = client.get(_url(item_id), headers=reader).json()
    assert (with_prices["purchasePrice"], with_prices["additionalCosts"]) == ("18500.00", "350.00")
    assert _set(client, betrieb, manager, "auditor", "stock", may_read=True, with_prices=False).status_code == 200
    without = client.get(_url(item_id), headers=reader).json()
    assert (without["purchasePrice"], without["additionalCosts"], without["keyCount"]) == (None, None, 2)

    assert _save(client, reader, item_id, {}, version=1).status_code == 403
    assert _discard(client, reader, item_id, version=1).status_code == 403


def test_another_betriebs_car_is_not_found(client, engine):
    betrieb = _garage(client, engine)
    other = _garage(client, engine, name="Garage Anderswo AG")
    item_id = _car(engine, betrieb, actor_id=None)
    assert _save(client, _headers(engine, betrieb), item_id, {"keyCount": 2}, version=0).status_code == 200
    stranger = _headers(engine, other)

    assert client.get(_url(item_id), headers=stranger).status_code == 404
    assert _save(client, stranger, item_id, {"keyCount": 3}, version=1).status_code == 404
    assert _discard(client, stranger, item_id, version=1).status_code == 404


def test_the_stock_list_names_each_cars_draft(client, engine):
    betrieb = _garage(client, engine)
    peter = _user(engine, betrieb, "Peter", "Keller")
    headers = _headers(engine, betrieb, user_id=peter)
    with_draft = _car(engine, betrieb, actor_id=None)
    without = _car(engine, betrieb, actor_id=None)
    assert _save(client, headers, with_draft, {}, version=0).status_code == 200

    response = client.get("/v1/inventory/stock-items", headers=headers)

    assert response.status_code == 200, response.text
    drafts = {row["id"]: row["purchaseDraft"] for row in response.json()["items"]}
    assert drafts[str(without)] is None
    assert drafts[str(with_draft)]["startedByLabel"] == "Peter Keller"


def test_reconciliation_reports_a_draft_on_a_bought_car_a_starter_or_supplier_naming_no_one_and_a_tenant_mismatch(
    client, engine
):
    """Rule 10: the booking removes the draft, so one left on a bought car is a write that slipped past it."""

    from app.core.reconciliation import StateCheck, find_orphans, find_rows_in_state
    from app.inventory.models.stock_item_purchase_draft import StockItemPurchaseDraft
    from app.inventory.reconciliation import CHECKS

    betrieb = _garage(client, engine)
    nobody = uuid.uuid4()
    headers = _headers(engine, betrieb, user_id=nobody)
    item_id = _car(engine, betrieb, actor_id=None)
    assert _save(client, headers, item_id, {"keyCount": 2}, version=0).status_code == 200

    def findings(session) -> dict[str, list]:
        return {
            check.label: found
            for check in CHECKS
            if isinstance(check, StateCheck) and (found := find_rows_in_state(session, check))
        }

    def check_named(label: str):
        return next(c for c in CHECKS if getattr(c, "label", None) == label)

    def state(session):
        draft = session.query(StockItemPurchaseDraft).filter_by(stock_item_id=item_id).one()
        orphans = find_orphans(session, check_named("stock_item_purchase_draft.started_by -> user.id"))
        return draft.id, findings(session), orphans

    draft_id, found, orphans = _in_session(engine, state)
    assert "stock_item_purchase_draft on a car bought or out of stock" not in found
    assert (draft_id, nobody) in orphans

    def slip_past_the_booking(session):
        from decimal import Decimal

        session.get(StockItem, item_id).purchase_price = Decimal("20000.00")
        session.commit()

    _in_session(engine, slip_past_the_booking)
    _, found, _ = _in_session(engine, state)
    assert found["stock_item_purchase_draft on a car bought or out of stock"] == [(draft_id, draft_id)]

    # A removed draft's emptied row (ADR-456) on the bought car is no finding.
    def remove_it(session):
        from app.core.base import utcnow

        session.get(StockItemPurchaseDraft, draft_id).removed_at = utcnow()
        session.commit()

    _in_session(engine, remove_it)
    _, found, _ = _in_session(engine, state)
    assert "stock_item_purchase_draft on a car bought or out of stock" not in found

    # A supplier no contact holds, and a draft whose Betrieb is not its car's.
    vanished = uuid.uuid4()

    def corrupt(session):
        draft = session.get(StockItemPurchaseDraft, draft_id)
        draft.supplier_contact_id, draft.tenant_id = vanished, uuid.uuid4()
        session.commit()

    def suppliers(session):
        return find_orphans(session, check_named("stock_item_purchase_draft.supplier_contact_id -> contact.id"))

    _in_session(engine, corrupt)
    _, found, _ = _in_session(engine, state)
    assert found["stock_item_purchase_draft.tenant_id differs from its stock_item's"] == [(draft_id, draft_id)]
    assert (draft_id, vanished) in _in_session(engine, suppliers)
