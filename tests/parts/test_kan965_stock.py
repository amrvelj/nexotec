"""KAN-965 PR-1 (Aftersales build slice 2, section 3.4; checks 203 and 206; decisions 103, 221;
ruling 66; ADR-260 (6), ADR-274 (1)–(3), ADR-276, ADR-363): the stock row and its journal.

The shelf is driven through its one writer, `app.parts.services.stock`; the dialogs that call it
(goods receipt, booking out) come with the later pull requests of KAN-965."""

import uuid
from decimal import Context, Decimal, localcontext

import pytest
from sqlalchemy import select, text

from app.core.append_only import REFUSING_TABLES
from app.core.reconciliation import ReconciliationAlarm
from app.parts import reconciliation
from app.parts.models.article_location import PartsLocation
from app.parts.models.stock import Stock, StockMovement, StockMovementKind, ValueDifferenceReason
from app.parts.services import stock as shelf
from tests.append_only_support import assert_delete_refused, assert_update_refused, has_refusal_trigger
from tests.parts import article_support as a
from tests.parts import stock_support as k
from tests.postgres_only import POSTGRES_SQL


@pytest.fixture()
def s(client, db_session) -> k.Shelf:
    return k.make_shelf(client, db_session)


def _journal(db_session) -> list[StockMovement]:
    db_session.expire_all()
    return list(db_session.scalars(select(StockMovement).order_by(StockMovement.sequence)))


def _d(value: str) -> Decimal:
    return Decimal(value)


# --- the row and the average ------------------------------------------------------------------


def test_the_first_receipt_makes_the_stock_row_and_its_price_is_the_average(db_session, s):
    posted = k.receive(db_session, s, 10, "6.00")

    stock = k.row(db_session, s)
    assert (stock.on_hand, stock.average, stock.value, stock.last_sequence) == (
        _d("10"),
        _d("6"),
        _d("60"),
        1,
    )
    (movement,) = _journal(db_session)
    assert movement.id == posted.movement.id and posted.difference is None
    assert (movement.kind, movement.quantity, movement.unit_value, movement.value) == (
        StockMovementKind.RECEIVED,
        _d("10"),
        _d("6"),
        _d("60"),
    )
    assert (movement.on_hand_after, movement.average_after, movement.value_after, movement.sequence) == (
        _d("10"),
        _d("6"),
        _d("60"),
        1,
    )
    assert movement.purchase_order_line_id is not None


def test_a_receipt_on_a_level_above_zero_blends_the_average(db_session, s):
    k.receive(db_session, s, 10, "6.00")
    k.receive(db_session, s, 5, "9.00")

    stock = k.row(db_session, s)
    assert (stock.on_hand, stock.average, stock.value) == (_d("15"), _d("7"), _d("105"))


def test_a_booking_leaves_at_the_average_and_may_take_the_level_below_zero_ruling_66(db_session, s):
    k.receive(db_session, s, 2, "5.00")
    posted = k.book_out(db_session, s, 3)

    stock = k.row(db_session, s)
    assert (stock.on_hand, stock.average, stock.value) == (_d("-1"), _d("5"), _d("-5"))
    assert (posted.movement.kind, posted.movement.quantity, posted.movement.unit_value, posted.movement.value) == (
        StockMovementKind.BOOKED_OUT,
        _d("-3"),
        _d("5"),
        _d("-15"),
    )
    assert posted.movement.purpose_reference is not None and posted.movement.order_number == "SA-2026-00042"


def test_check_203_a_receipt_on_a_level_below_zero_writes_the_value_difference(db_session, s):
    """Level −1 at CHF 5.00, a receipt of 10 at CHF 6.00: 9 pieces at CHF 6.00 on the shelf, the
    piece booked out before keeps its cost of CHF 5.00, and CHF 1.00 is a movement «value
    difference» with its reason (ADR-274 (3))."""

    k.receive(db_session, s, 1, "5.00")
    booking = k.book_out(db_session, s, 2).movement
    assert k.row(db_session, s).on_hand == _d("-1")

    posted = k.receive(db_session, s, 10, "6.00")

    stock = k.row(db_session, s)
    assert (stock.on_hand, stock.average, stock.value) == (_d("9"), _d("6"), _d("54"))
    difference = posted.difference
    assert difference is not None
    assert (difference.kind, difference.quantity, difference.unit_value, difference.value) == (
        StockMovementKind.VALUE_DIFFERENCE,
        _d("0"),
        None,
        _d("-1"),
    )
    assert difference.difference_reason is ValueDifferenceReason.INFLOW_BELOW_ZERO
    assert difference.caused_by_id == posted.movement.id
    assert (difference.on_hand_after, difference.average_after, difference.value_after) == (_d("9"), _d("6"), _d("54"))
    # The receipt itself is the purchase, whole: CHF 60.00, and its own figures after it.
    assert (posted.movement.value, posted.movement.value_after) == (_d("60"), _d("55"))
    # The booking keeps the cost it left with.
    db_session.expire_all()
    assert db_session.get(StockMovement, booking.id).unit_value == _d("5")
    assert [m.kind for m in _journal(db_session)] == [
        StockMovementKind.RECEIVED,
        StockMovementKind.BOOKED_OUT,
        StockMovementKind.RECEIVED,
        StockMovementKind.VALUE_DIFFERENCE,
    ]


def test_a_receipt_that_leaves_the_level_below_zero_still_counts_every_uncovered_piece(db_session, s):
    k.receive(db_session, s, 1, "5.00")
    k.book_out(db_session, s, 6)  # level −5 at 5.00
    first = k.receive(db_session, s, 2, "6.00")  # level −3 at 6.00
    second = k.receive(db_session, s, 3, "7.00")  # level 0 at 7.00

    assert first.difference.value == _d("-5")  # the five uncovered pieces, now at 6.00
    assert second.difference.value == _d("-3")  # the three still uncovered, now at 7.00
    stock = k.row(db_session, s)
    assert (stock.on_hand, stock.average, stock.value) == (_d("0"), _d("7"), _d("0"))


def test_a_receipt_on_a_level_of_zero_sets_the_average_and_writes_no_difference(db_session, s):
    k.receive(db_session, s, 2, "5.00")
    k.book_out(db_session, s, 2)
    posted = k.receive(db_session, s, 4, "8.00")

    assert posted.difference is None
    stock = k.row(db_session, s)
    assert (stock.on_hand, stock.average, stock.value) == (_d("4"), _d("8"), _d("32"))


def test_the_average_is_rounded_half_up_at_ten_decimals_and_the_value_stays_exact(db_session, s):
    """ADR-260 (6), ADR-363 (2): 1 at 1.00 and 2 at 2.00 — the average is 1.6666666667; the value
    stays 5 exactly. Booking out the three leaves a residue far below a Rappen in the value; it is
    kept, never booked as a difference, and a receipt on the empty shelf writes none."""

    k.receive(db_session, s, 1, "1.00")
    k.receive(db_session, s, 2, "2.00")
    stock = k.row(db_session, s)
    assert (stock.average, stock.value) == (_d("1.6666666667"), _d("5"))

    k.book_out(db_session, s, 3)
    stock = k.row(db_session, s)
    assert (stock.on_hand, stock.value) == (_d("0"), _d("-0.0000000001"))

    posted = k.receive(db_session, s, 1, "3.00")
    assert posted.difference is None
    stock = k.row(db_session, s)
    assert (stock.average, stock.value) == (_d("3"), _d("2.9999999999"))


def test_a_value_beyond_twenty_eight_digits_is_not_rounded_on_the_way(db_session, s):
    """A large level at a long average: the product has more digits than Python's default decimal
    context keeps (28); the value must still be exact (ADR-363 (1))."""

    big, price = Decimal("999999998.999"), Decimal("12345678.1234")
    k.receive(db_session, s, big, price)
    k.receive(db_session, s, 1, "0.0001")
    average = k.row(db_session, s).average
    k.book_out(db_session, s, big)

    with localcontext(Context(prec=80)):
        exact = big * price + Decimal("0.0001") - big * average
        assert len((big * average).as_tuple().digits) > 28
    stock = k.row(db_session, s)
    assert (stock.on_hand, stock.value) == (Decimal(1), exact)


# --- a booking taken back -----------------------------------------------------------------------


def test_a_booking_taken_back_returns_at_the_value_it_left_with_decision_221(db_session, s):
    k.receive(db_session, s, 4, "5.00")
    booking = k.book_out(db_session, s, 3).movement
    k.receive(db_session, s, 1, "9.00")  # level 2 at (1×5 + 1×9)/2 = 7

    posted = k.take_back(db_session, s, booking.id, 2)

    assert (posted.movement.kind, posted.movement.unit_value, posted.movement.value) == (
        StockMovementKind.BOOKING_TAKEN_BACK,
        _d("5"),
        _d("10"),
    )
    assert posted.movement.reverses_id == booking.id
    assert posted.movement.purpose_reference == booking.purpose_reference
    stock = k.row(db_session, s)
    assert (stock.on_hand, stock.average, stock.value) == (_d("4"), _d("6"), _d("24"))


def test_a_booking_is_taken_back_at_most_to_what_it_still_has_out(db_session, s):
    k.receive(db_session, s, 4, "5.00")
    booking = k.book_out(db_session, s, 3).movement
    k.take_back(db_session, s, booking.id, 2)

    with pytest.raises(shelf.MoreThanBooked):
        k.take_back(db_session, s, booking.id, 2)
    db_session.rollback()
    k.take_back(db_session, s, booking.id, 1)
    assert k.row(db_session, s).on_hand == _d("4")


def test_a_take_back_on_a_level_below_zero_writes_its_value_difference(db_session, s):
    k.receive(db_session, s, 1, "4.00")
    early = k.book_out(db_session, s, 1).movement  # left at 4.00
    k.receive(db_session, s, 1, "6.00")  # level 1 at 6.00
    k.book_out(db_session, s, 2)  # level −1 at 6.00

    posted = k.take_back(db_session, s, early.id, 1)  # back at 4.00 onto −1

    assert posted.difference is not None and posted.difference.value == _d("2")
    stock = k.row(db_session, s)
    assert (stock.on_hand, stock.average, stock.value) == (_d("0"), _d("4"), _d("0"))


# --- what the shelf refuses ---------------------------------------------------------------------


def test_only_a_stock_article_kept_at_the_location_has_a_stock_row(client, db_session, s):
    plain = a.create(client, s.shop, "WB-600", "Wischblatt")
    with pytest.raises(shelf.NotAStockArticle):
        shelf.lock_stock(
            db_session, dealership_id=s.dealership_id, keys=[(uuid.UUID(plain["id"]), s.parts_location_id)]
        )
    db_session.rollback()
    with pytest.raises(shelf.NotAStockArticle):
        shelf.lock_stock(db_session, dealership_id=uuid.uuid4(), keys=[s.key])
    db_session.rollback()
    assert db_session.scalars(select(Stock)).all() == []


def test_a_location_where_the_article_is_not_kept_has_no_stock_row(client, db_session, s):
    elsewhere = a.location(db_session, s.shop, "Winterthur")
    other = a.create_stock(
        client, s.shop, "BB-V-1182", "Bremsbeläge", locations=[{"locationId": elsewhere, "storagePlace": "W1"}]
    )
    winterthur = db_session.scalars(
        select(PartsLocation.id).where(PartsLocation.location_id == uuid.UUID(elsewhere))
    ).one()
    with pytest.raises(shelf.NotAStockArticle):
        shelf.lock_stock(db_session, dealership_id=s.dealership_id, keys=[(s.article_id, winterthur)])
    db_session.rollback()
    assert shelf.lock_stock(db_session, dealership_id=s.dealership_id, keys=[(uuid.UUID(other["id"]), winterthur)])
    db_session.rollback()


def test_a_booking_from_a_shelf_nothing_came_onto_with_a_value_costs_0_and_is_marked(db_session, s):
    """Section 3.3, «Cost»: a part without any purchase price can be used; its cost is 0 and it is
    marked «cost missing». Ruling 66: it goes through with nothing on hand."""

    posted = k.book_out(db_session, s, 2)

    assert (posted.movement.unit_value, posted.movement.value, posted.movement.cost_missing) == (
        _d("0"),
        _d("0"),
        True,
    )
    stock = k.row(db_session, s)
    assert (stock.on_hand, stock.average, stock.value) == (_d("-2"), None, _d("0"))


def test_a_receipt_after_bookings_at_cost_missing_counts_those_pieces_from_0(db_session, s):
    """The two pieces left at 0 keep that cost; the shelf now counts them at 6.00: a value
    difference of −12.00, and the shelf holds 8 at 6.00 (ADR-274 (3), ADR-363 (3))."""

    k.book_out(db_session, s, 2)
    posted = k.receive(db_session, s, 10, "6.00")

    assert posted.difference is not None and posted.difference.value == _d("-12")
    stock = k.row(db_session, s)
    assert (stock.on_hand, stock.average, stock.value) == (_d("8"), _d("6"), _d("48"))
    later = k.book_out(db_session, s, 1).movement
    assert (later.unit_value, later.cost_missing) == (_d("6"), False)


@pytest.mark.parametrize("quantity, price", [("1.0001", "5.00"), ("1", "5.00001")])
def test_a_figure_finer_than_its_column_is_refused_not_rounded(db_session, s, quantity, price):
    with pytest.raises(ValueError, match="decimals"):
        shelf.receive(
            db_session,
            k.locked(db_session, s),
            quantity=Decimal(quantity),
            unit_price=Decimal(price),
            purchase_order_line_id=k.stock_line(db_session, s, 1, "5.00"),
            actor_id=None,
        )
    db_session.rollback()


def test_a_receipt_names_a_purchase_order_line_of_its_article_and_location(client, db_session, s):
    other = k.make_shelf(client, db_session, number="BF-DOT4-1L", name="Bremsflüssigkeit")
    foreign_line = k.stock_line(db_session, other, 1, "5.00")
    with pytest.raises(ValueError, match="purchase order line"):
        shelf.receive(
            db_session,
            k.locked(db_session, s),
            quantity=Decimal(1),
            unit_price=Decimal(5),
            purchase_order_line_id=foreign_line,
            actor_id=None,
        )
    db_session.rollback()


# --- the journal is never changed (check 206) ---------------------------------------------------


def test_the_journal_is_declared_append_only():
    assert REFUSING_TABLES["parts_stock_movement"] == ()


@POSTGRES_SQL
def test_check_206_a_stock_movement_cannot_be_changed_or_deleted_in_the_database(engine, db_session, s):
    movement = k.receive(db_session, s, 3, "5.00").movement
    assert has_refusal_trigger(engine, "parts_stock_movement")
    assert_update_refused(engine, "parts_stock_movement", movement.id, "quantity", 4)
    assert_update_refused(engine, "parts_stock_movement", movement.id, "value", 0)
    assert_delete_refused(engine, "parts_stock_movement", movement.id)


# --- the nightly reconciliation compares each row with its journal ------------------------------


def test_the_reconciliation_finds_nothing_while_every_row_is_its_journal(db_session, s):
    k.receive(db_session, s, 1, "5.00")
    k.book_out(db_session, s, 2)
    k.receive(db_session, s, 10, "6.00")
    assert reconciliation.run(db_session).orphans_found == 0


@pytest.mark.parametrize(
    "column, value",
    [("on_hand", "7"), ("value", "1.5"), ("average", "5.5"), ("last_sequence", "9")],
)
def test_a_stock_row_that_disagrees_with_its_journal_is_reported(db_session, s, column, value):
    k.receive(db_session, s, 3, "5.00")
    stock_id = k.row(db_session, s).id
    db_session.execute(
        text(f"UPDATE parts_stock SET {column} = :value WHERE id = :id"), {"value": value, "id": stock_id}
    )
    db_session.commit()

    with pytest.raises(ReconciliationAlarm) as alarm:
        reconciliation.run(db_session)
    assert {(o.check_label, o.source_row_id) for o in alarm.value.orphans} == {
        ("parts_stock disagrees with its journal (on hand, value, average or last sequence)", stock_id)
    }
