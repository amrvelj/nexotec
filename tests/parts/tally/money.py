"""The money tally (KAN-1006, ADR-274 (6); slice 2, section 3.11, finding U3 of the review):

    what was bought = what went onto orders + the shelf + the order shelf + the list «Teile ohne
    Auftrag» + returned + written off + the value differences, to the Rappen.

Kept by the test itself, like the other two: every action that buys, moves or gives back value
tells it what it typed (quantity × unit price, exact as `Fraction`), never what Nexotec answered.
`bought` is the one door — money comes into the house only by a purchase arriving, and leaves it
only by that arrival being taken back — so the identity above holds by construction, and each
spot's value is compared with Nexotec's own figure after every action.

A piece that arrived **without a purchase price** (check 134) has no value; it is counted on its
spot as «cost unknown», never as zero, and compared as such: a system that priced it at zero, or
at the line's price, is a difference.

KAN-1006 PR-1 brings the places a part bought for an order passes (the order shelf, the list);
PR-2 the ways off the list — written off, and to another order's line — each through `move`.
The shelf's value (`AveragePriceTally`), bookings out, returns, write-offs and value differences
join with the tickets that build them (KAN-965, KAN-1007, KAN-966), each through `move`.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

from tests.parts.tally.pieces import Key, Place, Quantity, TallyError, as_fraction

_RAPPEN = Decimal("0.01")
# Where a bought piece's value can lie, in section 3.11's words.
VALUED_PLACES = frozenset(
    {Place.SHELF, Place.ORDER_SHELF, Place.FITTED, Place.WITHOUT_ORDER, Place.RETURN, Place.WRITTEN_OFF}
)


def to_rappen(amount: Fraction) -> Decimal:
    return (Decimal(amount.numerator) / Decimal(amount.denominator)).quantize(_RAPPEN, rounding=ROUND_HALF_UP)


class MoneyTally:
    def __init__(self) -> None:
        # key → [pieces, value of the pieces whose price was known, pieces without a price]
        self._held: dict[Key, list[Fraction]] = defaultdict(lambda: [Fraction(), Fraction(), Fraction()])
        self.bought = Fraction()

    def _spot(self, key: Key) -> list[Fraction]:
        if key[2] not in VALUED_PLACES:
            raise TallyError(f"{key[2].value} holds no value: nothing bought lies there")
        return self._held[key]

    def buy(self, key: Key, quantity: Quantity, unit_price: Quantity | None) -> None:
        """Pieces arrived for the house at `unit_price` per unit (None: unknown, check 134)."""

        amount = as_fraction(quantity)
        if amount <= 0:
            raise TallyError(f"a purchase takes a quantity above zero, not {quantity!r}")
        spot = self._spot(key)
        spot[0] += amount
        if unit_price is None:
            spot[2] += amount
        else:
            value = amount * as_fraction(unit_price)
            spot[1] += value
            self.bought += value

    def give_back(self, key: Key, quantity: Quantity, unit_price: Quantity | None) -> None:
        """An arrival taken back: its pieces leave the house's money at the price they came with."""

        amount = as_fraction(quantity)
        spot = self._spot(key)
        if amount <= 0 or spot[0] < amount:
            raise TallyError(f"only {spot[0]} lie at {key!r}; {quantity!r} cannot be given back")
        spot[0] -= amount
        if unit_price is None:
            if spot[2] < amount:
                raise TallyError(f"only {spot[2]} pieces without a price lie at {key!r}")
            spot[2] -= amount
        else:
            value = amount * as_fraction(unit_price)
            spot[1] -= value
            self.bought -= value

    def move(self, source: Key, target: Key, quantity: Quantity, unit_price: Quantity | None) -> None:
        """Pieces change place inside the house at the price they came with (decision 221): what was
        bought does not change, the value goes with them (KAN-1006 PR-2: written off, taken from the
        list for another order)."""

        amount = as_fraction(quantity)
        held, to = self._spot(source), self._spot(target)
        if amount <= 0 or held[0] < amount:
            raise TallyError(f"only {held[0]} lie at {source!r}; {quantity!r} cannot move")
        held[0] -= amount
        to[0] += amount
        if unit_price is None:
            if held[2] < amount:
                raise TallyError(f"only {held[2]} pieces without a price lie at {source!r}")
            held[2] -= amount
            to[2] += amount
        else:
            value = amount * as_fraction(unit_price)
            held[1] -= value
            to[1] += value

    def balance(self) -> Fraction:
        """bought − Σ every place's value: zero, or a Rappen was created or lost."""

        return self.bought - sum((spot[1] for spot in self._held.values()), Fraction())

    def quantities(self) -> dict[Key, Fraction]:
        return {key: spot[0] for key, spot in self._held.items() if spot[0]}

    def differences(self, nexotec: Mapping[Key, tuple[Quantity, Quantity]]) -> list[str]:
        """Nexotec's (value, pieces without a price) per spot against the tally's, to the Rappen."""

        found: list[str] = []
        if self.balance():
            found.append(f"the money tally is off by {self.balance()}: bought ≠ the sum of the places")
        own = {key: (spot[1], spot[2]) for key, spot in self._held.items() if spot[0]}
        theirs = {
            key: (as_fraction(value), as_fraction(unknown))
            for key, (value, unknown) in nexotec.items()
            if as_fraction(value) or as_fraction(unknown)
        }
        for key in sorted(set(own) | set(theirs), key=repr):
            mine = own.get(key, (Fraction(), Fraction()))
            other = theirs.get(key, (Fraction(), Fraction()))
            if to_rappen(mine[0]) != to_rappen(other[0]) or mine[1] != other[1]:
                article, location, place, reference = key
                found.append(
                    f"{article!r} at {location!r}, {place.value} ({reference!r}): the tally has CHF "
                    f"{to_rappen(mine[0])} and {mine[1]} without a price, Nexotec CHF {to_rappen(other[0])} "
                    f"and {other[1]}"
                )
        return found


def between(money: MoneyTally, pieces: Mapping[Key, Fraction]) -> list[str]:
    """The money tally's pieces are the pieces tally's, on every valued spot it holds."""

    return [
        f"{key!r}: the money tally holds {quantity} pieces, the pieces tally {pieces.get(key, Fraction())} — the action "
        "told only one of them"
        for key, quantity in money.quantities().items()
        if pieces.get(key, Fraction()) != quantity
    ]


__all__ = ["VALUED_PLACES", "MoneyTally", "between", "to_rappen"]
