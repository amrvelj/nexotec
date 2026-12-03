"""KAN-925 — `vehicle.public.get_configuration_listing_facts`: what Stock's
marketplace feed names about a configured car (make, model, variant, vehicle
kind, model year, the selected options' equipment features), read only in
the Betrieb the host row names, batched."""

import uuid

from sqlalchemy import event

from app.vehicle.models.configuration import (
    VehicleConfiguration,
    VehicleConfigurationOption,
    VehicleConfigurationOptionFeature,
)
from app.vehicle.public import (
    ConfigurationListingFacts,
    VehicleListingFacts,
    get_configuration_listing_facts,
    get_vehicle_listing_facts,
)
from tests.configuration_test_support import listing_configuration_id


def _option(db, config_id, tenant_id, *, selected: bool, codes: tuple[str, ...], sequence: int) -> None:
    option = VehicleConfigurationOption(
        tenant_id=tenant_id, configuration_id=config_id, sequence=sequence, description=f"Option {sequence}",
        selected=selected,
    )
    option.equipment_feature_links = [
        VehicleConfigurationOptionFeature(tenant_id=tenant_id, feature_value_code=code) for code in codes
    ]
    db.add(option)
    db.commit()


def test_the_facts_name_the_car_its_kind_its_year_and_the_selected_options_features(db_session):
    tenant_id = uuid.uuid4()
    config_id = listing_configuration_id(
        db_session, tenant_id, brand="Alfa Romeo", model="Giulia", variant="2.0 Veloce Q4",
        vehicle_kind="passenger_car", model_year=2024,
    )
    _option(db_session, config_id, tenant_id, selected=True, codes=("navigation", "leather_seats"), sequence=1)
    _option(db_session, config_id, tenant_id, selected=True, codes=("navigation", "sunroof"), sequence=2)
    _option(db_session, config_id, tenant_id, selected=False, codes=("cruise_control",), sequence=3)

    facts = get_configuration_listing_facts(db_session, {config_id: tenant_id})

    assert facts == {
        config_id: ConfigurationListingFacts(
            tenant_id=tenant_id, brand="Alfa Romeo", model="Giulia", variant="2.0 Veloce Q4",
            vehicle_kind="passenger_car", model_year=2024,
            equipment_features=("leather_seats", "navigation", "sunroof"),
        )
    }


def test_another_betriebs_configuration_and_an_unknown_id_are_absent(db_session):
    mine, theirs = uuid.uuid4(), uuid.uuid4()
    own = listing_configuration_id(db_session, mine)
    foreign = listing_configuration_id(db_session, theirs, brand="Land Rover", model="Defender")

    facts = get_configuration_listing_facts(db_session, {own: mine, foreign: mine, uuid.uuid4(): mine})

    assert set(facts) == {own}
    assert facts[own].brand == "Škoda"
    assert get_configuration_listing_facts(db_session, {}) == {}


def test_one_read_per_level_however_many_cars(db_session, engine):
    tenant_id = uuid.uuid4()
    ids = {listing_configuration_id(db_session, tenant_id, model=f"Modell {n}"): tenant_id for n in range(5)}
    for n, config_id in enumerate(ids):
        _option(db_session, config_id, tenant_id, selected=True, codes=("navigation",), sequence=n)
    db_session.expire_all()

    statements: list[str] = []

    def count(conn, cursor, statement, *args):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    try:
        facts = get_configuration_listing_facts(db_session, ids)
    finally:
        event.remove(engine, "before_cursor_execute", count)

    assert len(facts) == 5 and all(f.equipment_features == ("navigation",) for f in facts.values())
    # configurations, their options, the options' features
    assert len(statements) == 3


def test_reading_the_facts_writes_nothing(db_session):
    tenant_id = uuid.uuid4()
    config_id = listing_configuration_id(db_session, tenant_id)
    before = db_session.get(VehicleConfiguration, config_id).version

    get_configuration_listing_facts(db_session, {config_id: tenant_id})

    assert not db_session.dirty and not db_session.new
    db_session.expire_all()
    assert db_session.get(VehicleConfiguration, config_id).version == before


def test_a_vehicle_records_listing_facts_are_its_catalogue_matchs_including_the_kind(db_session):
    from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
    from app.vehicle.public import create_or_get_vehicle_mdm

    brand = Brand(code=f"b-{uuid.uuid4().hex[:6]}", display_name="Ducati")
    db_session.add(brand)
    db_session.flush()
    group = ModelGroup(brand_id=brand.id, name="Monster")
    db_session.add(group)
    db_session.flush()
    variant = ModelVariant(model_group_id=group.id, name="937 Plus", model_year_from=2023, vehicle_kind="motorcycle")
    db_session.add(variant)
    db_session.commit()
    matched, _ = create_or_get_vehicle_mdm(db_session, vin="ZDMH400AAPB000930", catalogue_variant_id=variant.id)
    bare, _ = create_or_get_vehicle_mdm(db_session, vin="ZDMH400AAPB000931")

    facts = get_vehicle_listing_facts(db_session, [matched.id, bare.id, uuid.uuid4()])

    assert facts == {
        matched.id: VehicleListingFacts(make="Ducati", model="Monster", trim="937 Plus", vehicle_kind="motorcycle"),
        bare.id: VehicleListingFacts(make=None, model=None, trim=None, vehicle_kind=None),
    }
