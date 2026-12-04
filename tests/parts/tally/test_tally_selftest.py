"""KAN-963 criterion 2 (ADR-260; slice 2, section 3.11): the two tallies exist as test tools, kept
by the test itself — and they catch what they are for.

Ticket 1 builds no stock, so the tallies are proved on `reference_shelf.ReferenceShelf`: a run of
random actions on a correct shelf leaves every piece and every Rappen accounted for, and each of
four planted faults stops the run.
"""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

import pytest

from tests.parts.tally.average_price import AveragePriceTally
from tests.parts.tally.pieces import DOORS, PieceTally, Place, Spot, TallyError
from tests.parts.tally.reference_shelf import ACTIONS, FAULTS, LOCATION, ReferenceShelf
from tests.parts.tally.runner import TallyMismatch, World, compare, run

ARTICLE = "FI-OEL-2241"
ORDERED = Spot(Place.OWED_BY_SUPPLIER, "B-1")


def _owed(tally: PieceTally, quantity) -> None:
    tally.move(ARTICLE, quantity, location=LOCATION, source=Spot(Place.OUTSIDE), target=ORDERED)


# --- the pieces --------------------------------------------------------------------------------


def test_a_piece_comes_into_the_house_only_as_owed_by_a_supplier_with_its_purchase_order():
    tally = PieceTally()

    with pytest.raises(TallyError, match="no door from outside to shelf"):
        tally.move(ARTICLE, 1, location=LOCATION, source=Spot(Place.OUTSIDE), target=Spot(Place.SHELF))
    with pytest.raises(TallyError, match="names its purchase order"):
        tally.move(ARTICLE, 1, location=LOCATION, source=Spot(Place.OUTSIDE), target=Spot(Place.OWED_BY_SUPPLIER))
    _owed(tally, 4)

    assert tally.by_place() == {(ARTICLE, LOCATION, Place.OWED_BY_SUPPLIER): 4}
    assert set(DOORS) == {(Place.OUTSIDE, Place.OWED_BY_SUPPLIER), (Place.OWED_BY_SUPPLIER, Place.OUTSIDE)}


def test_a_move_puts_every_piece_in_exactly_one_place():
    tally = PieceTally()
    _owed(tally, 4)

    tally.move(ARTICLE, 4, location=LOCATION, source=ORDERED, target=Spot(Place.ORDER_SHELF, "line-1"))
    tally.move(
        ARTICLE, 3, location=LOCATION, source=Spot(Place.ORDER_SHELF, "line-1"), target=Spot(Place.FITTED, "line-1")
    )
    tally.move(
        ARTICLE, 1, location=LOCATION, source=Spot(Place.ORDER_SHELF, "line-1"), target=Spot(Place.WITHOUT_ORDER)
    )

    assert tally.by_place() == {
        (ARTICLE, LOCATION, Place.FITTED): 3,
        (ARTICLE, LOCATION, Place.WITHOUT_ORDER): 1,
    }
    assert sum(tally.by_place().values()) == 4


def test_no_place_but_the_shelf_gives_what_it_does_not_hold():
    tally = PieceTally()
    _owed(tally, 2)

    with pytest.raises(TallyError, match="only 2 of 'FI-OEL-2241' lie owed_by_supplier"):
        tally.move(ARTICLE, 3, location=LOCATION, source=ORDERED, target=Spot(Place.SHELF))
    with pytest.raises(TallyError, match="only 0 of"):
        tally.move(ARTICLE, 1, location=LOCATION, source=Spot(Place.FITTED, "line-9"), target=Spot(Place.SHELF))
    # Ruling 66: a booking goes through when nothing is on hand; the level stands below zero.
    tally.move(ARTICLE, 1, location=LOCATION, source=Spot(Place.SHELF), target=Spot(Place.FITTED, "line-1"))

    assert tally.at(ARTICLE, location=LOCATION, spot=Spot(Place.SHELF)) == -1


@pytest.mark.parametrize("quantity", [0, -1, "0.000"])
def test_a_move_takes_a_quantity_above_zero(quantity):
    with pytest.raises(TallyError, match="above zero"):
        _owed(PieceTally(), quantity)


def test_litres_move_in_fractions_without_losing_a_drop():
    tally = PieceTally()
    _owed(tally, "4.5")

    for _ in range(3):
        tally.move(ARTICLE, "1.5", location=LOCATION, source=ORDERED, target=Spot(Place.SHELF))

    assert tally.by_place() == {(ARTICLE, LOCATION, Place.SHELF): Fraction(9, 2)}


def test_an_article_in_the_house_stands_outside_the_tally():
    tally = PieceTally()
    tally.leave_uncounted("OEL-FASS")

    with pytest.raises(TallyError, match="nothing of it is counted"):
        tally.move("OEL-FASS", 1, location=LOCATION, source=Spot(Place.OUTSIDE), target=ORDERED)
    assert tally.differences({("OEL-FASS", LOCATION, Place.SHELF): 60}) == [
        "'OEL-FASS' is «in the house» and Nexotec counts 60 shelf"
    ]

    _owed(tally, 1)
    with pytest.raises(TallyError, match="cannot leave it"):
        tally.leave_uncounted(ARTICLE)


def test_the_pieces_are_compared_place_by_place():
    tally = PieceTally()
    _owed(tally, 4)
    tally.move(ARTICLE, 4, location=LOCATION, source=ORDERED, target=Spot(Place.SHELF))

    assert tally.differences({(ARTICLE, LOCATION, Place.SHELF): Decimal("4.000")}) == []
    assert tally.differences({(ARTICLE, LOCATION, Place.SHELF): 3, (ARTICLE, LOCATION, Place.FITTED): 1}) == [
        "'FI-OEL-2241' at 'Zürich', fitted: the tally has 0, Nexotec 1",
        "'FI-OEL-2241' at 'Zürich', shelf: the tally has 4, Nexotec 3",
    ]


# --- the average price ---------------------------------------------------------------------------


def test_a_receipt_updates_the_average_and_a_booking_leaves_at_it():
    prices = AveragePriceTally()

    prices.receive(ARTICLE, 4, location=LOCATION, unit_price="10.00")
    prices.receive(ARTICLE, 2, location=LOCATION, unit_price="13.00")
    left_with = prices.issue(ARTICLE, 3, location=LOCATION)

    assert prices.average(ARTICLE, location=LOCATION) == Decimal("11.00")
    assert left_with == 33


def test_on_a_level_of_zero_or_below_the_receipts_price_becomes_the_average():
    """Decision 103."""

    prices = AveragePriceTally()
    prices.receive(ARTICLE, 2, location=LOCATION, unit_price="10.00")
    prices.issue(ARTICLE, 5, location=LOCATION)

    prices.receive(ARTICLE, 4, location=LOCATION, unit_price="12.50")

    assert prices.average(ARTICLE, location=LOCATION) == Decimal("12.50")


def test_a_booking_taken_back_returns_at_the_value_it_left_with():
    """Decision 221: the average moved in between; the piece comes back at its own value."""

    prices = AveragePriceTally()
    prices.receive(ARTICLE, 2, location=LOCATION, unit_price="10.00")
    left_with = prices.issue(ARTICLE, 1, location=LOCATION)
    prices.receive(ARTICLE, 1, location=LOCATION, unit_price="16.00")

    prices.take_back(ARTICLE, 1, location=LOCATION, value=left_with)

    assert left_with == 10
    assert prices.average(ARTICLE, location=LOCATION) == Decimal("12.00")


def test_a_correction_changes_the_level_at_the_average():
    prices = AveragePriceTally()
    prices.receive(ARTICLE, 4, location=LOCATION, unit_price="10.00")

    prices.correct(ARTICLE, location=LOCATION, counted=1)
    prices.receive(ARTICLE, 1, location=LOCATION, unit_price="20.00")

    assert prices.average(ARTICLE, location=LOCATION) == Decimal("15.00")


def test_the_average_is_compared_at_the_rappen():
    prices = AveragePriceTally()
    prices.receive(ARTICLE, 1, location=LOCATION, unit_price="10.00")
    prices.receive(ARTICLE, 2, location=LOCATION, unit_price="10.01")

    assert prices.average(ARTICLE, location=LOCATION) == Decimal("10.01")  # 10.00666… rounds up
    assert prices.differences({(ARTICLE, LOCATION): Decimal("10.0067")}) == []
    assert prices.differences({(ARTICLE, LOCATION): Decimal("10.00")}) == [
        "'FI-OEL-2241' at 'Zürich': the tally's average is 10.01, Nexotec's 10.00"
    ]
    assert prices.differences({}) == ["'FI-OEL-2241' at 'Zürich': the tally's average is 10.01, Nexotec's None"]


def test_a_piece_without_any_price_costs_nothing():
    """Section 3.3: a part without any purchase price can be used; its cost is 0."""

    prices = AveragePriceTally()

    assert prices.issue(ARTICLE, 2, location=LOCATION) == 0
    assert prices.average(ARTICLE, location=LOCATION) is None


# --- the run -------------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(20))
def test_a_run_of_random_actions_on_a_correct_shelf_leaves_nothing_unaccounted(seed):
    world = World(reader=ReferenceShelf())

    applied = run(world, ACTIONS, seed=seed, steps=150)

    assert len(applied) == 150
    assert {action.name for action in ACTIONS} <= set(applied), "the run never tried every action"
    assert compare(world) == []


@pytest.mark.parametrize("fault", FAULTS)
def test_every_planted_fault_stops_the_run(fault):
    stopped = 0
    for seed in range(20):
        with pytest.raises(TallyMismatch) as mismatch:
            run(World(reader=ReferenceShelf(fault=fault)), ACTIONS, seed=seed, steps=150)
        assert f"seed {seed}, step " in str(mismatch.value)
        stopped += 1

    assert stopped == 20


def test_each_fault_is_caught_by_the_tally_it_is_for():
    def first_difference(fault: str) -> str:
        for seed in range(20):
            try:
                run(World(reader=ReferenceShelf(fault=fault)), ACTIONS, seed=seed, steps=150)
            except TallyMismatch as mismatch:
                return str(mismatch)
        raise AssertionError(fault)

    assert "the tally has" in first_difference("piece_lost")
    assert "the tally has" in first_difference("piece_created")
    assert "the tally has" in first_difference("piece_in_two_places")
    assert "the tally's average is" in first_difference("average_off")
