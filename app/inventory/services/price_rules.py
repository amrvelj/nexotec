"""KAN-920 (Anto, 2026-12-03, Q1 = B): what the server refuses in a stock price.

Only a price at or below zero is refused — 422 `price_not_positive`, naming
the field. A price far from the car's list or purchase price is never
refused here: the screen asks the dealer to confirm it (warn, never block),
so a dealer can always save what they mean.
"""

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from app.core.errors import UnprocessableEntityError


def refuse_price_not_positive(value: Decimal | None, *, field: str) -> None:
    """422 `price_not_positive` for a price at or below zero. `None` (no price,
    or a price cleared) passes: whether one is required is the caller's rule."""

    if value is not None and value <= 0:
        raise UnprocessableEntityError(
            f"'{field}' must be above zero.",
            details={"reason": "price_not_positive", "field": field},
        )


def refuse_stock_prices_not_positive(values: Mapping[str, Any]) -> None:
    """A stock item's create or PATCH (snake_case field names, as dumped):
    its list and effective price, when given, are above zero."""

    refuse_price_not_positive(values.get("list_price"), field="listPrice")
    refuse_price_not_positive(values.get("effective_price"), field="effectivePrice")


def refuse_amount_negative(value: Decimal | None, *, field: str) -> None:
    """422 `amount_negative` for a cost below zero — «Nebenkosten» at
    purchase (KAN-920). Zero books nothing; a correction of a cost already
    booked is a Wagenbuch counter-entry, never a negative cost typed here."""

    if value is not None and value < 0:
        raise UnprocessableEntityError(
            f"'{field}' must not be below zero.",
            details={"reason": "amount_negative", "field": field},
        )
