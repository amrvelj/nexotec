"""KAN-1624: a photo's URL carries its column's length (`stock_item_media.url`,
1000 characters): one character more is 422, the longest allowed URL is saved."""

import uuid

from app.inventory.models.stock_item import StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.platform.organisation.models.dealership import DealerGroup
from tests.inventory.test_kan926_sister_betrieb_writes_are_404 import _dealership, _headers
from tests.stock_support import create_in_stock_item


def _stock_item(client, db_session):
    group = DealerGroup(name=f"Gruppe {uuid.uuid4().hex[:6]}")
    db_session.add(group)
    db_session.commit()
    dealership = _dealership(db_session, group, "Garage Foto AG")
    item = create_in_stock_item(
        db_session,
        tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="Škoda Octavia", condition=StockItemCondition.NEW, vin="TMBJJ7NX5MY001624"),
    )
    db_session.commit()
    return item, _headers(dealership)


def _url_of_length(n: int) -> str:
    prefix, suffix = "https://example.com/", ".jpg"
    return prefix + "a" * (n - len(prefix) - len(suffix)) + suffix


def test_a_photo_url_one_character_too_long_is_422(client, db_session):
    item, headers = _stock_item(client, db_session)
    response = client.post(
        f"/v1/inventory/stock-items/{item.id}/media", json={"url": _url_of_length(1001)}, headers=headers
    )
    assert response.status_code == 422, response.text


def test_a_photo_url_of_1000_characters_is_saved(client, db_session):
    item, headers = _stock_item(client, db_session)
    url = _url_of_length(1000)
    response = client.post(f"/v1/inventory/stock-items/{item.id}/media", json={"url": url}, headers=headers)
    assert response.status_code == 201, response.text
    assert response.json()["url"] == url
