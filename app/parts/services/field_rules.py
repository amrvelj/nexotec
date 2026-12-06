"""One rule for every field (KAN-963; Aftersales build slice 2, section 3.1 «One rule for
every field», decisions 189 and 210; ADR-261).

The rules sit behind the screen and refuse whoever calls them — the desk, the phone, a later
import. Each refusal says why in one sentence (its `reason` has a sentence in the SPA's four
languages). They are plain functions over plain values: the caller reads the settings (P4, P5:
`parts_settings`) and the unit, and passes them in.

- **A quantity** is a number above zero. A unit says whether it takes decimals: without, 1.5
  is refused (check 107). At most three decimals are kept (`Numeric(12, 3)`). A level that may
  be zero — an article's minimum and target, «not negative» — is not a quantity in this sense;
  its rule arrives with the article.
- **A price** per unit is never below zero and keeps at most four decimals as typed
  (`Numeric(12, 4)`). «A purchase price is typed, never filled in silently» is the writer's to
  keep: nothing here defaults one.
- **A coming date** is a real calendar date (the request's own type sees to that) that is not
  past — today is still to come, as section 3.5 refuses only «an expected date in the past» —
  and within P4 days where the Betrieb set P4.
- **«Far above»**: a quantity **above** P5 times the figure it is measured against — at exactly
  that product it is not yet asked (ADR-261 (4): «above» is read strictly, so a factor of 1
  does not ask about a quantity equal to its figure) — is asked once, with the figures: a 409
  that names them until the request confirms that very quantity (check 198). **Ruling 200:**
  each screen measures against its own figure — a delivery against what is ordered, a position
  on a job against what the job needs, a count or correction against what is on the shelf —
  so the caller names **one** measure, and the figures are only shown. **Ruling 201:** against
  a figure of zero the factor asks nothing. Without P5 nothing is far above by the factor.
  Section 5's «a delivery above what is open is always asked» holds whatever P5 and whatever
  the figure; it is the delivery's own rule (KAN-967, KAN-1008), not this one.

A value that is not a finite number never arrives from the API (the request's decimal type
refuses it); it is refused here all the same: infinity as «too large», not-a-number with the
field's first sentence, which does not describe it.

«One number field for the whole product takes comma and point alike» is the SPA's (it arrives
with the article dialog); the API takes a decimal string.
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
    """The decimals `value` was written with, trailing zeros not counted. Read from the digits
    themselves: `normalize()` would round to the context's 28 digits and hide a 29th."""

    _sign, digits, exponent = value.as_tuple()
    if not isinstance(exponent, int) or exponent >= 0 or not any(digits):
        # A whole number, a value that is not finite, or zero however it is written (`0E-10`).
        return 0
    places = -exponent
    for digit in reversed(digits):
        if places == 0 or digit != 0:
            break
        places -= 1
    return places


def check_quantity(quantity: Decimal, *, takes_decimals: bool, field: str = "quantity") -> Decimal:
    """The quantity as it may be stored, or 422: not above zero, a fraction of a unit that takes
    none, more than three decimals, or too large to be meant."""

    if quantity.is_nan() or quantity <= 0:
        raise _refuse("parts_quantity_not_above_zero", "A quantity is a number above zero.", field=field)
    if quantity.is_infinite():
        raise _refuse("parts_quantity_too_large", "This quantity is too large.", field=field)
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


def check_level(level: Decimal, *, takes_decimals: bool, field: str = "level") -> Decimal:
    """A level that may be zero — a minimum or a target (section 3.1: «not negative») — as it
    may be stored, or 422: below zero, a fraction of a unit that takes none, more than three
    decimals, or too large to be meant. A level is no quantity: zero is a level."""

    if level.is_nan() or level < 0:
        raise _refuse("parts_level_below_zero", "A minimum or a target is never below zero.", field=field)
    if level == 0:
        return level
    return check_quantity(level, takes_decimals=takes_decimals, field=field)


def check_price(price: Decimal, *, field: str = "price") -> Decimal:
    """A price per unit as it may be stored, or 422: below zero, more than four decimals, or
    too large to be meant. Zero is a price."""

    if price.is_nan() or price < 0:
        raise _refuse("parts_price_below_zero", "A price is never below zero.", field=field)
    if price.is_infinite():
        raise _refuse("parts_price_too_large", "This price is too large.", field=field)
    if _decimals(price) > PRICE_DECIMALS:
        raise _refuse(
            "parts_price_too_precise",
            f"A price has at most {PRICE_DECIMALS} decimals.",
            field=field,
            decimals=PRICE_DECIMALS,
        )
    if price >= _PRICE_LIMIT:
        raise _refuse("parts_price_too_large", "This price is too large.", field=field)
    # «-0» is zero.
    return price if price else abs(price)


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


def is_far_above(quantity: Decimal, *, measure: Decimal, factor: Decimal | None) -> bool:
    """Whether `quantity` is above `factor` (P5) times `measure`, the one figure the caller's
    screen is about (ruling 200). No factor: nothing is far above. A measure of zero (an empty
    shelf, a new article): the factor asks nothing (ruling 201). A measure below zero or not a
    number is a programming error — no figure of the slice is one."""

    if not measure.is_finite() or measure < 0:
        raise ValueError(f"«Far above» is measured against a figure that is zero or above, not {measure}.")
    if factor is None or measure == 0:
        return False
    return quantity > measure * factor


def ask_once_if_far_above(
    quantity: Decimal,
    *,
    measure: Decimal,
    figures: Mapping[str, Decimal],
    factor: Decimal | None,
    confirmed_quantity: Decimal | None,
    field: str = "quantity",
) -> None:
    """Check 198: a quantity far above its measure is refused once with the figures (409
    `parts_quantity_far_above`); the request goes through when it confirms this very quantity.
    A confirmation of another quantity confirms nothing. `figures` is what the refusal shows
    (ordered, needed, on the shelf — whatever the caller has); `measure` is the one it judged."""

    if not is_far_above(quantity, measure=measure, factor=factor):
        return
    if confirmed_quantity is not None and confirmed_quantity == quantity:
        return
    raise ConflictError(
        "This quantity is far above the figure it is measured against; confirm it to go on.",
        details={
            "reason": "parts_quantity_far_above",
            "field": field,
            "quantity": format(quantity, "f"),
            "measure": format(measure, "f"),
            "factor": format(factor, "f") if factor is not None else None,
            "figures": {name: format(figure, "f") for name, figure in figures.items()},
        },
    )
