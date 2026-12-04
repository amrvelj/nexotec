"""KAN-963 criterion 2 (ADR-260; slice 2, section 3.11): the two tallies exist as test tools, kept
by the test itself — and they catch what they are for.

Ticket 1 builds no stock, so the tallies are proved on `reference_shelf.ReferenceShelf`: a run of
random actions on a correct shelf — one that stores what ADR-260 (6) names — leaves every piece
and every Rappen accounted for; each planted fault stops the run, at the step it happens; and a
shelf that stores its average or a booking's cost too coarsely is stopped too.
"""

from __future__ import annotations

import random
from decimal import Decimal
from fractions import Fraction

import pytest

from tests.parts.tally.average_price import AveragePriceTally
from tests.parts.tally.pieces import DOORS, PieceTally, Place, Spot, TallyError
from tests.parts.tally.reference_shelf import ACTIONS, FAULTS, LOCATION, BookOut, ReferenceShelf
from tests.parts.tally.runner import TallyMismatch, World, between_the_tallies, compare, run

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
    assert tally.by_spot() == {(ARTICLE, LOCATION, Place.OWED_BY_SUPPLIER, "B-1"): 4}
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


def test_a_move_from_a_spot_to_itself_moves_nothing():
    tally = PieceTally()
    _owed(tally, 2)

    with pytest.raises(TallyError, match="from a spot to itself"):
        tally.move(ARTICLE, 1, location=LOCATION, source=ORDERED, target=ORDERED)


@pytest.mark.parametrize(
    ("place", "names"),
    [
        (Place.OWED_BY_SUPPLIER, "its purchase order"),
        (Place.ORDER_SHELF, "the line it arrived for"),
        (Place.FITTED, "the line it was booked out for"),
        (Place.RETURN, "its return"),
    ],
)
def test_a_piece_names_what_it_lies_there_for(place, names):
    tally = PieceTally()
    _owed(tally, 2)

    with pytest.raises(TallyError, match=f"a piece {place.value} names {names}"):
        tally.move(ARTICLE, 1, location=LOCATION, source=ORDERED, target=Spot(place))


def test_the_shelf_and_the_world_outside_take_no_reference():
    tally = PieceTally()
    _owed(tally, 2)

    with pytest.raises(TallyError, match="shelf takes no reference"):
        tally.move(ARTICLE, 1, location=LOCATION, source=ORDERED, target=Spot(Place.SHELF, "line-1"))
    with pytest.raises(TallyError, match="outside takes no reference"):
        tally.move(ARTICLE, 1, location=LOCATION, source=ORDERED, target=Spot(Place.OUTSIDE, "B-1"))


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
    assert tally.differences({("OEL-FASS", LOCATION, Place.SHELF, None): 60}) == [
        "'OEL-FASS' is «in the house» and Nexotec counts 60 shelf"
    ]

    _owed(tally, 1)
    with pytest.raises(TallyError, match="cannot leave it"):
        tally.leave_uncounted(ARTICLE)


def test_the_pieces_are_compared_place_by_place():
    tally = PieceTally()
    _owed(tally, 4)
    tally.move(ARTICLE, 4, location=LOCATION, source=ORDERED, target=Spot(Place.SHELF))

    assert tally.differences({(ARTICLE, LOCATION, Place.SHELF, None): Decimal("4.000")}) == []
    assert tally.differences(
        {(ARTICLE, LOCATION, Place.SHELF, None): 3, (ARTICLE, LOCATION, Place.FITTED, "line-1"): 1}
    ) == [
        "'FI-OEL-2241' at 'Zürich', fitted ('line-1'): the tally has 0, Nexotec 1",
        "'FI-OEL-2241' at 'Zürich', shelf: the tally has 4, Nexotec 3",
    ]
    # A figure without its reference cannot be compared: the reader is wrong, and it is said.
    with pytest.raises(TallyError, match="is not \\(article, location, place, reference\\)"):
        tally.differences({(ARTICLE, LOCATION, Place.SHELF): 4})


def test_a_piece_held_for_another_line_is_a_difference_though_the_place_totals_agree():
    """Every piece in exactly one place: the line it lies there for is part of the place."""

    tally = PieceTally()
    _owed(tally, 2)
    tally.move(ARTICLE, 2, location=LOCATION, source=ORDERED, target=Spot(Place.ORDER_SHELF, "line-1"))

    assert tally.by_place() == {(ARTICLE, LOCATION, Place.ORDER_SHELF): 2}
    assert tally.differences({(ARTICLE, LOCATION, Place.ORDER_SHELF, "line-2"): 2}) == [
        "'FI-OEL-2241' at 'Zürich', order_shelf ('line-1'): the tally has 2, Nexotec 0",
        "'FI-OEL-2241' at 'Zürich', order_shelf ('line-2'): the tally has 0, Nexotec 2",
    ]
    assert tally.differences({(ARTICLE, LOCATION, Place.ORDER_SHELF, "line-1"): 2}) == []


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


def test_the_average_is_compared_to_the_rappen():
    prices = AveragePriceTally()
    prices.receive(ARTICLE, 1, location=LOCATION, unit_price="10.00")
    prices.receive(ARTICLE, 2, location=LOCATION, unit_price="10.01")

    assert prices.average(ARTICLE, location=LOCATION) == Decimal("10.01")  # 10.00666… rounds up
    assert prices.differences({(ARTICLE, LOCATION): Decimal("10.0067")}) == []
    assert prices.differences({(ARTICLE, LOCATION): Decimal("10.00")}) == [
        "'FI-OEL-2241' at 'Zürich': the tally's average is 10.01, Nexotec's 10.00"
    ]
    assert prices.differences({}) == ["'FI-OEL-2241' at 'Zürich': the tally's average is 10.01, Nexotec's None"]
    assert prices.differences({(ARTICLE, LOCATION): Decimal("10.0067"), ("BF-DOT4-1L", LOCATION): Decimal(8)}) == [
        "'BF-DOT4-1L' at 'Zürich': the tally's average is None, Nexotec's 8.00"
    ]


def test_half_a_rappen_rounds_up():
    prices = AveragePriceTally()
    prices.receive(ARTICLE, 1, location=LOCATION, unit_price="10.00")
    prices.receive(ARTICLE, 1, location=LOCATION, unit_price="10.01")

    assert prices.average(ARTICLE, location=LOCATION) == Decimal("10.01")  # exactly 10.005


def test_two_averages_on_the_two_sides_of_half_a_rappen_are_the_same_average():
    """Exact arithmetic says 10.005 (→ 10.01); ten stored decimals may say 10.0049999999 (→ 10.00).
    Neither is wrong. A real difference of a Rappen is one."""

    prices = AveragePriceTally()
    prices.receive(ARTICLE, 1, location=LOCATION, unit_price="10.00")
    prices.receive(ARTICLE, 1, location=LOCATION, unit_price="10.01")

    assert prices.differences({(ARTICLE, LOCATION): Decimal("10.0049999999")}) == []
    # Exactly a hundredth of a Rappen apart: still the same average. A hair more: not.
    assert prices.differences({(ARTICLE, LOCATION): Decimal("10.0049")}) == []
    assert prices.differences({(ARTICLE, LOCATION): Decimal("10.00485")}) == [
        "'FI-OEL-2241' at 'Zürich': the tally's average is 10.01, Nexotec's 10.00"
    ]


def test_two_averages_that_round_to_the_same_rappen_agree_however_far_apart_below_it():
    """A reader may hand over what Nexotec shows — the Rappen figure. 10.00666… and 10.01 are
    a third of a Rappen apart and the same to the Rappen (check 199)."""

    prices = AveragePriceTally()
    prices.receive(ARTICLE, 1, location=LOCATION, unit_price="10.00")
    prices.receive(ARTICLE, 2, location=LOCATION, unit_price="10.01")

    assert prices.differences({(ARTICLE, LOCATION): Decimal("10.01")}) == []
    assert prices.differences({(ARTICLE, LOCATION): Decimal("10.0149")}) == []
    assert prices.differences({(ARTICLE, LOCATION): Decimal("10.015")}) != []


def test_no_price_is_below_zero_and_a_free_piece_pulls_the_average_down():
    prices = AveragePriceTally()
    prices.receive(ARTICLE, 1, location=LOCATION, unit_price="10.00")

    with pytest.raises(TallyError, match="no price is below zero"):
        prices.receive(ARTICLE, 1, location=LOCATION, unit_price="-0.01")
    prices.receive(ARTICLE, 1, location=LOCATION, unit_price=0)

    assert prices.average(ARTICLE, location=LOCATION) == Decimal("5.00")


def test_a_piece_without_any_price_costs_nothing():
    """Section 3.3: a part without any purchase price can be used; its cost is 0."""

    prices = AveragePriceTally()

    assert prices.issue(ARTICLE, 2, location=LOCATION) == 0
    assert prices.average(ARTICLE, location=LOCATION) is None


# --- the run -------------------------------------------------------------------------------------

SEEDS = range(20)
STEPS = 150
BOOK_OUT = BookOut().name


def _clean_run(seed: int) -> list[str]:
    return run(World(reader=ReferenceShelf()), ACTIONS, seed=seed, steps=STEPS)


@pytest.mark.parametrize("seed", SEEDS)
def test_a_run_of_random_actions_on_a_correct_shelf_leaves_nothing_unaccounted(seed):
    world = World(reader=ReferenceShelf())

    applied = run(world, ACTIONS, seed=seed, steps=STEPS)

    assert len(applied) == STEPS
    assert {action.name for action in ACTIONS} <= set(applied), "the run never tried every action"
    assert compare(world) == []


def test_a_long_run_on_a_shelf_that_stores_ten_decimals_never_drifts_past_the_rappen():
    """ADR-260 (6): what Nexotec stores is enough for check 199 over a run far longer than a day's work."""

    world = World(reader=ReferenceShelf())

    assert len(run(world, ACTIONS, seed=7, steps=5000)) == 5000


@pytest.mark.parametrize("fault", FAULTS)
def test_every_planted_fault_stops_the_run(fault):
    stopped = 0
    for seed in SEEDS:
        with pytest.raises(TallyMismatch) as mismatch:
            run(World(reader=ReferenceShelf(fault=fault)), ACTIONS, seed=seed, steps=STEPS)
        assert f"seed {seed}, step " in str(mismatch.value)
        stopped += 1

    assert stopped == len(SEEDS)


@pytest.mark.parametrize("fault", ["piece_in_two_places", "piece_on_the_wrong_line", "piece_late"])
def test_the_run_is_compared_after_every_action(fault):
    """«Compared after every one» (section 3.11): a booking that goes wrong is seen at that step,
    not at the end of the run. `piece_late` is healed by the very next action, so a runner that
    compared less often than every step would let it through."""

    for seed in SEEDS:
        # The same seed applies the same actions until the fault shows.
        first_booking = _clean_run(seed).index(BOOK_OUT) + 1

        with pytest.raises(TallyMismatch) as mismatch:
            run(World(reader=ReferenceShelf(fault=fault)), ACTIONS, seed=seed, steps=STEPS)

        assert str(mismatch.value).startswith(f"seed {seed}, step {first_booking}, after «{BOOK_OUT}»:")


def test_a_fault_healed_by_the_next_action_leaves_no_trace_at_the_end():
    """Why the step matters: at the end of a run whose last action is no booking, the late piece
    has left the shelf and the two books agree again."""

    shelf = ReferenceShelf(fault="piece_late")
    world = World(reader=shelf)
    BookOut().apply(world, random.Random(1))
    assert compare(world) != []

    shelf.order("FI-OEL-2241", Decimal(1), "B-9")
    world.pieces.move(
        "FI-OEL-2241", 1, location=LOCATION, source=Spot(Place.OUTSIDE), target=Spot(Place.OWED_BY_SUPPLIER, "B-9")
    )

    assert compare(world) == []


def test_each_fault_is_caught_by_the_tally_it_is_for():
    def first_difference(fault: str) -> str:
        for seed in SEEDS:
            try:
                run(World(reader=ReferenceShelf(fault=fault)), ACTIONS, seed=seed, steps=STEPS)
            except TallyMismatch as mismatch:
                return str(mismatch)
        raise AssertionError(fault)

    for fault in ("piece_lost", "piece_created", "piece_in_two_places", "piece_late"):
        assert "the tally has" in first_difference(fault), fault
    # Per place the totals agree; only the line tells.
    assert "fitted ('line-0'): the tally has 0, Nexotec" in first_difference("piece_on_the_wrong_line")
    assert "the tally's average is" in first_difference("average_off")


@pytest.mark.parametrize(
    ("stores", "steps", "seeds", "at_least"),
    [
        # A booking's cost kept at the Rappen, which a take-back then returns at: within a short
        # run, in most seeds (measured: 17 of 20).
        ({"cost_decimals": 2}, STEPS, range(20), 15),
        # The average kept at the Rappen: every short run.
        ({"average_decimals": 2}, STEPS, range(20), 20),
        # The average at four decimals, as a purchase price is stored (ADR-261): a short run
        # stays within the Rappen, every long one drifts past it.
        ({"average_decimals": 4}, 2000, range(5), 5),
    ],
)
def test_a_shelf_that_stores_its_average_at_four_decimals_or_fewer_is_stopped(stores, steps, seeds, at_least):
    """What ADR-260 (6) rules out, measured: the same correct rules with the average at four
    decimals or fewer, or a booking's cost at the Rappen, drift past the Rappen — and the tally
    says so instead of being loosened. **Not shown, because it is not so:** six or eight decimals
    hold just as ten do over these runs; ten is the architect's margin, not a measured need."""

    stopped = []
    for seed in seeds:
        try:
            run(World(reader=ReferenceShelf(**stores)), ACTIONS, seed=seed, steps=steps)
        except TallyMismatch as mismatch:
            assert "the tally's average is" in str(mismatch)
            stopped.append(seed)

    assert len(stopped) >= at_least, stopped


def test_an_action_that_tells_only_one_tally_is_caught_whatever_nexotec_says():
    """The level the price tally keeps is the pieces tally's shelf."""

    world = World(reader=ReferenceShelf())
    world.pieces.move(ARTICLE, 2, location=LOCATION, source=Spot(Place.OUTSIDE), target=ORDERED)
    world.pieces.move(ARTICLE, 2, location=LOCATION, source=ORDERED, target=Spot(Place.SHELF))
    world.prices.receive(ARTICLE, 2, location=LOCATION, unit_price="10.00")
    assert between_the_tallies(world) == []

    # A receipt recorded in the price tally only — and a system that keeps no average at all.
    world.prices.receive(ARTICLE, 3, location=LOCATION, unit_price="10.00")

    assert between_the_tallies(world) == [
        "'FI-OEL-2241' at 'Zürich': the price tally's level is 5, the pieces tally's shelf 2 — the action told only one of them"
    ]
    assert between_the_tallies(world)[0] in compare(world)


def test_a_piece_put_on_the_shelf_without_telling_the_price_tally_is_caught_too():
    """The other direction: the pieces tally told, the price tally never heard of the article."""

    world = World(reader=ReferenceShelf())
    world.pieces.move(ARTICLE, 2, location=LOCATION, source=Spot(Place.OUTSIDE), target=ORDERED)
    world.pieces.move(ARTICLE, 2, location=LOCATION, source=ORDERED, target=Spot(Place.SHELF))

    assert between_the_tallies(world) == [
        "'FI-OEL-2241' at 'Zürich': the price tally's level is 0, the pieces tally's shelf 2 — the action told only one of them"
    ]
