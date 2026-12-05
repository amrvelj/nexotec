"""KAN-976: a setting's decimals are counted from the digits as written.

`Decimal.normalize()` rounds to 28 significant digits before it strips
trailing zeros, so a value with a 29th significant digit lost its last
decimals before they were counted and passed. `decimal_places` counts on
the exact digit tuple; a zero has no decimals however it is written. The
labour rate's and the VAT rate's checks share it (their cases sit in
`test_kan806_labour_rates.py` and `test_kan844_vat_rate_bounds.py`).
"""

from decimal import Decimal

import pytest

from app.platform.organisation.services.decimal_places import decimal_places
from app.platform.organisation.services.setting_declarations import SettingValueError, validate_value
from tests import setting_store_support as s


@pytest.mark.parametrize(
    ("declaration", "value"),
    [
        (s.WAIT, Decimal("30.0000000000000000000000000001")),  # a whole number
        (s.FEE, Decimal("1.2500000000000000000000000001")),  # an amount: two decimals
    ],
)
def test_a_29th_significant_digit_is_counted_not_rounded_away(declaration, value):
    with pytest.raises(SettingValueError) as refused:
        validate_value(declaration, value)
    assert refused.value.reason == "setting_value_too_many_decimals"


@pytest.mark.parametrize("written", ["0E-10", "0.000", "-0.00000", "30.000000000000000000000000000000"])
def test_a_zero_or_trailing_zeros_count_as_no_decimals_however_written(written):
    assert validate_value(s.WAIT, Decimal(written)) == Decimal(written)


@pytest.mark.parametrize(
    ("written", "places"),
    [("1", 0), ("1.50", 1), ("1.25", 2), ("1E+3", 0), ("0E-10", 0), ("12.3400", 2),
     ("1.0000000000000000000000000001", 28)],
)
def test_decimal_places(written, places):
    assert decimal_places(Decimal(written)) == places
