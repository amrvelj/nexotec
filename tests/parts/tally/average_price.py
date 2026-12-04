"""The average-price tally (KAN-963, ADR-260; slice 2, sections 3.4 and 3.11, decisions 103 and
221): the value follows the pieces.

Per shelf article and location the tally keeps the level and the average purchase price as exact
fractions, by the rules of section 3.4:

- a **receipt** updates the average with its price; on a level of zero or below, the receipt's
  price becomes the average (decision 103);
- a piece **leaves** the shelf at the average of that moment, which does not change (ruling 68);
- a booking **taken back** returns at the value it left with (decision 221);
- a **stock correction** changes the level at the average.

**Compared to the Rappen (check 199).** The tally is exact; Nexotec stores what ADR-260 (6)
names — the running average and the unit value a booking left with, each at ten decimals,
rounded half-up, and nothing rounded to the Rappen before the edge. Two figures agree when they
round to the same Rappen, or lie within a hundredth of a Rappen of each other: exact and
stored arithmetic may fall on the two sides of a half Rappen without either being wrong. A
shelf that keeps its average at four decimals or fewer, or takes a booking back at a cost
rounded to the Rappen, drifts past that and is stopped (`test_tally_selftest.py` shows it; six
decimals would hold as well — ten is the architect's margin).

The tally also keeps the level, which must equal the pieces tally's shelf
(`runner.compare`): an action that records a movement in one tally and forgets the other is
caught there. KAN-965 (the shelf) wires it to Nexotec and checks these rules against Part B
where this summary of them is too short.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

from tests.parts.tally.pieces import Quantity, TallyError, as_fraction

_RAPPEN = Decimal("0.01")
# A hundredth of a Rappen: closer than this, two averages are the same average.
_SAME = Fraction(1, 10000)


def to_rappen(amount: Fraction) -> Decimal:
    return (Decimal(amount.numerator) / Decimal(amount.denominator)).quantize(_RAPPEN, rounding=ROUND_HALF_UP)


@dataclass
class _Level:
    quantity: Fraction = Fraction()
    average: Fraction | None = None


class AveragePriceTally:
    def __init__(self) -> None:
        self._levels: dict[tuple[Hashable, Hashable], _Level] = {}

    def _level(self, article: Hashable, location: Hashable) -> _Level:
        return self._levels.setdefault((article, location), _Level())

    def _arrive(self, level: _Level, quantity: Fraction, unit_value: Fraction) -> None:
        if level.quantity <= 0 or level.average is None:
            level.average = unit_value
        else:
            level.average = (level.quantity * level.average + quantity * unit_value) / (level.quantity + quantity)
        level.quantity += quantity

    def receive(self, article: Hashable, quantity: Quantity, *, location: Hashable, unit_price: Quantity) -> None:
        amount, price = _above_zero(quantity), as_fraction(unit_price)
        if price < 0:
            raise TallyError(f"no price is below zero, not {unit_price!r}")
        self._arrive(self._level(article, location), amount, price)

    def issue(self, article: Hashable, quantity: Quantity, *, location: Hashable) -> Fraction:
        """Pieces leave the shelf. Answers the value that left with them — the cost of the line, and
        what `take_back` returns them at. Without any price the cost is 0 («cost missing»)."""

        amount = _above_zero(quantity)
        level = self._level(article, location)
        level.quantity -= amount
        return amount * (level.average or Fraction())

    def take_back(self, article: Hashable, quantity: Quantity, *, location: Hashable, value: Quantity) -> None:
        amount = _above_zero(quantity)
        self._arrive(self._level(article, location), amount, as_fraction(value) / amount)

    def correct(self, article: Hashable, *, location: Hashable, counted: Quantity) -> None:
        self._level(article, location).quantity = as_fraction(counted)

    def average(self, article: Hashable, *, location: Hashable) -> Decimal | None:
        average = self._level(article, location).average
        return None if average is None else to_rappen(average)

    def averages(self) -> dict[tuple[Hashable, Hashable], Decimal]:
        return {key: to_rappen(level.average) for key, level in self._levels.items() if level.average is not None}

    def levels(self) -> dict[tuple[Hashable, Hashable], Fraction]:
        """The level per shelf article and location, as this tally kept it."""

        return {key: level.quantity for key, level in self._levels.items()}

    def differences(self, nexotec: Mapping[tuple[Hashable, Hashable], Quantity | None]) -> list[str]:
        """Where Nexotec's average and the tally's differ to the Rappen."""

        own = {key: level.average for key, level in self._levels.items() if level.average is not None}
        theirs = {key: as_fraction(value) for key, value in nexotec.items() if value is not None}
        found: list[str] = []
        for key in sorted(set(own) | set(theirs), key=repr):
            mine, other = own.get(key), theirs.get(key)
            if (
                mine is not None
                and other is not None
                and (to_rappen(mine) == to_rappen(other) or abs(mine - other) <= _SAME)
            ):
                continue
            found.append(
                f"{key[0]!r} at {key[1]!r}: the tally's average is "
                f"{None if mine is None else to_rappen(mine)}, Nexotec's {None if other is None else to_rappen(other)}"
            )
        return found


def _above_zero(quantity: Quantity) -> Fraction:
    amount = as_fraction(quantity)
    if amount <= 0:
        raise TallyError(f"a quantity is above zero, not {quantity!r}")
    return amount
