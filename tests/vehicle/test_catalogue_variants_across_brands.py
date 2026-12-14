"""KAN-962 PR-4 (ADR-310 as amended): `vehicle.public.catalogue_variants_across_brands` - a spread of
the stored catalogue variants of one vehicle kind as ids and model years, which the staging test
Betrieb's seed names its sample cars by: one per model group (its first variant by name), the brands
taken in turn in name order, none whose model years have not begun, and nothing of another kind."""

import uuid

from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.public import CatalogueVariantPick, catalogue_variants_across_brands

CATALOGUE = {
    # brand: {group: ((variant, kind, first model year, last model year), ...)}
    "Bergwerk": {
        "Alpha": (("Alpha 2", "passenger_car", 2018, 2022), ("Alpha 1", "passenger_car", 2016, 2019)),
        "Beta": (("Beta", "passenger_car", None, None),),
        "Gamma": (("Gamma Neu", "passenger_car", 2031, None),),
    },
    "Aarwerk": {
        "Omega": (("Omega", "passenger_car", 2020, None),),
        "Transport": (("Transport", "light_commercial", 2020, None),),
    },
    "Cwerk": {"Kappa": (("Kappa", None, 2020, None),)},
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
            for name, kind, year_from, year_to in variants:
                variant = ModelVariant(
                    model_group_id=group.id,
                    name=name,
                    vehicle_kind=kind,
                    model_year_from=year_from,
                    model_year_to=year_to,
                )
                db_session.add(variant)
                db_session.flush()
                ids[name] = variant.id
    db_session.commit()
    return ids


def test_one_variant_per_model_group_the_brands_in_turn(db_session):
    ids = _catalogue(db_session)

    picks = catalogue_variants_across_brands(db_session, vehicle_kind="passenger_car", begun_by_year=2030)

    # Aarwerk before Bergwerk (name order); its one passenger group, then Bergwerk's second group in turn.
    assert picks == [
        CatalogueVariantPick(ids["Omega"], 2020, None),
        CatalogueVariantPick(ids["Alpha 1"], 2016, 2019),
        CatalogueVariantPick(ids["Beta"], None, None),
    ]


def test_a_variant_whose_model_years_begin_later_is_not_given(db_session):
    ids = _catalogue(db_session)

    picks = catalogue_variants_across_brands(db_session, vehicle_kind="passenger_car", begun_by_year=2031)

    assert ids["Gamma Neu"] in {pick.variant_id for pick in picks}
    early = catalogue_variants_across_brands(db_session, vehicle_kind="passenger_car", begun_by_year=2017)
    assert [pick.variant_id for pick in early] == [ids["Alpha 1"], ids["Beta"]]


def test_another_kind_is_asked_for_by_its_own_name(db_session):
    ids = _catalogue(db_session)

    picks = catalogue_variants_across_brands(db_session, vehicle_kind="light_commercial", begun_by_year=2030)

    assert [pick.variant_id for pick in picks] == [ids["Transport"]]
    assert catalogue_variants_across_brands(db_session, vehicle_kind="motorcycle", begun_by_year=2030) == []
