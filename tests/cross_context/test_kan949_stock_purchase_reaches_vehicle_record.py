"""KAN-949 — a bought stock car's vehicle record shows what Stock knew of it.

E2E 2026-12-03: stock S-000004 (Kia ProCeed, 48'500 km, first registration
02.09.2020, a full configuration) was bought; its record F-000004 showed no make or
model, «In diesem Betrieb gibt es keine Konfiguration dieses Fahrzeugs» (`GET
/v1/vehicle-mdm/{id}/configuration` 404), no mileage and «Erstzulassung: Nicht
gesetzt». Root cause: the purchase booking resolves the record by VIN alone, and
nothing carried the configuration's variant, first registration and link, or the
item's mileage, to it. Since KAN-949 Vehicle's consumer of Stock's
`inventory.pipeline_vehicle.vin_assigned` does (`vehicle.record_on_stock_purchase`).

Through the HTTP booking and the transport + consumer harness, as the worker runs it;
on Postgres. Independent of staging.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import func, select

from app.core.audit_model import AuditEvent
from app.core.outbox_model import OutboxMessage
from app.core.outbox_transport import InProcessTransport
from app.vehicle.consumers import handle_stock_purchase_message
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.vehicle_history import VehicleOdometerReading
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services.stock_purchase_record import CONSUMER_NAME, EVENT_TYPE
from tests.inventory.test_inventory_purchase_configuration_vin import _configuration, _pipeline_item, _tenant_of
from tests.inventory.test_inventory_purchase_promotes import _auth, _purchase, _token
from tests.sales.test_sales_manual_configuration_link import _session_factory

VIN = "KNAF4813ALL949001"


def _variant(db) -> ModelVariant:
    brand = Brand(code=f"b-{uuid.uuid4().hex[:6]}", display_name="Kia")
    db.add(brand)
    db.flush()
    group = ModelGroup(brand_id=brand.id, name="ProCeed")
    db.add(group)
    db.flush()
    variant = ModelVariant(
        model_group_id=group.id,
        name="1.6 T-GDi GT",
        model_year_from=2020,
        vehicle_kind="passenger_car",
        fuel_type="petrol",
        ps=204,
        base_price=Decimal("42900.00"),
    )
    db.add(variant)
    db.commit()
    return variant


def _configured_stock_car(client, db_session, token: str, *, vin: str | None) -> dict:
    variant = _variant(db_session)
    configuration_id = _configuration(db_session, token, vin=vin)
    configuration = db_session.get(VehicleConfiguration, uuid.UUID(configuration_id))
    configuration.catalogue_variant_id = variant.id
    configuration.first_registration_date = dt.date(2020, 9, 2)
    configuration.mileage_km = 48500
    db_session.commit()
    return _pipeline_item(client, token, configuration_id)


def _deliver_vin_assigned(engine, db_session, stock_item_id: str) -> OutboxMessage:
    db_session.expire_all()
    message = db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == "inventory.pipeline_vehicle.vin_assigned",
            OutboxMessage.aggregate_id == uuid.UUID(stock_item_id),
        )
    ).one()
    transport = InProcessTransport(_session_factory(engine))
    transport.register(EVENT_TYPE, consumer_name=CONSUMER_NAME, handler=handle_stock_purchase_message)
    transport.deliver(message)
    return message


def test_the_bought_cars_record_shows_make_model_configuration_mileage_and_first_registration(
    client, db_session, engine
):
    token = _token(client)
    item = _configured_stock_car(client, db_session, token, vin=None)
    # The km read at the take-over (required since KAN-1265 PR 12b): the configuration's, as the car stands.
    bought = _purchase(client, token, item, vin=VIN, odometerKm=48500)
    assert bought.status_code == 200, bought.text
    vehicle_id = bought.json()["vehicleId"]
    assert vehicle_id is not None

    # Before the fact is consumed: the record knows nothing of the car (the bug).
    assert client.get(f"/v1/vehicle-mdm/{vehicle_id}/configuration", headers=_auth(token)).status_code == 404

    _deliver_vin_assigned(engine, db_session, item["id"])

    configuration = client.get(f"/v1/vehicle-mdm/{vehicle_id}/configuration", headers=_auth(token))
    assert configuration.status_code == 200, configuration.text
    assert configuration.json()["vin"] == VIN

    detail = client.get(f"/v1/vehicle-mdm/{vehicle_id}", headers=_auth(token))
    assert detail.status_code == 200, detail.text
    assert detail.json()["firstRegistrationDate"] == "2020-09-02"
    assert detail.json()["catalogueVariantId"] is not None
    assert detail.json()["catalogueMatchStatus"] == "matched"

    db_session.expire_all()
    record = db_session.get(VehicleMdm, uuid.UUID(vehicle_id))
    assert (record.make, record.model) == ("Kia", "ProCeed")

    readings = client.get(f"/v1/vehicle-mdm/{vehicle_id}/odometer-readings", headers=_auth(token))
    assert readings.status_code == 200, readings.text
    assert [(r["value"], r["source"]) for r in readings.json()] == [(48500, "stock_purchase")]

    # The record's change is a fact (ADR-119) and audited.
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(OutboxMessage)
            .where(
                OutboxMessage.event_type == "vehicle.vehicle_mdm.summary_changed",
                OutboxMessage.aggregate_id == uuid.UUID(vehicle_id),
            )
        )
        == 1
    )
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.entity_id == uuid.UUID(vehicle_id), AuditEvent.action == "update")
        )
        == 1
    )


def test_the_booked_km_wins_over_the_cars_earlier_one_and_the_configurations(client, db_session, engine):
    token = _token(client)
    item = _configured_stock_car(client, db_session, token, vin=VIN)
    patched = client.patch(
        f"/v1/inventory/stock-items/{item['id']}",
        json={"odometerKm": 49100},
        headers=_auth(token, **{"If-Match": str(item["version"])}),
    )
    assert patched.status_code == 200, patched.text
    # The take-over km becomes the car's (KAN-1265 PR 12): neither the 49'100 it carried nor the configuration's 48'500.
    bought = _purchase(client, token, patched.json(), vin=VIN, odometerKm=49300)
    assert bought.status_code == 200, bought.text

    _deliver_vin_assigned(engine, db_session, item["id"])

    vehicle_id = bought.json()["vehicleId"]
    readings = client.get(f"/v1/vehicle-mdm/{vehicle_id}/odometer-readings", headers=_auth(token))
    assert [r["value"] for r in readings.json()] == [49300]


def test_what_the_record_already_knows_is_kept(client, db_session, engine):
    """A car known before (its record has a first registration of its own): the
    configuration fills only what the record lacks, and links."""

    token = _token(client)
    item = _configured_stock_car(client, db_session, token, vin=VIN)
    bought = _purchase(client, token, item, vin=VIN)
    vehicle_id = uuid.UUID(bought.json()["vehicleId"])
    record = db_session.get(VehicleMdm, vehicle_id)
    record.first_registration_date = dt.date(2020, 9, 1)
    db_session.commit()

    _deliver_vin_assigned(engine, db_session, item["id"])

    db_session.expire_all()
    record = db_session.get(VehicleMdm, vehicle_id)
    assert record.first_registration_date == dt.date(2020, 9, 1)
    assert record.catalogue_variant_id is not None
    configuration = db_session.get(VehicleConfiguration, uuid.UUID(item["configurationId"]))
    assert configuration.vehicle_id == vehicle_id


def test_a_redelivered_fact_records_nothing_twice(client, db_session, engine):
    token = _token(client)
    item = _configured_stock_car(client, db_session, token, vin=None)
    bought = _purchase(client, token, item, vin=VIN)
    vehicle_id = uuid.UUID(bought.json()["vehicleId"])

    message = _deliver_vin_assigned(engine, db_session, item["id"])
    transport = InProcessTransport(_session_factory(engine))
    transport.register(EVENT_TYPE, consumer_name=CONSUMER_NAME, handler=handle_stock_purchase_message)
    transport.deliver(message)

    db_session.expire_all()
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(VehicleOdometerReading)
            .where(VehicleOdometerReading.vehicle_id == vehicle_id)
        )
        == 1
    )


def test_a_hand_entered_reading_cannot_claim_the_stock_purchase(client, db_session, engine):
    token = _token(client)
    item = _configured_stock_car(client, db_session, token, vin=None)
    bought = _purchase(client, token, item, vin=VIN)
    vehicle_id = bought.json()["vehicleId"]

    response = client.post(
        f"/v1/vehicle-mdm/{vehicle_id}/odometer-readings",
        json={"value": 50000, "readingDate": "2026-12-08", "source": "stock_purchase"},
        headers=_auth(token),
    )

    assert response.status_code == 422, response.text
    assert _tenant_of(token)  # the token names a real Betrieb
