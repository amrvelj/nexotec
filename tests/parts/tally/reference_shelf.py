"""A small shelf that stands in for Nexotec while Nexotec has none (KAN-963, ADR-260).

Ticket 1 of slice 2 builds no stock, so the tallies cannot yet be run against the product. They
are proved here instead: `ReferenceShelf` keeps its own figures the way a system would (plain
counters, its own arithmetic in `Decimal`), the actions below drive it and the tallies side by
side, and `fault=` plants the mistakes the tallies exist to catch. KAN-965 replaces this shelf by
a reader of Nexotec and keeps the tallies.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Hashable
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from tests.parts.tally.pieces import Place, Spot
from tests.parts.tally.runner import World

LOCATION = "Zürich"
ARTICLES = ("FI-OEL-2241", "BF-DOT4-1L")
# What can be planted: a piece lost on the way back, a piece created at the goods receipt, a
# piece in two places after a booking, an average that weighs a receipt as one piece.
FAULTS = ("piece_lost", "piece_created", "piece_in_two_places", "average_off")


class ReferenceShelf:
    """Implements `runner.Reader` over its own counters."""

    def __init__(self, fault: str | None = None) -> None:
        assert fault is None or fault in FAULTS, fault
        self.fault = fault
        self.count: dict[tuple[Hashable, Hashable, Place], Decimal] = defaultdict(Decimal)
        self.average: dict[tuple[Hashable, Hashable], Decimal | None] = defaultdict(lambda: None)

    def places(self):
        return dict(self.count)

    def averages(self):
        return dict(self.average)

    def order(self, article: str, quantity: Decimal) -> None:
        self.count[(article, LOCATION, Place.OWED_BY_SUPPLIER)] += quantity

    def cancel(self, article: str, quantity: Decimal) -> None:
        self.count[(article, LOCATION, Place.OWED_BY_SUPPLIER)] -= quantity

    def receive(self, article: str, quantity: Decimal, price: Decimal) -> None:
        self.count[(article, LOCATION, Place.OWED_BY_SUPPLIER)] -= quantity
        self._onto_the_shelf(article, quantity + (1 if self.fault == "piece_created" else 0), price)

    def book_out(self, article: str, quantity: Decimal) -> Decimal:
        if self.fault != "piece_in_two_places":
            self.count[(article, LOCATION, Place.SHELF)] -= quantity
        self.count[(article, LOCATION, Place.FITTED)] += quantity
        return quantity * (self.average[(article, LOCATION)] or Decimal(0))

    def take_back(self, article: str, quantity: Decimal, value: Decimal) -> None:
        self.count[(article, LOCATION, Place.FITTED)] -= quantity
        if self.fault != "piece_lost":
            self._onto_the_shelf(article, quantity, value / quantity)

    def _onto_the_shelf(self, article: str, quantity: Decimal, unit_value: Decimal) -> None:
        key = (article, LOCATION)
        level = self.count[(article, LOCATION, Place.SHELF)]
        average = self.average[key]
        weight = Decimal(1) if self.fault == "average_off" else quantity
        if average is None or level <= 0:
            self.average[key] = unit_value
        else:
            self.average[key] = (level * average + weight * unit_value) / (level + weight)
        self.count[(article, LOCATION, Place.SHELF)] = level + quantity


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
        world.reader.order(article, quantity)  # type: ignore[attr-defined]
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
        world.reader.receive(article, quantity, price)  # type: ignore[attr-defined]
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
        world.reader.cancel(article, quantity)  # type: ignore[attr-defined]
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
        world.reader.book_out(article, quantity)  # type: ignore[attr-defined]
        world.pieces.move(
            article, quantity, location=LOCATION, source=Spot(Place.SHELF), target=Spot(Place.FITTED, line)
        )
        value = world.prices.issue(article, quantity, location=LOCATION)
        world.notes.setdefault("booked", []).append((line, article, quantity, value))


@dataclass
class TakeBack:
    name: str = "take a booking back"

    def applicable(self, world: World) -> bool:
        return bool(world.notes.get("booked"))

    def apply(self, world: World, rng: random.Random) -> None:
        booked = world.notes["booked"]
        line, article, quantity, value = booked.pop(rng.randrange(len(booked)))
        world.reader.take_back(article, quantity, _as_decimal(value))  # type: ignore[attr-defined]
        world.pieces.move(
            article, quantity, location=LOCATION, source=Spot(Place.FITTED, line), target=Spot(Place.SHELF)
        )
        world.prices.take_back(article, quantity, location=LOCATION, value=value)


ACTIONS = (Order(), Receive(), Cancel(), BookOut(), TakeBack())


def _as_decimal(value: Fraction) -> Decimal:
    return Decimal(value.numerator) / Decimal(value.denominator)
