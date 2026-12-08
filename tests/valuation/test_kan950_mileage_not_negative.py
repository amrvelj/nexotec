"""KAN-950 — a valuation's mileage is whole kilometres from 0. `POST /v1/valuations`
took any `mileage`, a negative one included; the SPA refuses a minus in place
(`shared/MileageField`), and the API now refuses it too (422)."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.valuation.schemas.valuation import ValuationCreate


def test_a_negative_mileage_is_refused():
    with pytest.raises(ValidationError) as refused:
        ValuationCreate(vehicle_make="VW", vehicle_model="Golf", final_offer=Decimal("12000.00"), mileage=-5)
    assert refused.value.errors()[0]["loc"] == ("mileage",)


def test_zero_and_none_are_taken():
    assert (
        ValuationCreate(vehicle_make="VW", vehicle_model="Golf", final_offer=Decimal("12000.00"), mileage=0).mileage
        == 0
    )
    assert ValuationCreate(vehicle_make="VW", vehicle_model="Golf", final_offer=Decimal("12000.00")).mileage is None
