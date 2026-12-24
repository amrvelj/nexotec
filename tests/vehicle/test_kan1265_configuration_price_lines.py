"""KAN-1265 PR 9b (ADR-417; Anto, 24.12.2026, ruling t): the configuration read carries `priceLines`,
what a `build` configuration costs on top of its variant — by the one rule a host's snapshot
itemises (`configuration_host.price_lines`), so the car page's «Bestellte Konfiguration» and the
offer's factory options never disagree. Each selected option with a price that is not included,
then the exterior colour, interior colour and wheels surcharges that are not zero, credits
included; a `record` configuration has none.
"""

import uuid
from decimal import Decimal

from app.core.auth import AccessRole, create_access_token
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.models.configuration import ConfigurationMatchMethod, ConfigurationMode, ConfigurationSource
from app.vehicle.schemas.configuration import ConfigurationCreate, ConfigurationOptionInput
from app.vehicle.services import configuration as configuration_service
from app.vehicle.services import configuration_host
from tests.configuration_test_support import MANUAL_CODED, seed_manual_coded_lists


def _headers(tenant_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=uuid.uuid4(),
        roles=frozenset({AccessRole.SALES}), is_dealer_manager=False,
    )
    return {"Authorization": f"Bearer {token}"}


def _variant(db_session) -> ModelVariant:
    brand = Brand(code=f"b-{uuid.uuid4().hex[:6]}", display_name="Volkswagen")
    db_session.add(brand)
    db_session.flush()
    group = ModelGroup(brand_id=brand.id, name="ID.4")
    db_session.add(group)
    db_session.flush()
    variant = ModelVariant(
        model_group_id=group.id, name="Pro", model_year_from=2025, vehicle_kind="passenger_car",
        base_price=Decimal("52900.00"), base_price_year=2025,
    )
    db_session.add(variant)
    db_session.commit()
    return variant


def _built(db_session, tenant_id: uuid.UUID):
    config = configuration_service.create_configuration(
        db_session, tenant_id=tenant_id, actor_id=uuid.uuid4(),
        data=ConfigurationCreate(
            source=ConfigurationSource.PROVIDER, mode=ConfigurationMode.BUILD,
            match_method=ConfigurationMatchMethod.CATALOGUE_BROWSE, catalogue_variant_id=_variant(db_session).id,
            exterior_colour="Kings Red Metallic", exterior_colour_surcharge=Decimal("890.00"),
            interior_colour="Stoff Schwarz", interior_colour_surcharge=Decimal("0.00"),
            wheels="20 Zoll Alu", wheels_surcharge=Decimal("-300.00"),
        ),
    )
    db_session.commit()
    return configuration_service.replace_options(
        db_session, configuration=config, actor_id=uuid.uuid4(),
        options=[
            ConfigurationOptionInput(description="Wärmepumpe", option_code="HP1", price=Decimal("1450.00")),
            ConfigurationOptionInput(description="Abgewählt", option_code="XX9", price=Decimal("500.00"), selected=False),
            ConfigurationOptionInput(description="Serienmässig", option_code="SR0", price=Decimal(0), is_included=True),
            ConfigurationOptionInput(description="Ohne Preis", option_code="NP1"),
        ],
    )


def test_a_built_configuration_reads_the_lines_its_host_snapshot_itemises(client, db_session):
    tenant_id = uuid.uuid4()
    config = _built(db_session, tenant_id)

    response = client.get(f"/v1/configurations/{config.id}", headers=_headers(tenant_id))

    assert response.status_code == 200, response.text
    lines = response.json()["priceLines"]
    assert [(line["kind"], line["label"], line["price"]) for line in lines] == [
        ("option", "Wärmepumpe", "1450.00"),
        ("exterior_colour", "Kings Red Metallic", "890.00"),
        ("wheels", "20 Zoll Alu", "-300.00"),
    ]
    assert lines[0]["code"] == "HP1"
    # One rule: the read says what the host's view of the same configuration says.
    host = configuration_host.get_configuration_for_host(db_session, tenant_id=tenant_id, configuration_id=config.id)
    assert [(line.kind, line.label, line.price) for line in host.price_lines] == [
        (line["kind"], line["label"], Decimal(line["price"])) for line in lines
    ]


def test_a_recorded_configuration_reads_no_lines(client, db_session):
    tenant_id = uuid.uuid4()
    seed_manual_coded_lists(db_session)
    config = configuration_service.create_configuration(
        db_session, tenant_id=tenant_id, actor_id=uuid.uuid4(),
        data=ConfigurationCreate(
            source=ConfigurationSource.MANUAL, mode=ConfigurationMode.RECORD, **MANUAL_CODED,
            match_method=ConfigurationMatchMethod.KONTROLLSCHILD,
            brand_display_name="Subaru", model_group_name="Justy", variant_name="G3X",
            exterior_colour="Blau", exterior_colour_surcharge=Decimal("700.00"),
        ),
    )
    db_session.commit()

    response = client.get(f"/v1/configurations/{config.id}", headers=_headers(tenant_id))

    assert response.status_code == 200, response.text
    assert response.json()["priceLines"] == []
