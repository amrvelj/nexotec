"""KAN-1006 PR-1: a part bought for an order — the calls of the order into Parts (Aftersales build
slice 2, sections 3.5, 3.11 and 6; decisions 101, 102, 173; rulings 29, 93, 192, 226; ADR-259,
ADR-273, ADR-275, ADR-276, ADR-277, ADR-356).

Checks proved here, as far as Parts' side of them goes: 110 (an optional supplier's order number,
a past date refused), 111 (10 ordered for a line of 8), 112 («4 of 10 arrived»), 115 (two lines at
one supplier are one purchase order with the order number and no customer — the plate follows
with plan step 8), 220 (a repeated call acts once, a lower sequence does nothing) and 223 (every
movement of goods states a fact for Finance in its own step). The screens, the advisor's notice
and the order's own projection come with PR-3 (the bridge).
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.outbox_model import OutboxMessage
from app.parts import public as parts
from app.parts.models.purchase import PartsPurpose, PurchaseMovement, PurchaseOrder, PurchaseOrderLine
from tests import setup_checklist_support as checklist
from tests.append_only_support import assert_delete_refused, assert_update_refused
from tests.parts import article_support as a
from tests.parts import purchase_support as b


@pytest.fixture()
def g(client, db_session) -> b.Garage:
    return b.garage(client, db_session)


def _facts(db_session, event_type: str) -> list[dict]:
    db_session.expire_all()
    return [
        message.payload
        for message in db_session.scalars(
            select(OutboxMessage).where(OutboxMessage.event_type == event_type).order_by(OutboxMessage.created_at)
        )
    ]


def _places(db_session, g: b.Garage) -> dict[tuple[str, uuid.UUID], tuple[Decimal, Decimal, Decimal]]:
    db_session.expire_all()
    return {
        (placed.place, placed.reference): (placed.quantity, placed.value, placed.quantity_cost_unknown)
        for placed in parts.purchase_places(db_session, dealership_id=g.dealership_id)
    }


# --- «Bestellt» -------------------------------------------------------------------------------


def test_check_115_two_lines_ordered_together_at_one_supplier_are_one_purchase_order_with_the_order_number(
    db_session, g
):
    brakes, oil = uuid.uuid4(), uuid.uuid4()
    ordered = b.order(
        db_session,
        g,
        b.line(g.pads, 2, b.share(g.purpose(brakes), 2)),
        b.line(g.oil, "4.5", b.share(g.purpose(oil), "4.5"), unit_price="9.8000"),
    )

    assert isinstance(ordered, parts.Ordered)
    db_session.expire_all()
    (purchase_order,) = db_session.scalars(select(PurchaseOrder)).all()
    assert purchase_order.number == ordered.purchase_order_number
    assert purchase_order.number.startswith("TB-")  # Platform's range «Teilebestellung» (ADR-109)
    assert {share.purchase_order_id for share in ordered.shares} == {purchase_order.id}
    assert db_session.scalar(select(func.count()).select_from(PurchaseOrderLine)) == 2
    assert [(s.order_number, s.state, s.quantity_ordered) for s in ordered.shares] == [
        ("SA-2026-00042", parts.ShareState.ORDERED, Decimal(2)),
        ("SA-2026-00042", parts.ShareState.ORDERED, Decimal("4.5")),
    ]
    # Ruling 29: what a purchase is for is the order's number and the car — no column of Parts'
    # purchase can hold a customer (the purpose keeps the line reference, the number and the car).
    columns = {column.name for column in PartsPurpose.__table__.columns}
    assert not {name for name in columns if "contact" in name or "customer" in name}
    assert {share.supplier_label for share in ordered.shares} == {"Teile Muster AG"}


def test_check_110_the_suppliers_order_number_is_optional_and_a_past_date_is_refused(db_session, g):
    without = b.order(db_session, g, b.line(g.pads, 1, b.share(g.purpose(uuid.uuid4()), 1)))
    assert isinstance(without, parts.Ordered)
    db_session.expire_all()
    assert db_session.get(PurchaseOrder, without.purchase_order_id).supplier_order_number is None

    blank = b.order(db_session, g, b.line(g.pads, 1, b.share(g.purpose(uuid.uuid4()), 1)), supplier_order_number="   ")
    db_session.expire_all()
    assert db_session.get(PurchaseOrder, blank.purchase_order_id).supplier_order_number is None

    with pytest.raises(UnprocessableEntityError) as refused:
        b.order(
            db_session,
            g,
            b.line(g.pads, 1, b.share(g.purpose(uuid.uuid4()), 1), expected_date=b.today() - dt.timedelta(days=1)),
        )
    assert refused.value.details["reason"] == "parts_date_in_the_past"
    db_session.rollback()


def test_a_quantity_below_what_its_lines_need_and_a_fraction_of_a_piece_are_refused(db_session, g):
    with pytest.raises(UnprocessableEntityError) as below:
        b.order(db_session, g, b.line(g.pads, 2, b.share(g.purpose(uuid.uuid4()), 3)))
    assert below.value.details["reason"] == "parts_purchase_quantity_below_shares"
    db_session.rollback()
    with pytest.raises(UnprocessableEntityError) as fraction:
        b.order(db_session, g, b.line(g.pads, "1.5", b.share(g.purpose(uuid.uuid4()), "1.5")))
    assert fraction.value.details["reason"] == "parts_quantity_not_whole"
    db_session.rollback()
    assert db_session.scalar(select(func.count()).select_from(PurchaseOrder)) == 0


def test_an_article_in_the_house_is_never_ordered(client, db_session, g):
    in_house = a.create(client, g.shop, "SCHR-M8", "Schrauben M8", inHouse=True)
    with pytest.raises(ConflictError) as refused:
        b.order(db_session, g, b.line(uuid.UUID(in_house["id"]), 10, b.share(g.purpose(uuid.uuid4()), 10)))
    assert refused.value.details["reason"] == "parts_purchase_article_in_house"
    db_session.rollback()


def test_another_betriebs_article_is_refused_without_saying_it_exists(client, db_session, g):
    other = b.garage(client, db_session)
    with pytest.raises(UnprocessableEntityError) as refused:
        b.order(db_session, g, b.line(other.pads, 1, b.share(g.purpose(uuid.uuid4()), 1)))
    assert refused.value.details["reason"] == "parts_purchase_article_unknown"
    db_session.rollback()


def test_one_line_of_an_order_is_named_once_in_a_purchase_order(db_session, g):
    brakes = uuid.uuid4()
    first = g.purpose(brakes)
    with pytest.raises(UnprocessableEntityError) as refused:
        b.order(db_session, g, b.line(g.pads, 1, b.share(first, 1)), b.line(g.oil, 1, b.share(first, 1)))
    assert refused.value.details["reason"] == "parts_purchase_purpose_named_twice"
    db_session.rollback()


# --- «arrived» --------------------------------------------------------------------------------


def test_check_111_ten_ordered_for_a_line_of_eight_eight_on_the_order_two_on_the_list(db_session, g):
    brakes = uuid.uuid4()
    ordered = b.order(db_session, g, b.line(g.pads, 10, b.share(g.purpose(brakes), 8), unit_price="12.5000"))
    (share,) = ordered.shares

    arrived = b.arrive(db_session, g, brakes, share.purchase_order_line_id, 10)

    assert arrived.share.quantity_arrived == Decimal(8)
    assert arrived.share.state is parts.ShareState.ARRIVED
    assert arrived.quantity_surplus == Decimal(2)
    assert _places(db_session, g) == {
        ("order_shelf", brakes): (Decimal(8), Decimal("100.0000000"), Decimal(0)),
        ("without_order", ordered.purchase_order_id): (Decimal(2), Decimal("25.0000000"), Decimal(0)),
    }


def test_check_112_four_of_ten_arrived_six_still_on_their_way_and_arrived_when_all_are_here(db_session, g):
    brakes = uuid.uuid4()
    ordered = b.order(db_session, g, b.line(g.pads, 10, b.share(g.purpose(brakes), 10)))
    line_id = ordered.shares[0].purchase_order_line_id

    first = b.arrive(db_session, g, brakes, line_id, 4)
    assert (first.share.quantity_arrived, first.share.quantity_on_the_way) == (Decimal(4), Decimal(6))
    assert first.share.state is parts.ShareState.PARTLY_ARRIVED
    assert _places(db_session, g)[("owed_by_supplier", ordered.purchase_order_id)][0] == Decimal(6)

    rest = b.arrive(db_session, g, brakes, line_id, 6)
    assert rest.share.state is parts.ShareState.ARRIVED
    assert ("owed_by_supplier", ordered.purchase_order_id) not in _places(db_session, g)


def test_more_than_is_on_its_way_is_refused(db_session, g):
    brakes = uuid.uuid4()
    ordered = b.order(db_session, g, b.line(g.pads, 8, b.share(g.purpose(brakes), 8)))
    with pytest.raises(ConflictError) as refused:
        b.arrive(db_session, g, brakes, ordered.shares[0].purchase_order_line_id, 9)
    assert refused.value.details["reason"] == "parts_purchase_more_than_ordered"
    db_session.rollback()


def test_the_purchase_price_corrected_on_arrival_is_the_value_and_one_without_a_price_counts_as_unknown(db_session, g):
    brakes, oil = uuid.uuid4(), uuid.uuid4()
    ordered = b.order(
        db_session,
        g,
        b.line(g.pads, 4, b.share(g.purpose(brakes), 4), unit_price="12.5000"),
        b.line(g.oil, 5, b.share(g.purpose(oil), 5), unit_price=None),
    )
    pads_line, oil_line = (share.purchase_order_line_id for share in ordered.shares)

    b.arrive(db_session, g, brakes, pads_line, 2)
    corrected = b.arrive(db_session, g, brakes, pads_line, 2, unit_price="13.2500")
    unknown = b.arrive(db_session, g, oil, oil_line, "2.5")

    assert corrected.share.value_arrived == Decimal("51.5000000")  # 2 × 12.50 + 2 × 13.25
    assert [arrival.unit_value for arrival in corrected.share.arrivals] == [Decimal("12.5000"), Decimal("13.2500")]
    assert (unknown.share.value_arrived, unknown.share.quantity_cost_unknown) == (Decimal(0), Decimal("2.5"))


# --- «not here after all» ---------------------------------------------------------------------


def test_not_here_after_all_takes_the_whole_arrival_back_surplus_included_once(db_session, g):
    brakes = uuid.uuid4()
    ordered = b.order(db_session, g, b.line(g.pads, 10, b.share(g.purpose(brakes), 8)))
    arrived = b.arrive(db_session, g, brakes, ordered.shares[0].purchase_order_line_id, 10)

    back = b.take_back(db_session, g, brakes, arrived.arrival_id)

    assert back.share.quantity_arrived == Decimal(0)
    assert back.share.state is parts.ShareState.ORDERED
    assert [arrival.taken_back for arrival in back.share.arrivals] == [True]
    assert _places(db_session, g) == {
        ("owed_by_supplier", ordered.purchase_order_id): (Decimal(10), Decimal(0), Decimal(0))
    }
    with pytest.raises(ConflictError) as twice:
        b.take_back(db_session, g, brakes, arrived.arrival_id)
    assert twice.value.details["reason"] == "parts_purchase_arrival_already_taken_back"
    db_session.rollback()


def test_an_arrival_is_taken_back_only_by_the_line_it_arrived_for(db_session, g):
    brakes, other = uuid.uuid4(), uuid.uuid4()
    ordered = b.order(db_session, g, b.line(g.pads, 4, b.share(g.purpose(brakes), 2), b.share(g.purpose(other), 2)))
    arrived = b.arrive(db_session, g, brakes, ordered.shares[0].purchase_order_line_id, 2)
    with pytest.raises(NotFoundError):
        b.take_back(db_session, g, other, arrived.arrival_id)
    db_session.rollback()


# --- a new expected date ----------------------------------------------------------------------


def test_a_new_expected_date_is_kept_with_name_and_time_and_every_order_on_the_line_is_told(db_session, g):
    brakes, other = uuid.uuid4(), uuid.uuid4()
    ordered = b.order(
        db_session,
        g,
        b.line(g.pads, 4, b.share(g.purpose(brakes), 2), b.share(g.purpose(other, order_number="SA-2026-00043"), 2)),
    )
    line_id = ordered.shares[0].purchase_order_line_id
    later = b.today() + dt.timedelta(days=9)

    moved = b.new_date(db_session, g, brakes, line_id, later)

    assert moved.expected_date == later
    told = _facts(db_session, "parts.purchase_share.expected_date_changed")
    assert sorted(fact["orderNumber"] for fact in told) == ["SA-2026-00042", "SA-2026-00043"]
    # Every share of the line changed: each one's version rose, not only the asking line's.
    assert sorted(fact["shareVersion"] for fact in told) == [2, 2]
    assert {fact["expectedDate"] for fact in told} == {later.isoformat()}
    (movement,) = db_session.scalars(
        select(PurchaseMovement).where(PurchaseMovement.kind == "expected_date_changed")
    ).all()
    assert movement.expected_date == later and movement.recorded_at is not None
    with pytest.raises(UnprocessableEntityError) as past:
        b.new_date(db_session, g, brakes, line_id, b.today() - dt.timedelta(days=1))
    assert past.value.details["reason"] == "parts_date_in_the_past"
    db_session.rollback()


# --- check 220: once, and in order -------------------------------------------------------------


def test_check_220_a_repeated_call_acts_once(db_session, g):
    brakes = uuid.uuid4()
    purpose = g.purpose(brakes)
    order_key = b.key("order")
    first = b.order(db_session, g, b.line(g.pads, 2, b.share(purpose, 2)), idempotency_key=order_key)
    again = b.order(db_session, g, b.line(g.pads, 2, b.share(purpose, 2)), idempotency_key=order_key)
    assert again == first
    assert db_session.scalar(select(func.count()).select_from(PurchaseOrder)) == 1

    line_id = first.shares[0].purchase_order_line_id
    sequence = g.next_sequence(brakes)
    arrival_key = b.key("arrived")
    once = b.arrive(db_session, g, brakes, line_id, 1, sequence=sequence, idempotency_key=arrival_key)
    twice = b.arrive(db_session, g, brakes, line_id, 1, sequence=sequence, idempotency_key=arrival_key)
    assert twice.arrival_id == once.arrival_id
    assert twice.share.quantity_arrived == Decimal(1)
    assert len(_facts(db_session, "parts.goods.received")) == 1


def test_check_220_a_late_call_with_a_lower_sequence_does_nothing(db_session, g):
    brakes = uuid.uuid4()
    ordered = b.order(db_session, g, b.line(g.pads, 4, b.share(g.purpose(brakes), 4)))
    line_id = ordered.shares[0].purchase_order_line_id
    late = g.next_sequence(brakes)
    newer = g.next_sequence(brakes)
    arrived = b.arrive(db_session, g, brakes, line_id, 2, sequence=newer)

    superseded = b.arrive(db_session, g, brakes, line_id, 2, sequence=late)
    assert superseded == parts.Superseded(purpose_reference=brakes, last_sequence=newer)
    again = b.take_back(db_session, g, brakes, arrived.arrival_id, sequence=newer)
    assert isinstance(again, parts.Superseded)
    (share,) = parts.shares_of(db_session, dealership_id=g.dealership_id, references=[brakes])[brakes]
    assert share.quantity_arrived == Decimal(2)

    # An order call naming a superseded line does nothing for any line it names.
    fresh = uuid.uuid4()
    whole = b.order(
        db_session,
        g,
        b.line(g.pads, 1, b.share(g.purpose(fresh), 1)),
        b.line(g.oil, 1, b.share(parts.Purpose(reference=brakes, sequence=late, order_number="SA-2026-00042"), 1)),
    )
    assert isinstance(whole, parts.Superseded)
    assert parts.shares_of(db_session, dealership_id=g.dealership_id, references=[fresh]) == {}


def test_a_key_used_again_for_another_call_is_refused(db_session, g):
    brakes = uuid.uuid4()
    used = b.key("order")
    b.order(db_session, g, b.line(g.pads, 2, b.share(g.purpose(brakes), 2)), idempotency_key=used)
    with pytest.raises(ConflictError):
        b.order(db_session, g, b.line(g.pads, 3, b.share(g.purpose(uuid.uuid4()), 3)), idempotency_key=used)
    db_session.rollback()


# --- check 223: a fact for Finance with every movement of goods ------------------------------


def test_check_223_every_goods_movement_states_a_fact_for_finance_in_the_same_step_as_the_movement(db_session, g):
    brakes = uuid.uuid4()
    ordered = b.order(db_session, g, b.line(g.pads, 10, b.share(g.purpose(brakes), 8), unit_price="12.5000"))
    assert _facts(db_session, "parts.goods.received") == []  # ordering moves no goods

    arrived = b.arrive(db_session, g, brakes, ordered.shares[0].purchase_order_line_id, 10)
    received = _facts(db_session, "parts.goods.received")
    assert [(f["forOrder"], f["orderNumber"], f["quantity"], f["value"]) for f in received] == [
        (True, "SA-2026-00042", "8.000", "100.0000000"),
        (False, None, "2.000", "25.0000000"),
    ]
    first = received[0]
    assert first["documentNumber"] == ordered.purchase_order_number
    assert first["articleId"] == str(g.pads)
    assert first["locationId"] == str(g.location_id)
    assert first["unitValue"] == "12.5000"
    assert first["articleGroupId"] and first["supplierContactId"] == str(ordered.shares[0].supplier_contact_id)

    b.take_back(db_session, g, brakes, arrived.arrival_id)
    reversed_ = _facts(db_session, "parts.goods.receipt_taken_back")
    assert [(f["orderNumber"], f["quantity"], f["value"]) for f in reversed_] == [
        ("SA-2026-00042", "8.000", "100.0000000"),
        (None, "2.000", "25.0000000"),
    ]
    told = _facts(db_session, "parts.purchase_share.arrival_taken_back")
    assert [(f["purposeReference"], f["state"]) for f in told] == [(str(brakes), "ordered")]


def test_aftersales_is_told_of_an_arrival_with_the_share_as_it_stands(db_session, g):
    brakes = uuid.uuid4()
    ordered = b.order(db_session, g, b.line(g.pads, 10, b.share(g.purpose(brakes), 10)))
    b.arrive(db_session, g, brakes, ordered.shares[0].purchase_order_line_id, 4)
    (fact,) = _facts(db_session, "parts.purchase_share.arrived")
    assert (fact["purposeReference"], fact["quantityArrived"], fact["quantityOrdered"], fact["state"]) == (
        str(brakes),
        "4.000",
        "10.000",
        "partly_arrived",
    )
    assert fact["change"]["quantity"] == "4.000"
    assert (fact["shareVersion"], fact["valueArrived"], fact["quantityCostUnknown"]) == (2, "50.0000000", "0.000")


def test_every_fact_of_a_share_carries_a_version_that_rises_so_an_unordered_consumer_keeps_the_newest(db_session, g):
    brakes = uuid.uuid4()
    ordered = b.order(db_session, g, b.line(g.pads, 10, b.share(g.purpose(brakes), 10)))
    line_id = ordered.shares[0].purchase_order_line_id
    first = b.arrive(db_session, g, brakes, line_id, 4)
    b.arrive(db_session, g, brakes, line_id, 6)
    b.take_back(db_session, g, brakes, first.arrival_id)
    b.new_date(db_session, g, brakes, line_id, b.today() + dt.timedelta(days=7))
    b.new_date(db_session, g, brakes, line_id, b.today() + dt.timedelta(days=8))
    versions = [
        fact["shareVersion"]
        for kind in ("arrived", "arrival_taken_back", "expected_date_changed")
        for fact in _facts(db_session, f"parts.purchase_share.{kind}")
    ]
    assert sorted(versions) == [2, 3, 4, 5, 6]


def test_a_quantity_with_more_decimals_than_kept_is_not_a_spelling_of_the_rounded_one(db_session, g):
    brakes = uuid.uuid4()
    ordered = b.order(db_session, g, b.line(g.oil, 10, b.share(g.purpose(brakes), 10)))
    line_id = ordered.shares[0].purchase_order_line_id
    sequence, key = g.next_sequence(brakes), b.key("arrived")
    b.arrive(db_session, g, brakes, line_id, "4", sequence=sequence, idempotency_key=key)
    with pytest.raises(ConflictError):
        b.arrive(db_session, g, brakes, line_id, "4.0004", sequence=sequence, idempotency_key=key)
    db_session.rollback()


def test_a_quantity_is_one_quantity_however_it_is_written(db_session, g):
    """«4» and «4.000» are one call: the retry with the other spelling replays, it is not refused."""

    brakes = uuid.uuid4()
    ordered = b.order(db_session, g, b.line(g.pads, 10, b.share(g.purpose(brakes), 10)))
    line_id = ordered.shares[0].purchase_order_line_id
    sequence, key = g.next_sequence(brakes), b.key("arrived")
    once = b.arrive(db_session, g, brakes, line_id, "4", sequence=sequence, idempotency_key=key)
    again = b.arrive(db_session, g, brakes, line_id, "4.000", sequence=sequence, idempotency_key=key)
    assert again.arrival_id == once.arrival_id
    (fact,) = _facts(db_session, "parts.goods.received")
    assert fact["quantity"] == "4.000"


def test_the_name_and_time_of_the_one_who_ordered_and_moved_the_date_are_kept(client, db_session, g):
    user = checklist.manager(client, db_session, g.dealership_id, firstName="Petra", lastName="Lager")
    actor = uuid.UUID(user["id"])
    brakes = uuid.uuid4()
    ordered = b.order(db_session, g, b.line(g.pads, 2, b.share(g.purpose(brakes), 2)), actor_id=actor)
    line_id = ordered.shares[0].purchase_order_line_id
    parts.change_expected_date(
        db_session,
        dealership_id=g.dealership_id,
        actor_id=actor,
        purpose_reference=brakes,
        sequence=g.next_sequence(brakes),
        purchase_order_line_id=line_id,
        expected_date=b.today() + dt.timedelta(days=5),
        idempotency_key=b.key("date"),
    )
    db_session.expire_all()
    order = db_session.get(PurchaseOrder, ordered.purchase_order_id)
    assert "Petra" in (order.placed_by_label or "") and "Lager" in order.placed_by_label
    moved = db_session.scalars(select(PurchaseMovement).where(PurchaseMovement.kind == "expected_date_changed")).one()
    assert (moved.actor_id, moved.actor_label) == (actor, order.placed_by_label)
    assert moved.recorded_at is not None


def test_a_line_bought_for_one_car_is_not_bought_again_for_another(db_session, g):
    brakes, car, other_car = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    b.order(db_session, g, b.line(g.pads, 1, b.share(g.purpose(brakes, vehicle_id=car), 1)))
    db_session.expire_all()
    purpose = db_session.scalars(select(PartsPurpose)).one()
    # Nothing is stamped before a plate is read (plan step 8, check 222).
    assert (purpose.vehicle_id, purpose.plate_label, purpose.plate_label_refreshed_at) == (car, None, None)
    with pytest.raises(ConflictError) as refused:
        b.order(db_session, g, b.line(g.pads, 1, b.share(g.purpose(brakes, vehicle_id=other_car), 1)))
    assert refused.value.details["reason"] == "parts_purchase_purpose_car_changed"
    # Refused before anything was written or a number taken: the session holds no second purchase
    # order waiting to be committed (asked before any rollback of the test's own).
    assert db_session.scalar(select(func.count()).select_from(PurchaseOrder)) == 1
    db_session.commit()
    assert db_session.scalar(select(func.count()).select_from(PurchaseOrder)) == 1


# --- the journal is never changed (ADR-276) ---------------------------------------------------


def test_the_journal_refuses_update_and_delete(db_session, engine, g):
    ordered = b.order(db_session, g, b.line(g.pads, 1, b.share(g.purpose(uuid.uuid4()), 1)))
    (movement_id,) = db_session.scalars(select(PurchaseMovement.id)).all()
    assert ordered
    assert_update_refused(engine, "parts_purchase_movement", movement_id, "quantity_to_share", 5)
    assert_delete_refused(engine, "parts_purchase_movement", movement_id)


def test_no_call_leaves_a_transaction_open_on_the_session_it_was_handed(db_session, g):
    """Each call commits or rolls back what it did, replays included, and reads nothing after."""

    brakes = uuid.uuid4()
    purpose = g.purpose(brakes)
    order_key = b.key("order")
    calls = []
    first = b.order(db_session, g, b.line(g.pads, 4, b.share(purpose, 4)), idempotency_key=order_key)
    calls.append(("order", db_session.in_transaction()))
    b.order(db_session, g, b.line(g.pads, 4, b.share(purpose, 4)), idempotency_key=order_key)
    calls.append(("order replayed", db_session.in_transaction()))
    line_id = first.shares[0].purchase_order_line_id
    sequence, key = g.next_sequence(brakes), b.key("arrived")
    arrived = b.arrive(db_session, g, brakes, line_id, 2, sequence=sequence, idempotency_key=key)
    calls.append(("arrived", db_session.in_transaction()))
    b.arrive(db_session, g, brakes, line_id, 2, sequence=sequence, idempotency_key=key)
    calls.append(("arrived replayed", db_session.in_transaction()))
    sequence, key = g.next_sequence(brakes), b.key("date")
    later = b.today() + dt.timedelta(days=4)
    b.new_date(db_session, g, brakes, line_id, later, sequence=sequence, idempotency_key=key)
    calls.append(("new date", db_session.in_transaction()))
    b.new_date(db_session, g, brakes, line_id, later, sequence=sequence, idempotency_key=key)
    calls.append(("new date replayed", db_session.in_transaction()))
    sequence, key = g.next_sequence(brakes), b.key("take_back")
    b.take_back(db_session, g, brakes, arrived.arrival_id, sequence=sequence, idempotency_key=key)
    calls.append(("taken back", db_session.in_transaction()))
    b.take_back(db_session, g, brakes, arrived.arrival_id, sequence=sequence, idempotency_key=key)
    calls.append(("taken back replayed", db_session.in_transaction()))
    b.arrive(db_session, g, brakes, line_id, 1, sequence=1)
    calls.append(("superseded", db_session.in_transaction()))
    assert [name for name, open_ in calls if open_] == []
