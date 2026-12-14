"""KAN-962 (ADR-310 as amended): `vehicle.public.catalogue_variants_across_brands` - a spread of the
stored catalogue variants of one vehicle kind built in a given year, as ids and the months they were
built in, which the staging test Betrieb's seed names its sample cars by: one per model group (a
variant with a list price before one without, then by name), the brands taken in turn in name order,
and nothing of another kind. Built in a year: its production window covers part of that year, or,
where the catalogue states no window, its model years cover it; a variant stating neither is not
given (PR-5: PR-4 took the first variant by name whose model years had begun, and so gave a car
built in 1983 for a used car registered in 2022 and one built until 2020 for a new car)."""

import datetime as dt
import uuid
from decimal import Decimal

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


def _catalogue(db_session) -> dict[str, uuid.UUID]:
    ids: dict[str, uuid.UUID] = {}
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
                ids[name] = variant.id
    db_session.commit()
    return ids


def test_one_variant_per_model_group_built_that_year_the_brands_in_turn(db_session):
    ids = _catalogue(db_session)

    picks = catalogue_variants_across_brands(db_session, vehicle_kind="passenger_car", built_in=2019)

    # Aarwerk before Bergwerk (name order), then each brand's next group in turn. Velo T is built from
    # 09.2017 to 09.2020 (its window counts, not its model years); Omega only from 03.2020. Alpha 1
    # is the first Alpha built in 2019 by name; Beta states no years, Klassik and Gamma are not of
    # 2019, Transport and Kappa are not passenger cars.
    assert picks == [
        CatalogueVariantPick(ids["Velo T"], dt.date(2017, 9, 1), dt.date(2020, 9, 30)),
        CatalogueVariantPick(ids["Alpha 1"], dt.date(2016, 1, 1), dt.date(2019, 12, 31)),
    ]


def test_a_variant_with_a_list_price_comes_before_one_without(db_session):
    ids = _catalogue(db_session)

    picks = catalogue_variants_across_brands(db_session, vehicle_kind="passenger_car", built_in=2021)

    # Omega Plus, not Omega Basis, though «Basis» comes first by name: the seed prices a car from it.
    assert picks[0] == CatalogueVariantPick(ids["Omega Plus"], dt.date(2020, 3, 1), None)


def test_a_car_built_long_ago_or_no_longer_is_not_given_for_a_later_year(db_session):
    ids = _catalogue(db_session)

    picks = catalogue_variants_across_brands(db_session, vehicle_kind="passenger_car", built_in=2026)

    assert picks == [CatalogueVariantPick(ids["Omega Plus"], dt.date(2020, 3, 1), None)]
    assert ids["Klassik GL"] not in {pick.variant_id for pick in picks}, "built 1982 to 1983"
    assert ids["Velo T"] not in {pick.variant_id for pick in picks}, "built until 09.2020"
    old = catalogue_variants_across_brands(db_session, vehicle_kind="passenger_car", built_in=1983)
    assert old == [CatalogueVariantPick(ids["Klassik GL"], dt.date(1982, 1, 1), dt.date(1983, 12, 31))]


def test_a_car_whose_production_begins_later_is_not_given(db_session):
    ids = _catalogue(db_session)

    assert ids["Gamma Neu"] not in {
        pick.variant_id
        for pick in catalogue_variants_across_brands(db_session, vehicle_kind="passenger_car", built_in=2030)
    }
    later = catalogue_variants_across_brands(db_session, vehicle_kind="passenger_car", built_in=2031)
    assert ids["Gamma Neu"] in {pick.variant_id for pick in later}


def test_another_kind_is_asked_for_by_its_own_name(db_session):
    ids = _catalogue(db_session)

    picks = catalogue_variants_across_brands(db_session, vehicle_kind="light_commercial", built_in=2024)

    assert [pick.variant_id for pick in picks] == [ids["Transport"]]
    assert catalogue_variants_across_brands(db_session, vehicle_kind="motorcycle", built_in=2024) == []
