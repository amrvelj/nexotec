"""KAN-1313 — a Stammnummer typed as the Fahrzeugausweis prints it.

Before the fix, «Stammnummer bearbeiten» on the vehicle page refused
«123.456.788» with a 422 «String should have at most 9 characters», though the
page itself shows the number with dots; only «123456788» saved. Now every
request field that carries a typed Stammnummer (the vehicle record's create and
PATCH, the configuration) takes it with or without dots and spaces and stores
the nine digits; anything else is a 422 on that field, which the SPA names
(`apiRefusal.fields.stammnummer`). Postgres lane (ADR-011).
"""

import uuid

import pytest
from pydantic import ValidationError

from app.core.auth import create_access_token
from app.vehicle.schemas.configuration import ConfigurationUpdate
from app.vehicle.schemas.vehicle_mdm import VehicleMdmCreate, VehicleMdmUpdate
from tests.token_support import dealer_group_of

VIN = "WVWZZZ1KZBW000113"


def _headers() -> dict[str, str]:
    tenant_id = uuid.uuid4()
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset(), is_dealer_manager=True,
    )
    return {"Authorization": f"Bearer {token}"}


def _vehicle(client, headers) -> dict:
    response = client.post("/v1/vehicle-mdm", json={"vin": VIN}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["vehicle"]


def _patch(client, headers, vehicle: dict, body: dict):
    return client.patch(
        f"/v1/vehicle-mdm/{vehicle['id']}", json=body, headers={**headers, "If-Match": str(vehicle["version"])}
    )


@pytest.mark.parametrize("typed", ["123.456.788", "123 456 788", " 123.456.788 ", "123456788"])
def test_the_vehicle_page_stores_the_nine_digits_however_the_number_is_typed(client, typed):
    headers = _headers()
    vehicle = _vehicle(client, headers)

    response = _patch(client, headers, vehicle, {"stammnummer": typed})

    assert response.status_code == 200, response.text
    assert response.json()["stammnummer"] == "123456788"


@pytest.mark.parametrize("typed", ["12345678", "1234567890", "123.456.78A", "123-456-788"])
def test_a_number_that_is_not_nine_digits_is_refused_on_its_field(client, typed):
    headers = _headers()
    vehicle = _vehicle(client, headers)

    response = _patch(client, headers, vehicle, {"stammnummer": typed})

    assert response.status_code == 422, response.text
    locs = [tuple(e["loc"]) for e in response.json()["error"]["details"]["errors"]]
    assert ("body", "stammnummer") in locs


def test_the_create_and_the_configuration_take_the_printed_form_too():
    assert VehicleMdmCreate(vin=VIN, stammnummer="683.535.588").stammnummer == "683535588"
    assert VehicleMdmUpdate(stammnummer="683 535 588").stammnummer == "683535588"
    assert ConfigurationUpdate.model_validate({"stammnummer": "683.535.588"}).stammnummer == "683535588"
    with pytest.raises(ValidationError):
        ConfigurationUpdate.model_validate({"stammnummer": "68353558"})
