"""KAN-1006 PR-2: the list «Teile ohne Auftrag» (T11) — what lies there, «Abschreiben» and the
order's call «Für anderen Auftrag» (Aftersales build slice 2, sections 3.6, 3.11 and 3.19; rulings
193, 202; ADR-273, ADR-276, ADR-277).

Checks proved here, as far as this pull request builds them: 130 («use for another order» puts the
part on a line of that article; «write off» needs a reason and its right — «take on stock» is
KAN-1007's), 152 and 153 (the technician reads no list; a reader without «see purchase prices»
sees no cost), 206 (a write-off carries a number and its movement cannot be changed) and 223 (a
write-off and a part taken for an order each state a fact for Finance in the movement's step).
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.auth import AccessRole
from app.core.errors import ConflictError
from app.core.outbox_model import OutboxMessage
from app.parts import public as parts
from app.parts.models.purchase import PurchaseMovement
from tests import parts_support as p
from tests.append_only_support import assert_delete_refused, assert_update_refused
from tests.parts import article_support as a
from tests.parts import purchase_support as b


@pytest.fixture()
def g(client, db_session) -> b.Garage:
    return b.garage(client, db_session)


def _surplus(db_session, g: b.Garage, *, ordered="10", needed="8", arrived="10", unit_price="12.5000"):
    """Check 111's case: 10 ordered for a line of 8, all arrived — 2 on the list."""

    reference = uuid.uuid4()
    placed = b.order(db_session, g, b.line(g.pads, ordered, b.share(g.purpose(reference), needed), unit_price=unit_price))
    line_id = placed.shares[0].purchase_order_line_id
    b.arrive(db_session, g, reference, line_id, arrived)
    return reference, line_id, placed


def _url(g: b.Garage) -> str:
    return f"{p.base(g.dealership_id)}/without-order"


def _headers(client, db_session, g: b.Garage, *roles: AccessRole, manager: bool = False) -> dict[str, str]:
    return p.headers(client, db_session, g.dealership_id, roles=frozenset(roles), manager=manager)


def _facts(db_session, event_type: str) -> list[dict]:
    db_session.expire_all()
    return [
        m.payload
        for m in db_session.scalars(select(OutboxMessage).where(OutboxMessage.event_type == event_type).order_by(OutboxMessage.created_at))
    ]


def _places(db_session, g: b.Garage) -> dict[str, tuple[Decimal, Decimal, Decimal]]:
    db_session.expire_all()
    found: dict[str, tuple[Decimal, Decimal, Decimal]] = {}
    for placed in parts.purchase_places(db_session, dealership_id=g.dealership_id):
        q, v, u = found.get(placed.place, (Decimal(0), Decimal(0), Decimal(0)))
        found[placed.place] = (q + placed.quantity, v + placed.value, u + placed.quantity_cost_unknown)
    return found


def _assign(db_session, g: b.Garage, row_id, reference, quantity, *, article=None, location=None, key=None, sequence=None):
    purpose = g.purpose(reference, order_number="SA-2026-00077")
    if sequence is not None:
        purpose = parts.Purpose(reference=reference, sequence=sequence, order_number="SA-2026-00077")
    return parts.assign_to_purpose(
        db_session,
        dealership_id=g.dealership_id,
        actor_id=None,
        part_without_order_id=row_id,
        purpose=purpose,
        article_id=article or g.pads,
        location_id=location or g.location_id,
        quantity=Decimal(str(quantity)),
        idempotency_key=key or b.key("from_list"),
    )


# --- the list -------------------------------------------------------------------------------


def test_the_list_shows_the_surplus_with_where_it_came_from_and_its_value(client, db_session, g):
    _surplus(db_session, g)
    boss = _headers(client, db_session, g, manager=True)

    answer = client.get(_url(g), headers=boss)

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["writeOffReasonsListed"] is False
    [row] = body["items"]
    assert row["cause"] == "surplus"
    assert (row["articleNumber"], row["unit"], row["quantity"]) == ("BB-V-1182", "Stk", "2.000")
    assert row["purchaseOrderNumber"].startswith("TB-") and row["supplierName"] == "Teile Muster AG"
    assert row["cameWithOrderNumber"] == "SA-2026-00042"
    assert row["locationName"]
    assert row["cost"] == {"unitValue": "12.5000", "value": "25.0000000"}


def test_checks_152_and_153_the_technician_reads_no_list_and_without_purchase_prices_no_cost(client, db_session, g):
    _surplus(db_session, g)

    technician = client.get(_url(g), headers=_headers(client, db_session, g, AccessRole.TECHNICIAN))
    assert technician.status_code == 403

    desk = client.get(_url(g), headers=_headers(client, db_session, g, AccessRole.AFTERSALES))
    assert desk.status_code == 200 and desk.json()["items"][0]["cost"] is not None

    # Every role that reads the list by default also holds «see purchase prices» (the matrix rows
    # `parts` and `parts_purchase_prices` name the same roles; Finanzen reads Werkstatt in full
    # since KAN-872, Anto 24.12.2026). A role off the matrix reads nothing — Sales — until the
    # Betrieb's read setting opens the workshop: «ohne Preise» shows no cost, «mit Preisen» the cost.
    finance = _headers(client, db_session, g, AccessRole.FINANCE)
    assert client.get(_url(g), headers=finance).json()["items"][0]["cost"] == {"unitValue": "12.5000", "value": "25.0000000"}
    seller = _headers(client, db_session, g, AccessRole.SALES)
    assert client.get(_url(g), headers=seller).status_code == 403
    for with_prices in (False, True):
        setting = client.put(
            f"/v1/dealerships/{g.dealership_id}/read-access/sales/workshop",
            json={"mayRead": True, "withPrices": with_prices},
            headers=_headers(client, db_session, g, manager=True),
        )
        assert setting.status_code == 200, setting.text
        listed = client.get(_url(g), headers=seller)
        assert listed.status_code == 200, listed.text
        cost = listed.json()["items"][0]["cost"]
        assert cost == ({"unitValue": "12.5000", "value": "25.0000000"} if with_prices else None), with_prices


def test_check_153_the_cost_block_is_left_out_for_a_reader_without_purchase_prices(client, db_session, g, monkeypatch):
    """The API's own rule, proved red without the matrix: the reader is told it may not see
    purchase prices, and the cost block is null while the row is still listed."""

    from app.parts.api import without_order as route

    _surplus(db_session, g)
    monkeypatch.setattr(route, "_sees_cost", lambda db, principal: False)
    answer = client.get(_url(g), headers=_headers(client, db_session, g, AccessRole.PARTS))
    assert answer.status_code == 200
    [row] = answer.json()["items"]
    assert row["cost"] is None and row["quantity"] == "2.000"


def test_a_betrieb_without_aftersales_has_no_list_and_another_betriebs_list_is_404(client, db_session, g):
    other = p.betrieb(client, db_session)
    boss = _headers(client, db_session, g, manager=True)
    assert client.get(f"{p.base(other)}/without-order", headers=boss).status_code == 404

    without = p.betrieb(client, db_session, modules=())
    own = p.headers(client, db_session, without, manager=True)
    # A module the Betrieb does not hold answers as if nothing were there.
    assert client.get(f"{p.base(without)}/without-order", headers=own).status_code == 404


# --- «Abschreiben» ----------------------------------------------------------------------------


def test_check_130_a_write_off_needs_its_right_ruling_193(client, db_session, g):
    _surplus(db_session, g)
    [row] = client.get(_url(g), headers=_headers(client, db_session, g, manager=True)).json()["items"]
    body = {"quantity": "1", "reasonText": "Beschädigt"}

    for role in (AccessRole.AFTERSALES, AccessRole.TECHNICIAN):
        refused = client.post(f"{_url(g)}/{row['id']}/write-off", json=body, headers=_headers(client, db_session, g, role))
        assert refused.status_code == 403, role

    done = client.post(f"{_url(g)}/{row['id']}/write-off", json=body, headers=_headers(client, db_session, g, AccessRole.PARTS))
    assert done.status_code == 201, done.text
    assert done.json()["remaining"]["quantity"] == "1.000"


def test_check_130_and_206_a_write_off_is_numbered_with_a_reason_a_name_and_a_time(client, db_session, engine, g):
    _surplus(db_session, g)
    boss = _headers(client, db_session, g, manager=True)
    [row] = client.get(_url(g), headers=boss).json()["items"]

    without_reason = client.post(f"{_url(g)}/{row['id']}/write-off", json={"quantity": "1"}, headers=boss)
    assert without_reason.status_code == 422
    assert a.reason(without_reason.json()) == "parts_write_off_reason_required"

    done = client.post(f"{_url(g)}/{row['id']}/write-off", json={"quantity": "2", "reasonText": "Beschädigt"}, headers=boss)

    assert done.status_code == 201, done.text
    first = done.json()
    assert first["documentNumber"].startswith("AS-") and first["reason"] == "Beschädigt"
    assert client.get(_url(g), headers=boss).json()["items"] == []
    db_session.expire_all()
    movement = db_session.get(PurchaseMovement, uuid.UUID(first["id"]))
    assert movement is not None and movement.actor_id is not None and movement.recorded_at is not None
    assert movement.document_number == first["documentNumber"]
    # The movement is never changed nor deleted, also not in the database.
    assert_update_refused(engine, "parts_purchase_movement", movement.id, "reason_label", "Gefunden")
    assert_delete_refused(engine, "parts_purchase_movement", movement.id)


def test_ruling_202_once_the_betrieb_keeps_write_off_reasons_one_is_chosen(client, db_session, g):
    _surplus(db_session, g)
    boss = _headers(client, db_session, g, manager=True)
    reasons = f"{p.base(g.dealership_id)}/reasons"
    listed = client.post(reasons, json={"kind": "write_off", "name": "Verloren"}, headers=boss).json()
    other_kind = client.post(reasons, json={"kind": "return", "name": "Falsch"}, headers=boss).json()
    body = client.get(_url(g), headers=boss).json()
    assert body["writeOffReasonsListed"] is True
    url = f"{_url(g)}/{body['items'][0]['id']}/write-off"

    typed = client.post(url, json={"quantity": "1", "reasonText": "Beschädigt"}, headers=boss)
    assert typed.status_code == 422 and a.reason(typed.json()) == "parts_write_off_reason_from_list"
    wrong = client.post(url, json={"quantity": "1", "reasonId": other_kind["id"]}, headers=boss)
    assert wrong.status_code == 422 and a.reason(wrong.json()) == "parts_write_off_reason_unknown"
    done = client.post(url, json={"quantity": "1", "reasonId": listed["id"]}, headers=boss)
    assert done.status_code == 201 and done.json()["reason"] == "Verloren"

    # A reason a write-off was given stays.
    kept = client.delete(f"{reasons}/{listed['id']}", headers={**boss, "If-Match": str(listed["version"])})
    assert kept.status_code == 409 and a.reason(kept.json()) == "parts_list_entry_in_use"


def test_a_write_off_takes_no_more_than_lies_there_and_whole_pieces_only(client, db_session, g):
    _surplus(db_session, g)
    boss = _headers(client, db_session, g, manager=True)
    [row] = client.get(_url(g), headers=boss).json()["items"]
    url = f"{_url(g)}/{row['id']}/write-off"

    too_many = client.post(url, json={"quantity": "3", "reasonText": "x"}, headers=boss)
    assert too_many.status_code == 409 and a.reason(too_many.json()) == "parts_without_order_quantity_above_list"
    a_fraction = client.post(url, json={"quantity": "0.5", "reasonText": "x"}, headers=boss)
    assert a_fraction.status_code == 422
    assert client.get(_url(g), headers=boss).json()["items"][0]["quantity"] == "2.000"


def test_check_223_a_write_off_states_a_fact_for_finance_with_its_number_and_value(client, db_session, g):
    _surplus(db_session, g)
    boss = _headers(client, db_session, g, manager=True)
    [row] = client.get(_url(g), headers=boss).json()["items"]
    done = client.post(f"{_url(g)}/{row['id']}/write-off", json={"quantity": "1", "reasonText": "Beschädigt"}, headers=boss).json()

    [fact] = _facts(db_session, "parts.goods.written_off")
    assert fact["documentNumber"] == done["documentNumber"]
    assert (fact["quantity"], fact["unitValue"], fact["value"]) == ("1.000", "12.5000", "12.5000000")
    assert fact["forOrder"] is False and fact["writeOffReason"] == "Beschädigt"
    # The pieces and their value lie written off now, never lost.
    places = _places(db_session, g)
    assert places["written_off"] == (Decimal(1), Decimal("12.5"), Decimal(0))
    assert places["without_order"] == (Decimal(1), Decimal("12.5"), Decimal(0))


def test_a_piece_that_came_without_a_price_is_written_off_as_cost_unknown_never_as_zero(client, db_session, g):
    _surplus(db_session, g, unit_price=None)
    boss = _headers(client, db_session, g, manager=True)
    [row] = client.get(_url(g), headers=boss).json()["items"]
    assert row["cost"] == {"unitValue": None, "value": None}

    client.post(f"{_url(g)}/{row['id']}/write-off", json={"quantity": "2", "reasonText": "x"}, headers=boss)

    assert _places(db_session, g)["written_off"] == (Decimal(2), Decimal(0), Decimal(2))
    [fact] = _facts(db_session, "parts.goods.written_off")
    assert fact["value"] is None


# --- «Für anderen Auftrag» (the order's call) -------------------------------------------------------


def _row_id(db_session, g: b.Garage) -> uuid.UUID:
    [view] = parts.parts_without_order(db_session, dealership_id=g.dealership_id)
    return view.part_without_order_id


def test_check_130_a_part_from_the_list_goes_to_a_line_of_another_order_fully_or_in_part(db_session, g):
    _surplus(db_session, g)
    row_id = _row_id(db_session, g)
    other = uuid.uuid4()

    taken = _assign(db_session, g, row_id, other, 1)

    assert isinstance(taken, parts.TakenFromList)
    assert (taken.share.purpose_reference, taken.share.order_number) == (other, "SA-2026-00077")
    assert (taken.share.quantity_ordered, taken.share.quantity_arrived) == (Decimal(1), Decimal(1))
    assert taken.share.value_arrived == Decimal("12.5")
    assert parts.shares_of(db_session, dealership_id=g.dealership_id, references=[other])[other][0].state is parts.ShareState.ARRIVED
    places = _places(db_session, g)
    assert places["without_order"][0] == Decimal(1) and places["order_shelf"][0] == Decimal(9)
    [share_fact] = _facts(db_session, "parts.purchase_share.taken_from_list")
    [goods_fact] = _facts(db_session, "parts.goods.assigned_to_order")
    assert share_fact["shareVersion"] == taken.share.version
    assert (goods_fact["orderNumber"], goods_fact["value"]) == ("SA-2026-00077", "12.5000000")

    # The rest, later, to the same line: one share, two pieces.
    again = _assign(db_session, g, row_id, other, 1)
    assert isinstance(again, parts.TakenFromList) and again.share.share_id == taken.share.share_id
    assert again.share.quantity_arrived == Decimal(2)
    assert parts.parts_without_order(db_session, dealership_id=g.dealership_id) == []


def test_the_call_is_the_orders_a_repeat_acts_once_and_a_late_one_does_nothing(db_session, g):
    """Check 220 for the new call."""

    _surplus(db_session, g)
    row_id = _row_id(db_session, g)
    other = uuid.uuid4()
    key = b.key("from_list")
    first = _assign(db_session, g, row_id, other, 1, key=key, sequence=5)
    repeat = _assign(db_session, g, row_id, other, 1, key=key, sequence=5)
    late = _assign(db_session, g, row_id, other, 1, sequence=4)

    assert isinstance(repeat, parts.TakenFromList) and repeat.movement_id == first.movement_id  # type: ignore[union-attr]
    assert isinstance(late, parts.Superseded)
    assert _places(db_session, g)["without_order"][0] == Decimal(1)


def test_another_article_or_another_location_is_refused_and_moves_nothing(client, db_session, g):
    _surplus(db_session, g)
    row_id = _row_id(db_session, g)
    elsewhere = uuid.UUID(a.location(db_session, g.shop, "Filiale Nord"))
    for article, location, reason in (
        (g.oil, g.location_id, "parts_without_order_other_article"),
        (g.pads, elsewhere, "parts_without_order_other_location"),
    ):
        with pytest.raises(ConflictError) as refused:
            _assign(db_session, g, row_id, uuid.uuid4(), 1, article=article, location=location)
        db_session.rollback()
        assert refused.value.details["reason"] == reason
    with pytest.raises(ConflictError):
        _assign(db_session, g, row_id, uuid.uuid4(), 3)
    db_session.rollback()
    assert _places(db_session, g)["without_order"][0] == Decimal(2)


def test_an_arrival_whose_surplus_was_used_or_written_off_cannot_be_taken_back_whole(client, db_session, g):
    reference, _line_id, _placed = _surplus(db_session, g)
    _assign(db_session, g, _row_id(db_session, g), uuid.uuid4(), 1)
    [arrival] = parts.shares_of(db_session, dealership_id=g.dealership_id, references=[reference])[reference][0].arrivals

    with pytest.raises(ConflictError) as refused:
        b.take_back(db_session, g, reference, arrival.arrival_id)
    db_session.rollback()
    assert refused.value.details["reason"] == "parts_purchase_arrival_moved_on"


def test_a_line_whose_surplus_went_to_another_order_still_owes_only_what_it_owes(db_session, g):
    """The line's open figure counts a share filled from the list as waiting for nothing."""

    reference = uuid.uuid4()
    placed = b.order(db_session, g, b.line(g.pads, "10", b.share(g.purpose(reference), "8")))
    line_id = placed.shares[0].purchase_order_line_id
    b.arrive(db_session, g, reference, line_id, "9")  # 8 to the line, 1 onto the list; 1 still owed
    _assign(db_session, g, _row_id(db_session, g), uuid.uuid4(), 1)

    with pytest.raises(ConflictError):
        b.arrive(db_session, g, reference, line_id, "2")
    db_session.rollback()
    last = b.arrive(db_session, g, reference, line_id, "1")
    assert isinstance(last, parts.Arrived) and last.quantity_surplus == Decimal(1)


def test_another_betriebs_row_is_not_found_for_a_write_off_or_a_take(client, db_session, g):
    """Rule 7: a row of another Betrieb is 404 — for the write-off route and for the order's call."""

    from app.core.errors import NotFoundError

    _surplus(db_session, g)
    row_id = _row_id(db_session, g)
    other = b.garage(client, db_session)
    boss = _headers(client, db_session, other, manager=True)
    refused = client.post(f"{_url(other)}/{row_id}/write-off", json={"quantity": "1", "reasonText": "x"}, headers=boss)
    assert refused.status_code == 404
    with pytest.raises(NotFoundError):
        parts.assign_to_purpose(
            db_session,
            dealership_id=other.dealership_id,
            actor_id=None,
            part_without_order_id=row_id,
            purpose=other.purpose(uuid.uuid4()),
            article_id=other.pads,
            location_id=other.location_id,
            quantity=Decimal(1),
            idempotency_key=b.key("from_list"),
        )
    db_session.rollback()
    assert _places(db_session, g)["without_order"][0] == Decimal(2)


def test_the_car_refusal_of_the_orders_call_rolls_back_itself(db_session, g):
    """As «Bestellt» does (parts-purchase.md): refused before anything is written, the purpose's
    lock given back — the session holds no transaction after the 409."""

    reference = uuid.uuid4()
    car, other_car = uuid.uuid4(), uuid.uuid4()
    placed = b.order(db_session, g, b.line(g.pads, "10", b.share(g.purpose(reference, vehicle_id=car), "8")))
    b.arrive(db_session, g, reference, placed.shares[0].purchase_order_line_id, "10")
    row_id = _row_id(db_session, g)
    with pytest.raises(ConflictError) as refused:
        parts.assign_to_purpose(
            db_session,
            dealership_id=g.dealership_id,
            actor_id=None,
            part_without_order_id=row_id,
            purpose=g.purpose(reference, vehicle_id=other_car),
            article_id=g.pads,
            location_id=g.location_id,
            quantity=Decimal(1),
            idempotency_key=b.key("from_list"),
        )
    assert refused.value.details["reason"] == "parts_purchase_purpose_car_changed"
    assert not db_session.in_transaction()
