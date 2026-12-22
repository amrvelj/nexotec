"""KAN-1285: reading a car's marketplace publishing state wrote its row.

`GET /v1/inventory/stock-items/{id}/publishing/autoscout24` used to get-or-
create the channel's row and commit, so every car page view (KAN-1265's hero
reads it) inserted one. A GET is safe: it now writes nothing, a car without a
row reads as not published at version 1, and the first write that needs the
row (listing texts, publish, unpublish) creates it."""

import uuid

from sqlalchemy import func, select

from app.core.auth import AccessRole, create_access_token
from app.inventory.models.stock_item import StockItemCondition
from app.inventory.models.stock_item_publishing import StockItemPublishing
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services import stock_item as stock_item_service


def _headers(tenant_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=uuid.uuid4(),
        roles=frozenset({AccessRole.INVENTORY}), is_dealer_manager=False,
    )
    return {"Authorization": f"Bearer {token}"}


def _item(db_session):
    tenant_id = uuid.uuid4()
    item = stock_item_service.create_stock_item(
        db_session, tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="VW Golf", condition=StockItemCondition.USED), actor_id=uuid.uuid4(),
    )
    db_session.commit()
    return tenant_id, item


def _rows(db_session) -> int:
    db_session.expire_all()
    return db_session.scalar(select(func.count()).select_from(StockItemPublishing))


def test_a_get_of_a_car_without_its_row_writes_nothing(client, db_session):
    tenant_id, item = _item(db_session)
    before = _rows(db_session)
    path = f"/v1/inventory/stock-items/{item.id}/publishing/autoscout24"

    for _ in range(3):
        response = client.get(path, headers=_headers(tenant_id))
        assert response.status_code == 200, response.text

    assert _rows(db_session) == before
    body = response.json()
    assert body["id"] is None
    assert body["stockItemId"] == str(item.id)
    assert body["channel"] == "autoscout24"
    assert body["state"] == "not_published"
    assert body["transmissionStatus"] == "pending"
    assert body["zusatztitel"] is None
    assert body["lastPublishedAt"] is None
    assert body["version"] == 1
    assert isinstance(body["blockingConditions"], list)


def test_the_first_listing_text_write_creates_the_row_with_the_gets_version(client, db_session):
    tenant_id, item = _item(db_session)
    path = f"/v1/inventory/stock-items/{item.id}/publishing/autoscout24"
    read = client.get(path, headers=_headers(tenant_id)).json()

    response = client.patch(
        path, json={"zusatztitel": "Top Zustand"},
        headers={**_headers(tenant_id), "If-Match": str(read["version"])},
    )

    assert response.status_code == 200, response.text
    assert response.json()["id"] is not None
    assert response.json()["zusatztitel"] == "Top Zustand"
    assert _rows(db_session) == 1
    again = client.get(path, headers=_headers(tenant_id)).json()
    assert again["id"] == response.json()["id"]
    assert again["version"] == response.json()["version"]
