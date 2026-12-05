"""How many decimals a number carries, counted from its digits as written (KAN-976).

``Decimal.normalize()`` rounds to the context's 28 significant digits before it strips
trailing zeros, so ``30.0000000000000000000000000001`` would read as ``30`` and pass a
whole-number check. This counts on the exact digit tuple instead: trailing zeros aside,
and a zero has no decimals however it is written (``0E-10``).
"""

from __future__ import annotations

from decimal import Decimal


def decimal_places(value: Decimal) -> int:
    """The decimals ``value`` needs; a finite value is expected (the caller checks)."""

    digits, exponent = value.as_tuple()[1:]
    if not isinstance(exponent, int) or not any(digits):
        return 0
    trailing_zeros = len(digits) - len("".join(map(str, digits)).rstrip("0"))
    return max(0, -(exponent + trailing_zeros))
