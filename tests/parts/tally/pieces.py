"""The pieces tally (KAN-963, ADR-260; slice 2, section 3.11, decision 190): every piece lies in
exactly one place.

A double-entry ledger over (article, location, place, reference). Its one operation, `move`,
takes pieces from one spot and puts them into another — so inside the house nothing can be
created and nothing lost. Pieces enter and leave the house only through a **door** (`DOORS`):
a pair of places one of which is `OUTSIDE`, each with the rule of the slice it comes from.

The first door is the purchase order (ADR-259, decision 101): a piece comes into being as «owed
by a supplier», and only with a reference to its purchase order.
"""

from __future__ import annotations

import enum
from collections import defaultdict
from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

Quantity = int | str | Decimal | Fraction


class Place(str, enum.Enum):
    """The seven places of section 3.11, and the world outside the house."""

    SHELF = "shelf"
    ORDER_SHELF = "order_shelf"  # arrived for a line
    FITTED = "fitted"  # booked out for a line
    WITHOUT_ORDER = "without_order"  # on the list «parts without an order»
    RETURN = "return"
    WRITTEN_OFF = "written_off"
    OWED_BY_SUPPLIER = "owed_by_supplier"
    OUTSIDE = "outside"


# (from, to) → the rule that opens the door. A later ticket adds its doors here, never a way
# around `move`.
DOORS: dict[tuple[Place, Place], str] = {
    (Place.OUTSIDE, Place.OWED_BY_SUPPLIER): "a purchase order is placed (decision 101)",
    (Place.OWED_BY_SUPPLIER, Place.OUTSIDE): "a purchase is cancelled at the supplier, or its rest closed",
}
# The shelf alone may stand below zero: a booking goes through when nothing is on hand (ruling 66).
_MAY_BE_NEGATIVE = frozenset({Place.SHELF, Place.OUTSIDE})
# A piece owed by a supplier names its purchase order (ADR-259).
_NEEDS_REFERENCE = frozenset({Place.OWED_BY_SUPPLIER})


class TallyError(AssertionError):
    """An action tried something no piece can do: the action is wrong, or the rule is missing."""


@dataclass(frozen=True)
class Spot:
    place: Place
    reference: Hashable | None = None


def as_fraction(quantity: Quantity) -> Fraction:
    return quantity if isinstance(quantity, Fraction) else Fraction(str(quantity))


class PieceTally:
    def __init__(self) -> None:
        self._held: dict[tuple[Hashable, Hashable, Spot], Fraction] = defaultdict(Fraction)
        self._uncounted: set[Hashable] = set()

    def leave_uncounted(self, article: Hashable) -> None:
        """An article ticked «in the house, is not ordered» (ruling 192) stands outside the tally."""

        if any(key[0] == article and quantity for key, quantity in self._held.items()):
            raise TallyError(f"{article!r} has pieces in the tally and cannot leave it")
        self._uncounted.add(article)

    def move(self, article: Hashable, quantity: Quantity, *, location: Hashable, source: Spot, target: Spot) -> None:
        amount = as_fraction(quantity)
        if amount <= 0:
            raise TallyError(f"a move takes a quantity above zero, not {quantity!r}")
        if article in self._uncounted:
            raise TallyError(f"{article!r} is «in the house»: nothing of it is counted")
        if source == target:
            raise TallyError("a move from a spot to itself moves nothing")
        if Place.OUTSIDE in (source.place, target.place) and (source.place, target.place) not in DOORS:
            raise TallyError(
                f"no door from {source.place.value} to {target.place.value}: a piece neither appears nor vanishes there"
            )
        for spot in (source, target):
            if spot.place in _NEEDS_REFERENCE and spot.reference is None:
                raise TallyError(f"a piece {spot.place.value} names its purchase order (ADR-259)")
        left = self._held[(article, location, source)] - amount
        if left < 0 and source.place not in _MAY_BE_NEGATIVE:
            raise TallyError(
                f"only {self._held[(article, location, source)]} of {article!r} lie {source.place.value}"
                f" ({source.reference!r}); {amount} cannot leave"
            )
        self._held[(article, location, source)] = left
        self._held[(article, location, target)] += amount

    def at(self, article: Hashable, *, location: Hashable, spot: Spot) -> Fraction:
        return self._held[(article, location, spot)]

    def by_place(self) -> dict[tuple[Hashable, Hashable, Place], Fraction]:
        """The pieces in the house per article, location and place — what Nexotec must report."""

        totals: dict[tuple[Hashable, Hashable, Place], Fraction] = defaultdict(Fraction)
        for (article, location, spot), quantity in self._held.items():
            if spot.place is not Place.OUTSIDE:
                totals[(article, location, spot.place)] += quantity
        return {key: quantity for key, quantity in totals.items() if quantity}

    def differences(self, nexotec: Mapping[tuple[Hashable, Hashable, Place], Quantity]) -> list[str]:
        """Where Nexotec's own figures and the tally disagree; empty when every piece is where the
        tally says. A figure for an uncounted article is a difference too."""

        own = self.by_place()
        theirs = {key: as_fraction(quantity) for key, quantity in nexotec.items() if as_fraction(quantity)}
        found: list[str] = []
        for key in sorted(set(own) | set(theirs), key=repr):
            article, location, place = key
            if article in self._uncounted:
                found.append(f"{article!r} is «in the house» and Nexotec counts {theirs[key]} {place.value}")
            elif own.get(key, Fraction()) != theirs.get(key, Fraction()):
                found.append(
                    f"{article!r} at {location!r}, {place.value}: the tally has {own.get(key, Fraction())}, "
                    f"Nexotec {theirs.get(key, Fraction())}"
                )
        return found
