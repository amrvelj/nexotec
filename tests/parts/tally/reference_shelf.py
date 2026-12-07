"""A small shelf that stands in for Nexotec while Nexotec has none (KAN-963, ADR-260).

Ticket 1 of slice 2 builds no stock, so the tallies cannot yet be run against the product. They
are proved here instead: `ReferenceShelf` keeps its own figures the way a system would (plain
counters per place and reference, its own arithmetic in `Decimal`), the actions below drive it
and the tallies side by side, and `fault=` plants the mistakes the tallies exist to catch.
KAN-965 replaces this shelf by a reader of Nexotec and keeps the tallies.

**It stores what ADR-260 (6) says Nexotec stores:** the running average at ten decimals,
rounded half-up at every receipt, and for a booking the unit value it left with at the same
precision — which a take-back returns at. `average_decimals=` and `cost_decimals=` make it
store more coarsely, to show that the tally stops a shelf that does.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from tests.parts.tally.pieces import Key, Place, Spot
from tests.parts.tally.runner import World

LOCATION = "Zürich"
ARTICLES = ("FI-OEL-2241", "BF-DOT4-1L")
# What can be planted, each a mistake a real system could make:
# - `piece_lost`: a booking taken back never reaches the shelf;
# - `piece_created`: a goods receipt puts one piece more on the shelf than came;
# - `piece_in_two_places`: a booking shows the piece fitted and leaves it on the shelf;
# - `piece_on_the_wrong_line`: a booking shows the piece fitted for another line — every
#   per-place total still agrees;
# - `average_off`: the average weighs a receipt as one piece;
# - `piece_late`: a booking leaves the piece on the shelf until the next action, whatever that
#   is — wrong after one action and healed by the next, so only a comparison after **every**
#   action sees it.
FAULTS = ("piece_lost", "piece_created", "piece_in_two_places", "piece_on_the_wrong_line", "average_off", "piece_late")
# ADR-260 (6).
STORED_DECIMALS = 10
WRONG_LINE = "line-0"


def _rounded(value: Decimal, decimals: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)


class ReferenceShelf:
    """Implements `runner.Reader` over its own counters."""

    def __init__(
        self, fault: str | None = None, *, average_decimals: int = STORED_DECIMALS, cost_decimals: int = STORED_DECIMALS
    ) -> None:
        assert fault is None or fault in FAULTS, fault
        self.fault = fault
        self.average_decimals = average_decimals
        self.cost_decimals = cost_decimals
        self.count: dict[Key, Decimal] = defaultdict(Decimal)
        self.average: dict[tuple[Hashable, Hashable], Decimal | None] = defaultdict(lambda: None)
        self._late: Callable[[], None] | None = None

    def places(self):
        return dict(self.count)

    def averages(self):
        return dict(self.average)

    def _catch_up(self) -> None:
        if self._late is not None:
            late, self._late = self._late, None
            late()

    def order(self, article: str, quantity: Decimal, purchase_order: str) -> None:
        self._catch_up()
        self.count[(article, LOCATION, Place.OWED_BY_SUPPLIER, purchase_order)] += quantity

    def cancel(self, article: str, quantity: Decimal, purchase_order: str) -> None:
        self._catch_up()
        self.count[(article, LOCATION, Place.OWED_BY_SUPPLIER, purchase_order)] -= quantity

    def receive(self, article: str, quantity: Decimal, price: Decimal, purchase_order: str) -> None:
        self._catch_up()
        self.count[(article, LOCATION, Place.OWED_BY_SUPPLIER, purchase_order)] -= quantity
        self._onto_the_shelf(article, quantity + (1 if self.fault == "piece_created" else 0), price)

    def book_out(self, article: str, quantity: Decimal, line: str) -> Decimal:
        """Answers the unit value the pieces left with, as stored on the booking."""

        self._catch_up()
        shelf = (article, LOCATION, Place.SHELF, None)

        def leave_the_shelf() -> None:
            self.count[shelf] -= quantity

        if self.fault == "piece_late":
            self._late = leave_the_shelf
        elif self.fault != "piece_in_two_places":
            leave_the_shelf()
        fitted_for = WRONG_LINE if self.fault == "piece_on_the_wrong_line" else line
        self.count[(article, LOCATION, Place.FITTED, fitted_for)] += quantity
        return _rounded(self.average[(article, LOCATION)] or Decimal(0), self.cost_decimals)

    def take_back(self, article: str, quantity: Decimal, unit_value: Decimal, line: str) -> None:
        self._catch_up()
        fitted_for = WRONG_LINE if self.fault == "piece_on_the_wrong_line" else line
        self.count[(article, LOCATION, Place.FITTED, fitted_for)] -= quantity
        if self.fault != "piece_lost":
            self._onto_the_shelf(article, quantity, unit_value)

    def _onto_the_shelf(self, article: str, quantity: Decimal, unit_value: Decimal) -> None:
        key = (article, LOCATION)
        shelf = (article, LOCATION, Place.SHELF, None)
        level = self.count[shelf]
        average = self.average[key]
        weight = Decimal(1) if self.fault == "average_off" else quantity
        if average is None or level <= 0:
            new = unit_value
        else:
            new = (level * average + weight * unit_value) / (level + weight)
        self.average[key] = _rounded(new, self.average_decimals)
        self.count[shelf] = level + quantity


# --- the actions: each does the thing on the shelf and records it in the tallies ---------------


@dataclass
class Order:
    name: str = "order at a supplier"

    def applicable(self, world: World) -> bool:
        return True

    def apply(self, world: World, rng: random.Random) -> None:
        article, quantity = rng.choice(ARTICLES), Decimal(rng.randint(1, 6))
        number = world.notes["next"] = world.notes.get("next", 0) + 1
        purchase_order = f"B-{number}"
        world.reader.order(article, quantity, purchase_order)  # type: ignore[attr-defined]
        world.pieces.move(
            article,
            quantity,
            location=LOCATION,
            source=Spot(Place.OUTSIDE),
            target=Spot(Place.OWED_BY_SUPPLIER, purchase_order),
        )
        world.notes.setdefault("owed", []).append((purchase_order, article, quantity))


@dataclass
class Receive:
    name: str = "goods receipt onto the shelf"

    def applicable(self, world: World) -> bool:
        return bool(world.notes.get("owed"))

    def apply(self, world: World, rng: random.Random) -> None:
        owed = world.notes["owed"]
        purchase_order, article, quantity = owed.pop(rng.randrange(len(owed)))
        price = Decimal(rng.randint(500, 4000)) / 100
        world.reader.receive(article, quantity, price, purchase_order)  # type: ignore[attr-defined]
        world.pieces.move(
            article,
            quantity,
            location=LOCATION,
            source=Spot(Place.OWED_BY_SUPPLIER, purchase_order),
            target=Spot(Place.SHELF),
        )
        world.prices.receive(article, quantity, location=LOCATION, unit_price=price)


@dataclass
class Cancel:
    name: str = "cancel at the supplier"

    def applicable(self, world: World) -> bool:
        return bool(world.notes.get("owed"))

    def apply(self, world: World, rng: random.Random) -> None:
        owed = world.notes["owed"]
        purchase_order, article, quantity = owed.pop(rng.randrange(len(owed)))
        world.reader.cancel(article, quantity, purchase_order)  # type: ignore[attr-defined]
        world.pieces.move(
            article,
            quantity,
            location=LOCATION,
            source=Spot(Place.OWED_BY_SUPPLIER, purchase_order),
            target=Spot(Place.OUTSIDE),
        )


@dataclass
class BookOut:
    """Goes through when nothing is on hand, too: the level may stand below zero (ruling 66)."""

    name: str = "book out for a line"

    def applicable(self, world: World) -> bool:
        return True

    def apply(self, world: World, rng: random.Random) -> None:
        article, quantity = rng.choice(ARTICLES), Decimal(rng.randint(1, 3))
        number = world.notes["next"] = world.notes.get("next", 0) + 1
        line = f"line-{number}"
        # What Nexotec says the pieces left with — a take-back hands exactly that back to it.
        stored = world.reader.book_out(article, quantity, line)  # type: ignore[attr-defined]
        world.pieces.move(
            article, quantity, location=LOCATION, source=Spot(Place.SHELF), target=Spot(Place.FITTED, line)
        )
        value = world.prices.issue(article, quantity, location=LOCATION)
        world.notes.setdefault("booked", []).append((line, article, quantity, value, stored))


@dataclass
class TakeBack:
    name: str = "take a booking back"

    def applicable(self, world: World) -> bool:
        return bool(world.notes.get("booked"))

    def apply(self, world: World, rng: random.Random) -> None:
        booked = world.notes["booked"]
        line, article, quantity, value, stored = booked.pop(rng.randrange(len(booked)))
        world.reader.take_back(article, quantity, stored, line)  # type: ignore[attr-defined]
        world.pieces.move(
            article, quantity, location=LOCATION, source=Spot(Place.FITTED, line), target=Spot(Place.SHELF)
        )
        world.prices.take_back(article, quantity, location=LOCATION, value=value)


ACTIONS = (Order(), Receive(), Cancel(), BookOut(), TakeBack())
