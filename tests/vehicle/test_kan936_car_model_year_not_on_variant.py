"""KAN-936 — a Vehicle Build row's `modelyear` is the registered car's, never
the global catalogue variant's (ADR-075).

Before, `parse_built_vehicle` handed the row's model year to the variant's
master data, and the fill-if-NULL sync stored the first car's year on the
shared `vehicle_model_variant` row: the next car resolved to that variant
showed it, from any dealer. On Postgres.
"""

from app.integration.adapters.identapi_parse import parse_built_vehicle, parse_variant
from app.vehicle.services.catalogue_sync import upsert_model_variant
from tests.identapi_fixtures import built_vehicle, catalog_variant


def test_a_built_row_carries_the_year_as_the_cars_not_the_variants():
    built = parse_built_vehicle(built_vehicle(modelyear="2020"))

    assert built.model_year == 2020
    assert built.variant is not None
    assert built.variant.model_year is None


def test_a_catalogue_row_keeps_a_year_of_its_own():
    assert parse_variant(catalog_variant(modelyear=2023)).model_year == 2023


def test_a_second_car_of_the_variant_does_not_inherit_the_first_cars_year(db_session):
    first = parse_built_vehicle(built_vehicle(modelyear="2020", vin="TESTVIN0000000936"))
    second = parse_built_vehicle(built_vehicle(modelyear="2024", vin="TESTVIN0000000937"))

    variant = upsert_model_variant(db_session, provider_code="auto_i_dat", master=first.variant)
    db_session.commit()
    assert variant.model_year is None

    again = upsert_model_variant(db_session, provider_code="auto_i_dat", master=second.variant)
    db_session.commit()
    assert again.id == variant.id
    assert again.model_year is None
