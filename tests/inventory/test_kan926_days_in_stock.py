"""KAN-926 (2/5), T-5: `daysInStock` on the read and the grid (PRD-Stock FR-I-14,
data model: «From inStockAt to today (or soldAt); drives ageing buckets»).

Before KAN-926 the read carried only the ageing bucket; the number of days a
car stands on the lot — the figure the dealer acts on — was nowhere.
The bucket stays the fixed 0–60 / 61–120 / 121+ colour cue of the PRD's data
model (revised 2026-08-16, «Fixed, not dealer-configurable in v1»).
"""

import datetime as dt
import uuid

from app.core.auth import AccessRole, create_access_token
from app.core.base import utcnow
from app.inventory.models.stock_item import AgeingBucket, StockItem, StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.stock_item import compute_ageing_bucket, compute_days_in_stock
from tests.stock_support import create_in_stock_item
from tests.token_support import dealer_group_of


def _headers(tenant_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=tenant_id,
        group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.INVENTORY}),
    )
    return {"Authorization": f"Bearer {token}"}


def _car(db_session, tenant_id: uuid.UUID, vin: str, days: int | None) -> StockItem:
    item = create_in_stock_item(
        db_session,
        tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="Škoda Octavia", condition=StockItemCondition.USED, vin=vin),
    )
    item.in_stock_at = None if days is None else utcnow() - dt.timedelta(days=days, hours=1)
    db_session.commit()
    return item


def test_days_in_stock_counts_whole_days_on_the_lot_and_stops_when_the_car_leaves(db_session):
    item = _car(db_session, uuid.uuid4(), "WVWZZZ1KZAW926001", 45)
    assert compute_days_in_stock(item) == 45

    assert item.in_stock_at is not None
    item.left_stock_at = item.in_stock_at + dt.timedelta(days=12, hours=3)
    assert compute_days_in_stock(item) == 12
    assert compute_ageing_bucket(item) == AgeingBucket.GREEN

    item.in_stock_at = None
    item.left_stock_at = None
    assert compute_days_in_stock(item) is None
    assert compute_ageing_bucket(item) is None


def test_the_read_and_the_grid_carry_days_in_stock(client, db_session):
    tenant_id = uuid.uuid4()
    item = _car(db_session, tenant_id, "WVWZZZ1KZAW926002", 75)
    headers = _headers(tenant_id)

    read = client.get(f"/v1/inventory/stock-items/{item.id}", headers=headers)
    assert read.status_code == 200, read.text
    assert read.json()["daysInStock"] == 75
    assert read.json()["ageingBucket"] == "amber"

    grid = client.get("/v1/inventory/stock-items", headers=headers)
    assert grid.status_code == 200, grid.text
    assert [row["daysInStock"] for row in grid.json()["items"]] == [75]

    schema = client.get("/v1/inventory/stock-items/grid-schema", headers=headers)
    assert schema.status_code == 200, schema.text
    fields = {field["field"]: field for field in schema.json()["fields"]}
    assert fields["daysInStock"]["type"] == "number"
    assert fields["daysInStock"]["sortable"] is True
    assert fields["daysInStock"]["labelKey"] == "stockList.columns.daysInStock"


def test_the_grid_filters_and_sorts_by_days_in_stock(client, db_session):
    tenant_id = uuid.uuid4()
    fresh = _car(db_session, tenant_id, "WVWZZZ1KZAW926003", 3)
    month = _car(db_session, tenant_id, "WVWZZZ1KZAW926004", 30)
    old = _car(db_session, tenant_id, "WVWZZZ1KZAW926005", 95)
    headers = _headers(tenant_id)

    def ids(**params) -> list[str]:
        response = client.get("/v1/inventory/stock-items", params=params, headers=headers)
        assert response.status_code == 200, response.text
        return [row["id"] for row in response.json()["items"]]

    assert set(ids(filter="daysInStock:atLeast:30")) == {str(month.id), str(old.id)}
    assert set(ids(filter="daysInStock:greaterThan:30")) == {str(old.id)}
    assert set(ids(filter="daysInStock:lessThan:30")) == {str(fresh.id)}
    assert set(ids(filter="daysInStock:equals:30")) == {str(month.id)}
    assert set(ids(filter="daysInStock:between:3,30")) == {str(fresh.id), str(month.id)}
    assert ids(sort="daysInStock:asc") == [str(fresh.id), str(month.id), str(old.id)]
    assert ids(sort="daysInStock:desc") == [str(old.id), str(month.id), str(fresh.id)]
