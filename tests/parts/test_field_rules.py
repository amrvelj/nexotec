"""KAN-963: the one rule for every field (slice 2, section 3.1; decisions 189 and 210;
checks 107 and 198 at the level of the rule — no booking exists before KAN-965)."""

import datetime as dt
from decimal import Decimal

import pytest

from app.core.errors import ConflictError, UnprocessableEntityError
from app.parts.services import field_rules as rules

D = Decimal


def _reason(call, error=UnprocessableEntityError) -> str:
    with pytest.raises(error) as raised:
        call()
    return (raised.value.details or {})["reason"]


# --- quantity (check 107) ---------------------------------------------------------------------


def test_check_107_a_unit_without_decimals_refuses_one_and_a_half():
    assert _reason(lambda: rules.check_quantity(D("1.5"), takes_decimals=False)) == "parts_quantity_not_whole"
    assert rules.check_quantity(D("1.5"), takes_decimals=True) == D("1.5")
    assert rules.check_quantity(D("2"), takes_decimals=False) == D("2")
    # «2.0» is two pieces, however it was typed.
    assert rules.check_quantity(D("2.000"), takes_decimals=False) == D("2.000")


@pytest.mark.parametrize("quantity", ["0", "0.000", "-1", "-0.5", "NaN", "-Infinity"])
def test_check_107_a_quantity_is_a_number_above_zero(quantity):
    for takes_decimals in (True, False):
        assert (
            _reason(lambda: rules.check_quantity(D(quantity), takes_decimals=takes_decimals))  # noqa: B023
            == "parts_quantity_not_above_zero"
        )


def test_a_quantity_keeps_three_decimals_and_fits_its_column():
    assert rules.check_quantity(D("0.001"), takes_decimals=True) == D("0.001")
    assert _reason(lambda: rules.check_quantity(D("0.0001"), takes_decimals=True)) == "parts_quantity_too_precise"
    assert rules.check_quantity(D("999999999.999"), takes_decimals=True) == D("999999999.999")
    assert _reason(lambda: rules.check_quantity(D("1000000000"), takes_decimals=True)) == "parts_quantity_too_large"


@pytest.mark.parametrize("digits", ["12345.00000000000000000000000001", "0.00010000000000000000000000000000"])
def test_a_decimal_beyond_the_28th_digit_is_still_counted(digits):
    """`Decimal.normalize()` rounds to the context's 28 digits; the rule reads the digits."""

    assert _reason(lambda: rules.check_quantity(D(digits), takes_decimals=True)) == "parts_quantity_too_precise"
    assert _reason(lambda: rules.check_price(D(digits + "1"))) == "parts_price_too_precise"
    # Trailing zeros are no decimals, however many.
    assert rules.check_quantity(D("1.5" + "0" * 40), takes_decimals=True) == D("1.5")
    assert rules.check_price(D("1.2345" + "0" * 40)) == D("1.2345")


def test_infinity_is_too_large_and_not_a_number_is_refused():
    assert _reason(lambda: rules.check_quantity(D("Infinity"), takes_decimals=True)) == "parts_quantity_too_large"
    assert _reason(lambda: rules.check_price(D("Infinity"))) == "parts_price_too_large"
    assert _reason(lambda: rules.check_price(D("-Infinity"))) == "parts_price_below_zero"
    assert _reason(lambda: rules.check_quantity(D("NaN"), takes_decimals=True)) == "parts_quantity_not_above_zero"


def test_a_refusal_names_the_field_it_judged():
    with pytest.raises(UnprocessableEntityError) as raised:
        rules.check_quantity(D("0"), takes_decimals=True, field="purchaseUnitContent")
    assert raised.value.details == {"reason": "parts_quantity_not_above_zero", "field": "purchaseUnitContent"}


# --- price ---------------------------------------------------------------------------------------


def test_no_price_is_below_zero_and_zero_is_a_price():
    assert rules.check_price(D("0")) == D("0")
    assert str(rules.check_price(D("-0"))) == "0"
    # Zero is a price however it is written or worked out: `0E-6` has no decimals to count.
    for zero in (D("0.000000"), D("0E-10"), D("0.00") * D("0.0000"), D("-0.000000")):
        assert rules.check_price(zero) == 0
        assert str(rules.check_price(zero)).lstrip("-").startswith("0")
        assert not rules.check_price(zero).is_signed()
    assert rules.check_price(D("12.3456")) == D("12.3456")
    assert _reason(lambda: rules.check_price(D("-0.01"))) == "parts_price_below_zero"
    assert _reason(lambda: rules.check_price(D("NaN"))) == "parts_price_below_zero"
    assert _reason(lambda: rules.check_price(D("1.23456"))) == "parts_price_too_precise"
    assert _reason(lambda: rules.check_price(D("100000000"))) == "parts_price_too_large"


# --- a coming date -------------------------------------------------------------------------------

TODAY = dt.date(2026, 12, 4)


def test_a_coming_date_is_not_past_and_today_will_do():
    assert rules.check_coming_date(TODAY, today=TODAY, days_ahead=None) == TODAY
    assert _reason(
        lambda: rules.check_coming_date(TODAY - dt.timedelta(days=1), today=TODAY, days_ahead=None)
    ) == "parts_date_in_the_past"
    # Without P4 any date to come is enough (section 5: «a real date in the future is enough»).
    assert rules.check_coming_date(dt.date(2099, 1, 1), today=TODAY, days_ahead=None) == dt.date(2099, 1, 1)


def test_with_p4_a_date_lies_within_the_days_the_betrieb_set():
    last = TODAY + dt.timedelta(days=30)
    assert rules.check_coming_date(last, today=TODAY, days_ahead=30) == last
    with pytest.raises(UnprocessableEntityError) as raised:
        rules.check_coming_date(last + dt.timedelta(days=1), today=TODAY, days_ahead=30, field="expectedOn")
    assert raised.value.details == {
        "reason": "parts_date_too_far_ahead",
        "field": "expectedOn",
        "latest": "2027-01-03",
        "daysAhead": 30,
    }


# --- «far above» (check 198) ---------------------------------------------------------------------


def test_without_p5_nothing_is_far_above_by_the_factor():
    assert not rules.is_far_above(D("100000"), measure=D("1"), factor=None)
    rules.ask_once_if_far_above(
        D("100000"), measure=D("1"), figures={"ordered": D("1")}, factor=None, confirmed_quantity=None
    )


def test_far_above_is_above_the_factor_times_the_one_measure_the_caller_names():
    assert not rules.is_far_above(D("30"), measure=D("10"), factor=D("3"))
    assert rules.is_far_above(D("30.001"), measure=D("10"), factor=D("3"))
    assert rules.is_far_above(D("12.6"), measure=D("10"), factor=D("1.25"))
    assert not rules.is_far_above(D("12.5"), measure=D("10"), factor=D("1.25"))


def test_ruling_201_against_a_figure_of_zero_the_factor_asks_nothing():
    """An empty shelf, a new article: the first filling is not interrupted."""

    assert not rules.is_far_above(D("10000"), measure=D("0"), factor=D("3"))
    assert not rules.is_far_above(D("10000"), measure=D("0.000"), factor=D("1"))
    rules.ask_once_if_far_above(
        D("10000"), measure=D("0"), figures={"onShelf": D("0")}, factor=D("3"), confirmed_quantity=None
    )
    # The smallest figure above zero measures again.
    assert rules.is_far_above(D("10000"), measure=D("0.001"), factor=D("3"))


@pytest.mark.parametrize("measure", ["-2", "-0.001", "NaN", "Infinity"])
def test_a_measure_below_zero_or_not_a_number_is_a_programming_error(measure):
    for factor in (D("3"), None):
        with pytest.raises(ValueError, match="zero or above"):
            rules.is_far_above(D("500"), measure=D(measure), factor=factor)


def test_ruling_200_the_caller_names_its_own_figure_and_the_others_are_only_shown():
    """P5 is 3, four are ordered, ten lie on the shelf, the user types 13: a delivery measures
    against what is ordered and asks; a count measures against the shelf and does not."""

    figures = {"ordered": D("4"), "onShelf": D("10")}

    def ask(measure: Decimal) -> None:
        rules.ask_once_if_far_above(D("13"), measure=measure, figures=figures, factor=D("3"), confirmed_quantity=None)

    assert _reason(lambda: ask(figures["ordered"]), ConflictError) == "parts_quantity_far_above"
    ask(figures["onShelf"])


def test_check_198_a_quantity_far_above_is_asked_once_with_the_figures():
    figures = {"ordered": D("4"), "onShelf": D("10")}

    def ask(quantity: str, confirmed: str | None) -> None:
        rules.ask_once_if_far_above(
            D(quantity),
            measure=figures["onShelf"],
            figures=figures,
            factor=D("3"),
            confirmed_quantity=D(confirmed) if confirmed is not None else None,
        )

    with pytest.raises(ConflictError) as raised:
        ask("40", None)
    assert raised.value.details == {
        "reason": "parts_quantity_far_above",
        "field": "quantity",
        "quantity": "40",
        "measure": "10",
        "factor": "3",
        "figures": {"ordered": "4", "onShelf": "10"},
    }

    # Confirming this very quantity lets it through — once asked, not asked again.
    ask("40", "40")
    ask("40", "40.000")
    # A confirmation of another quantity confirms nothing: 400 typed after 40 was confirmed asks again.
    assert _reason(lambda: ask("400", "40"), ConflictError) == "parts_quantity_far_above"
    # Not far above: never asked.
    ask("30", None)


# --- levels: a minimum or a target (section 3.1, check 197) -----------------------------------


@pytest.mark.parametrize("level", [Decimal(0), Decimal(4), Decimal("2.5")])
def test_a_level_is_zero_or_above(level):
    assert rules.check_level(level, takes_decimals=True) == level


def test_a_level_below_zero_is_refused_with_its_own_reason():
    with pytest.raises(UnprocessableEntityError) as refused:
        rules.check_level(Decimal(-1), takes_decimals=True, field="minimum")
    assert refused.value.details == {"reason": "parts_level_below_zero", "field": "minimum"}


def test_a_level_keeps_the_quantitys_scale_and_whole_units():
    with pytest.raises(UnprocessableEntityError) as refused:
        rules.check_level(Decimal("1.5"), takes_decimals=False, field="target")
    assert refused.value.details["reason"] == "parts_quantity_not_whole"
    with pytest.raises(UnprocessableEntityError) as refused:
        rules.check_level(Decimal("1.2345"), takes_decimals=True, field="target")
    assert refused.value.details["reason"] == "parts_quantity_too_precise"
