"""KAN-963: the one rule for every field (slice 2, section 3.1; decisions 189 and 210;
checks 107 and 198 at the level of the rule — no booking exists before KAN-964)."""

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


@pytest.mark.parametrize("quantity", ["0", "0.000", "-1", "-0.5", "NaN", "Infinity"])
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


def test_a_refusal_names_the_field_it_judged():
    with pytest.raises(UnprocessableEntityError) as raised:
        rules.check_quantity(D("0"), takes_decimals=True, field="minimum")
    assert raised.value.details == {"reason": "parts_quantity_not_above_zero", "field": "minimum"}


# --- price ---------------------------------------------------------------------------------------


def test_no_price_is_below_zero_and_zero_is_a_price():
    assert rules.check_price(D("0")) == D("0")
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


def test_without_p5_nothing_is_far_above():
    assert not rules.is_far_above(D("100000"), figures={"ordered": D("1")}, factor=None)
    rules.ask_once_if_far_above(D("100000"), figures={"ordered": D("1")}, factor=None, confirmed_quantity=None)


def test_far_above_is_measured_against_the_largest_figure():
    figures = {"ordered": D("4"), "needed": D("2"), "onShelf": D("10")}
    assert not rules.is_far_above(D("30"), figures=figures, factor=D("3"))
    assert rules.is_far_above(D("30.001"), figures=figures, factor=D("3"))
    # Figures of zero or below measure nothing: there is nothing to be far above.
    assert not rules.is_far_above(D("500"), figures={"ordered": D("0"), "onShelf": D("-2")}, factor=D("3"))
    assert not rules.is_far_above(D("500"), figures={}, factor=D("3"))


def test_check_198_a_quantity_far_above_is_asked_once_with_the_figures():
    figures = {"ordered": D("4"), "onShelf": D("10")}

    with pytest.raises(ConflictError) as raised:
        rules.ask_once_if_far_above(D("40"), figures=figures, factor=D("3"), confirmed_quantity=None)
    assert raised.value.details == {
        "reason": "parts_quantity_far_above",
        "field": "quantity",
        "quantity": "40",
        "factor": "3",
        "figures": {"ordered": "4", "onShelf": "10"},
    }

    # Confirming this very quantity lets it through — once asked, not asked again.
    rules.ask_once_if_far_above(D("40"), figures=figures, factor=D("3"), confirmed_quantity=D("40"))
    rules.ask_once_if_far_above(D("40"), figures=figures, factor=D("3"), confirmed_quantity=D("40.000"))
    # A confirmation of another quantity confirms nothing: 400 typed after 40 was confirmed asks again.
    assert (
        _reason(
            lambda: rules.ask_once_if_far_above(D("400"), figures=figures, factor=D("3"), confirmed_quantity=D("40")),
            ConflictError,
        )
        == "parts_quantity_far_above"
    )
