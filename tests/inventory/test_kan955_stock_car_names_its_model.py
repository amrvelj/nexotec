"""KAN-955 (Anto, 2026-12-15) — a stock car needs at least brand and model; the variant stays
optional.

A configured car is named by its configuration (ADR-117 (2)), so one that names a brand only made
a stock car «Audi». Both doors a user takes a car into stock by, «Fahrzeug aufnehmen» and
«Konfiguration zuordnen», refuse such a configuration: 422 with its own reason and the missing
fields, before anything is written. What Sales and the configurator do about the same rule:
`tests/cross_context/test_kan955_brand_and_model_before_stock.py`."""

import uuid

import pytest
from sqlalchemy import func, select

from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import StockItem
from app.vehicle.models.configuration import VehicleConfiguration
from tests.configuration_test_support import listing_configuration_id, stock_configuration_id
from tests.inventory.test_inventory_configuration_intake import _attach, _attach_audit_rows, _hand_typed_item, _headers

_INCOMPLETE = [
    ("Audi", None, ["modelGroupName"]),
    ("Audi", "   ", ["modelGroupName"]),
    (None, "A4", ["brandDisplayName"]),
    (None, None, ["brandDisplayName", "modelGroupName"]),
]


def _take_in(client, configuration_id, headers):
    return client.post(
        "/v1/inventory/stock-items", json={"condition": "used", "configurationId": str(configuration_id)}, headers=headers
    )


def _refusal(response) -> dict:
    assert response.status_code == 422, response.text
    return response.json()["error"]["details"]


@pytest.mark.parametrize(("brand", "model", "missing"), _INCOMPLETE)
def test_a_configuration_without_brand_and_model_cannot_enter_stock(client, db_session, brand, model, missing):
    tenant_id = uuid.uuid4()
    configuration_id = listing_configuration_id(db_session, tenant_id, brand=brand, model=model, variant="Avant")
    events = db_session.scalar(select(func.count()).select_from(OutboxMessage))

    refused = _take_in(client, configuration_id, _headers(tenant_id))

    assert _refusal(refused) == {"reason": "configuration_needs_brand_and_model", "fields": missing}
    assert db_session.scalar(select(func.count()).select_from(StockItem)) == 0
    assert db_session.scalar(select(func.count()).select_from(OutboxMessage)) == events


def test_the_variant_stays_optional(client, db_session):
    tenant_id = uuid.uuid4()
    configuration_id = listing_configuration_id(db_session, tenant_id, brand="Audi", model="A4", variant=None)

    created = _take_in(client, configuration_id, _headers(tenant_id))

    assert created.status_code == 201, created.text
    assert created.json()["vehicleLabel"] == "Audi A4"


@pytest.mark.parametrize(("brand", "model", "missing"), _INCOMPLETE)
def test_such_a_configuration_is_not_assigned_to_a_stock_car_either(client, db_session, brand, model, missing):
    tenant_id = uuid.uuid4()
    headers = _headers(tenant_id)
    item = _hand_typed_item(db_session, tenant_id)
    configuration_id = listing_configuration_id(db_session, tenant_id, brand=brand, model=model)

    refused = _attach(client, item, str(configuration_id), headers)

    assert _refusal(refused) == {"reason": "configuration_needs_brand_and_model", "fields": missing}
    db_session.expire_all()
    stored = db_session.get(StockItem, item.id)
    assert (stored.configuration_id, stored.vehicle_label, stored.version) == (None, "VW Golf 8 GTI", item.version)
    assert _attach_audit_rows(db_session, item.id) == []


def test_the_configuration_completed_is_then_taken(client, db_session):
    """What the refusal asks for: the same configuration, once it names its model."""

    tenant_id = uuid.uuid4()
    headers = _headers(tenant_id)
    configuration_id = uuid.UUID(stock_configuration_id(db_session, headers))
    configuration = db_session.get(VehicleConfiguration, configuration_id)
    configuration.brand_display_name, configuration.model_group_name, configuration.variant_name = "Audi", None, None
    db_session.commit()
    _refusal(_take_in(client, configuration_id, headers))

    patched = client.patch(
        f"/v1/configurations/{configuration_id}", json={"modelGroupName": "A4"},
        headers={**headers, "If-Match": str(configuration.version)},
    )
    assert patched.status_code == 200, patched.text

    created = _take_in(client, configuration_id, headers)
    assert created.status_code == 201, created.text
    assert created.json()["vehicleLabel"] == "Audi A4"
