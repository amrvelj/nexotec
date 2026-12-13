"""KAN-1006 (ADR-274 (6)): the money tally — bought equals the sum of the places, to the Rappen;
a piece without a price is counted as such, never as zero; and it stops a reader that is off."""

from decimal import Decimal
from fractions import Fraction

import pytest

from tests.parts.tally.money import MoneyTally, between
from tests.parts.tally.pieces import Place, TallyError

SHELF_OF_ORDER = ("BB-V-1182", "Zürich", Place.ORDER_SHELF, "line-1")
ON_THE_LIST = ("BB-V-1182", "Zürich", Place.WITHOUT_ORDER, "TB-2026-00001")


def test_what_was_bought_is_what_lies_in_the_places():
    money = MoneyTally()
    money.buy(SHELF_OF_ORDER, 8, Decimal("12.5000"))
    money.buy(ON_THE_LIST, 2, Decimal("12.5000"))
    assert money.bought == 125
    assert money.balance() == 0
    assert money.differences({SHELF_OF_ORDER: (Decimal(100), 0), ON_THE_LIST: (Decimal(25), 0)}) == []


def test_a_reader_off_by_a_rappen_is_a_difference():
    money = MoneyTally()
    money.buy(SHELF_OF_ORDER, 3, Decimal("0.3333"))
    assert money.differences({SHELF_OF_ORDER: (Decimal("0.9999"), 0)}) == []  # CHF 1.00 both
    assert money.differences({SHELF_OF_ORDER: (Decimal("0.99"), 0)})


def test_a_piece_without_a_price_is_counted_as_such_and_never_as_zero_or_the_lines_price():
    money = MoneyTally()
    money.buy(SHELF_OF_ORDER, 2, None)
    assert money.bought == 0
    assert money.differences({SHELF_OF_ORDER: (0, 2)}) == []
    assert money.differences({SHELF_OF_ORDER: (Decimal(25), 0)})  # priced at the line's price
    assert money.differences({})  # forgotten


def test_giving_back_returns_the_value_it_came_with_and_no_more_than_lies_there():
    money = MoneyTally()
    money.buy(SHELF_OF_ORDER, 4, Decimal(10))
    money.buy(SHELF_OF_ORDER, 2, Decimal("13.25"))
    money.give_back(SHELF_OF_ORDER, 2, Decimal("13.25"))
    assert money.bought == 40 and money.balance() == 0
    with pytest.raises(TallyError):
        money.give_back(SHELF_OF_ORDER, 5, Decimal(10))
    with pytest.raises(TallyError):
        money.buy(("BB-V-1182", "Zürich", Place.OWED_BY_SUPPLIER, "TB-1"), 1, Decimal(1))


def test_the_money_tally_and_the_pieces_tally_hold_the_same_pieces():
    money = MoneyTally()
    money.buy(SHELF_OF_ORDER, 8, Decimal(1))
    assert between(money, {SHELF_OF_ORDER: Fraction(8)}) == []
    assert between(money, {SHELF_OF_ORDER: Fraction(7)})
