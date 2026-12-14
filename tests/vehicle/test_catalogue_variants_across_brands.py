"""KAN-962 (ADR-310 as amended): `vehicle.public.catalogue_variants_across_brands` - a spread of the
stored catalogue variants of one vehicle kind built in every month of a span, as the ids of the
variant, its model group and its brand, which the staging test Betrieb's seed names its sample cars
by: one per model group (a variant with a list price before one without, then by name), the brands
taken in turn in name order, and nothing of another kind. Built through a span: its production
window began by the span's first month and lasts to its last at least, or, where the catalogue
states no window, its model years cover both years; a variant stating neither is not given (PR-5:
PR-4 took the first variant by name whose model years had begun, and so gave a car built in 1983 for
a used car registered in 2022 and one built until 2020 for a new car)."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest

from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.public import CatalogueVariantPick, catalogue_variants_across_brands

CATALOGUE = {
    # brand: {group: ((variant, kind, production from, production to, first model year, last model year, price))}
    "Bergwerk": {
        "Alpha": (
            ("Alpha 1", "passenger_car", None, None, 2016, 2019, None),
            ("Alpha 2", "passenger_car", None, None, 2018, 2022, None),
        ),
        "Beta": (("Beta", "passenger_car", None, None, None, None, Decimal("30000.00")),),
        "Gamma": (("Gamma Neu", "passenger_car", 203101, None, None, None, None),),
        "Klassik": (("Klassik GL", "passenger_car", 198201, 198312, None, None, Decimal("9000.00")),),
    },
    "Aarwerk": {
        "Omega": (
            ("Omega Basis", "passenger_car", 202003, None, 2020, None, None),
            ("Omega Plus", "passenger_car", 202003, None, 2020, None, Decimal("42000.00")),
        ),
        "Transport": (("Transport", "light_commercial", 202001, None, None, None, None),),
        "Velo": (("Velo T", "passenger_car", 201709, 202009, 2018, 2026, Decimal("80000.00")),),
    },
    "Cwerk": {"Kappa": (("Kappa", None, 202001, None, None, None, None),)},
}


@pytest.fixture()
def picks(db_session) -> dict[str, CatalogueVariantPick]:
    """The catalogue above in the test database; by variant name, the pick each variant would be."""

    found: dict[str, CatalogueVariantPick] = {}
    for brand_name, groups in CATALOGUE.items():
        brand = Brand(code=f"b-{uuid.uuid4().hex[:8]}", display_name=brand_name)
        db_session.add(brand)
        db_session.flush()
        for group_name, variants in groups.items():
            group = ModelGroup(brand_id=brand.id, name=group_name)
            db_session.add(group)
            db_session.flush()
            for name, kind, built_from, built_to, year_from, year_to, price in variants:
                variant = ModelVariant(
                    model_group_id=group.id,
                    name=name,
                    vehicle_kind=kind,
                    production_from=built_from,
                    production_to=built_to,
                    model_year_from=year_from,
                    model_year_to=year_to,
                    base_price=price,
                    base_price_year=2024 if price is not None else None,
                )
                db_session.add(variant)
                db_session.flush()
                found[name] = CatalogueVariantPick(variant.id, group.id, brand.id)
    db_session.commit()
    return found


def _spread(db_session, built_from: dt.date, built_until: dt.date | None = None, kind: str = "passenger_car"):
    return catalogue_variants_across_brands(
        db_session, vehicle_kind=kind, built_from=built_from, built_until=built_until or built_from
    )


def test_one_variant_per_model_group_built_in_that_month_the_brands_in_turn(db_session, picks):
    spread = _spread(db_session, dt.date(2019, 6, 15))

    # Aarwerk before Bergwerk (name order), then each brand's next group in turn. Velo T is built from
    # 09.2017 to 09.2020 (its window counts, not its model years); Omega only from 03.2020. Alpha 1
    # is the first Alpha built in 2019 by name; Beta states no years, Klassik and Gamma are not of
    # 2019, Transport and Kappa are not passenger cars.
    assert spread == [picks["Velo T"], picks["Alpha 1"]]
    assert spread[0].brand_id != spread[1].brand_id and spread[0].model_group_id != spread[1].model_group_id


def test_a_variant_with_a_list_price_comes_before_one_without(db_session, picks):
    spread = _spread(db_session, dt.date(2021, 5, 1))

    # Omega Plus, not Omega Basis, though «Basis» comes first by name: the seed prices a car from it.
    assert spread[0] == picks["Omega Plus"]


def test_a_car_still_built_is_one_whose_production_lasts_to_the_spans_last_month(db_session, picks):
    """A car the seed needs built from one day to another - a new car bought weeks ago and still in
    stock, a demonstration car - is one built by the first and still built in the last: Velo T, built
    until 09.2020, for a span ending in September 2020 but not for one ending in October; Alpha 1,
    of the model years 2016 to 2019, not for a span into 2020, where Alpha 2 is."""

    assert _spread(db_session, dt.date(2019, 6, 1), dt.date(2020, 9, 30)) == [picks["Velo T"], picks["Alpha 2"]]
    assert _spread(db_session, dt.date(2019, 6, 1), dt.date(2020, 10, 1)) == [picks["Alpha 2"]]


def test_a_car_built_long_ago_or_no_longer_is_not_given_for_a_later_day(db_session, picks):
    spread = _spread(db_session, dt.date(2026, 12, 14))

    assert spread == [picks["Omega Plus"]]
    assert picks["Klassik GL"] not in spread, "built 1982 to 1983"
    assert picks["Velo T"] not in spread, "built until 09.2020"
    assert _spread(db_session, dt.date(1983, 5, 1)) == [picks["Klassik GL"]]


def test_a_car_whose_production_begins_later_is_not_given(db_session, picks):
    assert picks["Gamma Neu"] not in _spread(db_session, dt.date(2030, 12, 31))
    assert picks["Gamma Neu"] in _spread(db_session, dt.date(2031, 1, 1))
    assert picks["Gamma Neu"] not in _spread(db_session, dt.date(2030, 12, 1), dt.date(2031, 2, 1)), (
        "not built by the span's first month"
    )


def test_another_kind_is_asked_for_by_its_own_name(db_session, picks):
    assert _spread(db_session, dt.date(2024, 1, 1), kind="light_commercial") == [picks["Transport"]]
    assert _spread(db_session, dt.date(2024, 1, 1), kind="motorcycle") == []


def test_a_span_that_ends_before_it_begins_is_refused(db_session):
    with pytest.raises(ValueError, match="after"):
        _spread(db_session, dt.date(2024, 2, 1), dt.date(2024, 1, 31))
