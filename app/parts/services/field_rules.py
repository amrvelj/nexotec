"""One rule for every field (KAN-963; Aftersales build slice 2, section 3.1 «One rule for
every field», decisions 189 and 210; ADR-261).

The rules sit behind the screen and refuse whoever calls them — the desk, the phone, a later
import. Each refusal says why in one sentence (its `reason` has a sentence in the SPA's four
languages). They are plain functions over plain values: the caller reads the settings (P4, P5:
`parts_settings`) and the unit, and passes them in.

- **A quantity** is a number above zero. A unit says whether it takes decimals: without, 1.5
  is refused (check 107). At most three decimals are kept (`Numeric(12, 3)`).
- **A price** per unit is never below zero and keeps at most four decimals as typed
  (`Numeric(12, 4)`). A purchase price is typed, never filled in silently: nothing here
  defaults one.
- **A coming date** is a real calendar date (the request's own type sees to that) that is not
  past, within P4 days where the Betrieb set P4.
- **«Far above»**: a quantity above P5 times the largest of the figures it is measured against
  (ordered, needed, on the shelf) is asked once, with the figures — a 409 that names them
  until the request confirms that very quantity (check 198). Without P5 nothing is far above.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from decimal import Decimal

from app.core.errors import ConflictError, UnprocessableEntityError

QUANTITY_DECIMALS = 3
PRICE_DECIMALS = 4
# Numeric(12, 3) and Numeric(12, 4): nine and eight digits before the point.
_QUANTITY_LIMIT = Decimal(10) ** 9
_PRICE_LIMIT = Decimal(10) ** 8


def _refuse(reason: str, message: str, **details: object) -> UnprocessableEntityError:
    return UnprocessableEntityError(message, details={"reason": reason, **details})


def _decimals(value: Decimal) -> int:
    exponent = value.normalize().as_tuple().exponent
    return -exponent if isinstance(exponent, int) and exponent < 0 else 0


def check_quantity(quantity: Decimal, *, takes_decimals: bool, field: str = "quantity") -> Decimal:
    """The quantity as it may be stored, or 422: not above zero, a fraction of a unit that takes
    none, more than three decimals, or too large to be meant."""

    if not quantity.is_finite() or quantity <= 0:
        raise _refuse("parts_quantity_not_above_zero", "A quantity is a number above zero.", field=field)
    if not takes_decimals and quantity != quantity.to_integral_value():
        raise _refuse("parts_quantity_not_whole", "This unit takes whole numbers only.", field=field)
    if _decimals(quantity) > QUANTITY_DECIMALS:
        raise _refuse(
            "parts_quantity_too_precise",
            f"A quantity has at most {QUANTITY_DECIMALS} decimals.",
            field=field,
            decimals=QUANTITY_DECIMALS,
        )
    if quantity >= _QUANTITY_LIMIT:
        raise _refuse("parts_quantity_too_large", "This quantity is too large.", field=field)
    return quantity


def check_price(price: Decimal, *, field: str = "price") -> Decimal:
    """A price per unit as it may be stored, or 422: below zero, more than four decimals, or
    too large to be meant. Zero is a price."""

    if not price.is_finite() or price < 0:
        raise _refuse("parts_price_below_zero", "A price is never below zero.", field=field)
    if _decimals(price) > PRICE_DECIMALS:
        raise _refuse(
            "parts_price_too_precise",
            f"A price has at most {PRICE_DECIMALS} decimals.",
            field=field,
            decimals=PRICE_DECIMALS,
        )
    if price >= _PRICE_LIMIT:
        raise _refuse("parts_price_too_large", "This price is too large.", field=field)
    return price


def check_coming_date(value: dt.date, *, today: dt.date, days_ahead: int | None, field: str = "date") -> dt.date:
    """A date for something to come: today or later, and within `days_ahead` (P4) where the
    Betrieb set it. `today` is the caller's Europe/Zurich day."""

    if value < today:
        raise _refuse("parts_date_in_the_past", "This date lies in the past.", field=field)
    if days_ahead is not None:
        latest = today + dt.timedelta(days=days_ahead)
        if value > latest:
            raise _refuse(
                "parts_date_too_far_ahead",
                "This date lies further ahead than the business allows.",
                field=field,
                latest=latest.isoformat(),
                daysAhead=days_ahead,
            )
    return value


def is_far_above(quantity: Decimal, *, figures: Mapping[str, Decimal], factor: Decimal | None) -> bool:
    """Whether `quantity` is above `factor` (P5) times the largest positive figure it is
    measured against. No factor, or no figure above zero: nothing to be far above."""

    if factor is None:
        return False
    measure = max((figure for figure in figures.values() if figure > 0), default=None)
    return measure is not None and quantity > measure * factor


def ask_once_if_far_above(
    quantity: Decimal,
    *,
    figures: Mapping[str, Decimal],
    factor: Decimal | None,
    confirmed_quantity: Decimal | None,
    field: str = "quantity",
) -> None:
    """Check 198: a quantity far above its figures is refused once with the figures (409
    `parts_quantity_far_above`); the request goes through when it confirms this very quantity.
    A confirmation of another quantity confirms nothing."""

    if not is_far_above(quantity, figures=figures, factor=factor):
        return
    if confirmed_quantity is not None and confirmed_quantity == quantity:
        return
    raise ConflictError(
        "This quantity is far above the figures it is measured against; confirm it to go on.",
        details={
            "reason": "parts_quantity_far_above",
            "field": field,
            "quantity": format(quantity, "f"),
            "factor": format(factor, "f") if factor is not None else None,
            "figures": {name: format(figure, "f") for name, figure in figures.items()},
        },
    )
