"""KAN-950 — a stock car's mileage is whole kilometres from 0. The SPA refuses a
minus in place (`shared/MileageField`); the API refused nothing: `odometerKm: -5`
was stored on create and PATCH. Over HTTP, on Postgres."""

from tests.inventory.test_inventory_purchase_promotes import _auth, _create, _token


def test_a_negative_odometer_is_refused_on_create(client, db_session):
    token = _token(client)
    from tests.configuration_test_support import stock_configuration_id

    response = client.post(
        "/v1/inventory/stock-items",
        json={
            "vehicleLabel": "VW Golf",
            "condition": "used",
            "configurationId": stock_configuration_id(db_session, token),
            "odometerKm": -5,
        },
        headers=_auth(token),
    )

    assert response.status_code == 422, response.text


def test_a_negative_odometer_is_refused_on_patch_and_nothing_changes(client, db_session):
    token = _token(client)
    item = _create(client, db_session, token)

    response = client.patch(
        f"/v1/inventory/stock-items/{item['id']}",
        json={"odometerKm": -5},
        headers=_auth(token, **{"If-Match": str(item["version"])}),
    )

    assert response.status_code == 422, response.text
    again = client.get(f"/v1/inventory/stock-items/{item['id']}", headers=_auth(token)).json()
    assert again["odometerKm"] == item["odometerKm"]
    assert again["version"] == item["version"]


def test_zero_is_a_mileage(client, db_session):
    token = _token(client)
    item = _create(client, db_session, token)

    response = client.patch(
        f"/v1/inventory/stock-items/{item['id']}",
        json={"odometerKm": 0},
        headers=_auth(token, **{"If-Match": str(item["version"])}),
    )

    assert response.status_code == 200, response.text
    assert response.json()["odometerKm"] == 0
