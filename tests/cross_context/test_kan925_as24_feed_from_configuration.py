"""KAN-925 — the AutoScout24 file names the car its configuration names:
make, model and designation whole (never a split label), the vehicle type
from the configuration's kind, the dealer's three public texts — never the
dealers-only remark — and a motorcycle refused until MotoScout24 is
connected (Anto, 2026-12-03). Stock's feed through the real adapter, an FTP
fake the only stand-in; invented values only."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.errors import ConflictError
from app.integration.adapters.autoscout24 import AutoScout24Adapter
from app.integration.services import gateway
from app.inventory.models.stock_item import StockItemCondition
from app.inventory.models.stock_item_publishing import (
    MarketplaceChannel,
    PublishingState,
    StockItemPublishing,
    TransmissionStatus,
)
from app.inventory.schemas.stock_item import StockItemCreate, StockItemUpdate
from app.inventory.services import marketplace_transmission
from app.inventory.services.pipeline import promote_to_vehicle_mdm
from app.inventory.services.publishing import (
    add_media,
    get_or_create_publishing,
    marketplace_blocking_conditions,
    publish,
)
from app.inventory.services.stock_item import create_stock_item, update_stock_item
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.models.vehicle_mdm import VehicleMdm
from tests.configuration_test_support import listing_configuration_id
from tests.inventory.test_inventory_marketplace_transmission import _make_connection, _make_provider

_AS24 = MarketplaceChannel.AUTOSCOUT24


class _Ftp:
    def __init__(self) -> None:
        self.files: list[tuple[str, bytes]] = []

    def storbinary(self, cmd: str, fp) -> str:
        self.files.append((cmd, fp.read()))
        return "226"

    def quit(self) -> str:
        return "221"


@pytest.fixture
def ftp(monkeypatch) -> _Ftp:
    fake = _Ftp()
    monkeypatch.setattr(
        gateway, "_ADAPTER_FACTORIES",
        {
            **gateway._ADAPTER_FACTORIES,
            "autoscout24": lambda db, connection, actor_id, purpose: AutoScout24Adapter(
                db=db, connection=connection, ftp_client_factory=lambda: fake, actor_id=actor_id, purpose=purpose
            ),
        },
    )
    return fake


def _item(db, tenant_id, *, vin: str, configuration_id: uuid.UUID | None, label: str = "Fahrzeug"):
    item = create_stock_item(
        db, tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label=label, condition=StockItemCondition.USED, configuration_id=configuration_id),
        actor_id=uuid.uuid4(),
    )
    item = promote_to_vehicle_mdm(db, item=item, vin=vin)
    item = update_stock_item(
        db, item=item,
        data=StockItemUpdate(
            effective_price=Decimal("31900.00"), exterior_colour="Rosso Etna",
            odometer_km=18000, first_registration_date=dt.date(2023, 5, 1),
            # A configured car's body is its configuration's (KAN-1310); a car without one has its own text.
            **({} if configuration_id else {"body_style": "Limousine"}),
        ),
        actor_id=uuid.uuid4(),
    )
    add_media(db, item=item, url="https://example.com/a.jpg", actor_id=None)
    return item


def _texts(db, item, **texts) -> None:
    row = get_or_create_publishing(db, item, _AS24)
    for name, value in texts.items():
        setattr(row, name, value)
    db.commit()


def _feed(db, tenant_id, ftp: _Ftp) -> list[dict[str, str]]:
    marketplace_transmission.assemble_and_transmit(db, tenant_id=tenant_id, channel=_AS24)
    assert len(ftp.files) == 1
    header, *rows = ftp.files[-1][1].decode("utf-8").split("\r\n")[:-1]
    names = header.split(";")[:-1]
    return [dict(zip(names, row.split(";")[:-1], strict=True)) for row in rows]


def test_the_file_names_the_configurations_car_whole_with_its_kind_and_the_public_texts(db_session, ftp):
    tenant_id = uuid.uuid4()
    _make_connection(db_session, _make_provider(db_session), tenant_id=tenant_id)
    alfa = _item(
        db_session, tenant_id, vin="ZARFANBN0P7000925",
        configuration_id=listing_configuration_id(
            db_session, tenant_id, brand="Alfa Romeo", model="Giulia", variant="2.0 Veloce Q4"
        ),
    )
    van = _item(
        db_session, tenant_id, vin="WV1ZZZ7HZPH000925",
        configuration_id=listing_configuration_id(
            db_session, tenant_id, brand="Volkswagen", model="Transporter", variant="Kastenwagen 2.0 TDI",
            vehicle_kind="light_commercial",
        ),
    )
    _texts(
        db_session, alfa,
        zusatztitel="Erstbesitz; Service neu",
        bemerkungen="Gepflegt.\nNichtraucher.",
        zustandsbeschreibung="Steinschlag Frontscheibe.",
        haendlerbemerkungen="Nur intern: Einkauf zu teuer.",
    )
    for item in (alfa, van):
        publish(db_session, item=item, channel=_AS24, actor_id=uuid.uuid4())

    rows = {row["FahrzeugNr"]: row for row in _feed(db_session, tenant_id, ftp)}

    assert {k: rows[str(alfa.id)][k] for k in ("VehicleType", "Marke", "Typ", "ModellBez")} == {
        "VehicleType": "10", "Marke": "Alfa Romeo", "Typ": "Giulia", "ModellBez": "2.0 Veloce Q4",
    }
    # KAN-1310: the configuration's body, a code, as AutoScout24's German word.
    assert (alfa.body_style, rows[str(alfa.id)]["Aufbau"]) == ("sedan", "Limousine")
    assert rows[str(alfa.id)]["Zusatztitel"] == "Erstbesitz, Service neu"
    assert rows[str(alfa.id)]["Bemerkungen"] == "Gepflegt. Nichtraucher."
    assert rows[str(alfa.id)]["Zustandsbeschreibung"] == "Steinschlag Frontscheibe."
    assert b"Nur intern" not in ftp.files[-1][1]
    assert {k: rows[str(van.id)][k] for k in ("VehicleType", "Marke", "Typ", "ModellBez")} == {
        "VehicleType": "20", "Marke": "Volkswagen", "Typ": "Transporter", "ModellBez": "Kastenwagen 2.0 TDI",
    }
    for item in (alfa, van):
        assert get_or_create_publishing(db_session, item, _AS24).transmission_status == TransmissionStatus.TRANSMITTED


def _catalogue_variant(
    db, *, brand_name: str = "Land Rover", model: str = "Defender", name: str = "110 D250 SE",
    kind: str = "passenger_car",
) -> uuid.UUID:
    brand = Brand(code=f"b-{uuid.uuid4().hex[:6]}", display_name=brand_name)
    db.add(brand)
    db.flush()
    group = ModelGroup(brand_id=brand.id, name=model)
    db.add(group)
    db.flush()
    variant = ModelVariant(
        model_group_id=group.id, name=name, model_year_from=2022, vehicle_kind=kind, fuel_type="diesel", ps=249,
    )
    db.add(variant)
    db.commit()
    return variant.id


def test_a_car_without_a_configuration_is_named_by_its_vehicle_record_never_by_its_label(db_session, ftp):
    tenant_id = uuid.uuid4()
    _make_connection(db_session, _make_provider(db_session), tenant_id=tenant_id)
    item = _item(db_session, tenant_id, vin="SALEA7AW5N2000925", configuration_id=None, label="Land Rover Defender 110")
    vehicle = db_session.get(VehicleMdm, item.vehicle_id)
    vehicle.catalogue_variant_id = _catalogue_variant(db_session)
    db_session.commit()
    publish(db_session, item=item, channel=_AS24, actor_id=uuid.uuid4())

    (row,) = _feed(db_session, tenant_id, ftp)

    assert (row["Marke"], row["Typ"], row["ModellBez"], row["VehicleType"]) == (
        "Land Rover", "Defender", "110 D250 SE", "10",
    )


def test_a_car_naming_no_make_or_model_is_blocked_by_field_on_every_marketplace(db_session):
    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id, vin="WF0XXXGCDX0000925", configuration_id=None, label="Ford Focus")

    for channel in MarketplaceChannel:
        fields = {c.field for c in marketplace_blocking_conditions(db_session, item, channel)}
        assert {"Marke", "Typ"} <= fields
    with pytest.raises(ConflictError) as exc:
        publish(db_session, item=item, channel=_AS24, actor_id=uuid.uuid4())
    assert {"Marke", "Typ"} <= {c["field"] for c in exc.value.details["blockingConditions"]}


def test_a_listing_published_before_the_rule_with_no_make_refuses_the_feed_naming_marke(db_session, ftp):
    tenant_id = uuid.uuid4()
    _make_connection(db_session, _make_provider(db_session), tenant_id=tenant_id)
    named = _item(db_session, tenant_id, vin="ZARFANBN0P7000926", configuration_id=listing_configuration_id(db_session, tenant_id))
    unnamed = _item(db_session, tenant_id, vin="WF0XXXGCDX0000926", configuration_id=None, label="Ford Focus")
    publish(db_session, item=named, channel=_AS24, actor_id=uuid.uuid4())
    # Published while the label split still named it.
    row = get_or_create_publishing(db_session, unnamed, _AS24)
    row.state = PublishingState.PUBLISHED
    db_session.commit()

    marketplace_transmission.assemble_and_transmit(db_session, tenant_id=tenant_id, channel=_AS24)

    assert ftp.files == []  # never a truncated feed
    refused = get_or_create_publishing(db_session, unnamed, _AS24)
    assert refused.transmission_status == TransmissionStatus.FAILED
    assert refused.last_transmission_error.startswith("Marke:")


def test_a_motorcycle_is_blocked_on_autoscout24_and_refused_in_the_feed(db_session, ftp):
    tenant_id = uuid.uuid4()
    _make_connection(db_session, _make_provider(db_session), tenant_id=tenant_id)
    moto = _item(
        db_session, tenant_id, vin="ZDMH400AAPB000925",
        configuration_id=listing_configuration_id(
            db_session, tenant_id, brand="Ducati", model="Monster", variant="937 Plus", vehicle_kind="motorcycle"
        ),
    )

    assert "VehicleType" in {c.field for c in marketplace_blocking_conditions(db_session, moto, _AS24)}
    with pytest.raises(ConflictError) as exc:
        publish(db_session, item=moto, channel=_AS24, actor_id=uuid.uuid4())
    assert [c["field"] for c in exc.value.details["blockingConditions"]] == ["VehicleType"]

    # A motorcycle already published (its configuration changed since) never goes out.
    row = get_or_create_publishing(db_session, moto, _AS24)
    row.state = PublishingState.PUBLISHED
    db_session.commit()
    marketplace_transmission.assemble_and_transmit(db_session, tenant_id=tenant_id, channel=_AS24)
    assert ftp.files == []
    refused = db_session.scalar(select(StockItemPublishing).where(StockItemPublishing.stock_item_id == moto.id))
    assert refused.transmission_status == TransmissionStatus.FAILED
    assert refused.last_transmission_error.startswith("VehicleType:")


def test_the_publishing_read_names_the_channels_own_conditions(client, db_session):
    from app.core.auth import AccessRole, create_access_token

    tenant_id = uuid.uuid4()
    moto = _item(
        db_session, tenant_id, vin="ZDMH400AAPB000927",
        configuration_id=listing_configuration_id(
            db_session, tenant_id, brand="Ducati", model="Monster", vehicle_kind="motorcycle"
        ),
    )
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=uuid.uuid4(),
        roles=frozenset({AccessRole.INVENTORY}), is_dealer_manager=False,
    )
    headers = {"Authorization": f"Bearer {token}"}

    def fields(channel: str) -> list[str]:
        response = client.get(f"/v1/inventory/stock-items/{moto.id}/publishing/{channel}", headers=headers)
        assert response.status_code == 200, response.text
        return [c["field"] for c in response.json()["blockingConditions"]]

    assert fields("autoscout24") == ["VehicleType"]


def _match(db, item, variant_id: uuid.UUID) -> None:
    vehicle = db.get(VehicleMdm, item.vehicle_id)
    vehicle.catalogue_variant_id = variant_id
    db.commit()


def test_a_motorcycle_without_a_configuration_is_known_by_its_vehicle_records_catalogue_kind(db_session, ftp):
    tenant_id = uuid.uuid4()
    _make_connection(db_session, _make_provider(db_session), tenant_id=tenant_id)
    moto = _item(db_session, tenant_id, vin="ZDMH400AAPB000928", configuration_id=None, label="Ducati Monster")
    _match(db_session, moto, _catalogue_variant(
        db_session, brand_name="Ducati", model="Monster", name="937 Plus", kind="motorcycle"
    ))

    assert [c.field for c in marketplace_blocking_conditions(db_session, moto, _AS24)] == ["VehicleType"]
    row = get_or_create_publishing(db_session, moto, _AS24)
    row.state = PublishingState.PUBLISHED
    db_session.commit()
    marketplace_transmission.assemble_and_transmit(db_session, tenant_id=tenant_id, channel=_AS24)
    assert ftp.files == []
    assert get_or_create_publishing(db_session, moto, _AS24).last_transmission_error.startswith("VehicleType:")


def test_a_configuration_naming_no_kind_takes_the_vehicle_records_kind(db_session):
    from app.vehicle.models.configuration import VehicleConfiguration

    tenant_id = uuid.uuid4()
    config_id = listing_configuration_id(db_session, tenant_id, brand="Ducati", model="Monster")
    config = db_session.get(VehicleConfiguration, config_id)
    config.vehicle_kind = None  # an older configuration, before the five coded fields were required
    db_session.commit()
    moto = _item(db_session, tenant_id, vin="ZDMH400AAPB000929", configuration_id=config_id)
    _match(db_session, moto, _catalogue_variant(
        db_session, brand_name="Ducati", model="Monster", name="937", kind="motorcycle"
    ))

    assert [c.field for c in marketplace_blocking_conditions(db_session, moto, _AS24)] == ["VehicleType"]
