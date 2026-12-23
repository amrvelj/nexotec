"""KAN-1319 (Anto, 22.12.2026: «from the purchase date»): Standtage, and the ageing cue derived
from them, count from the Einkaufsdatum of the recorded purchase, not from the moment the purchase
is recorded. A car with no purchase recorded counts from the moment it came on the lot, as before.

Staging, 22.12.2026: S-000006 taken into stock and its purchase recorded the same day with
Einkaufsdatum 01.12.2026 showed Standtage 0; it should have shown 21.
"""

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

from app.core.auth import AccessRole, create_access_token
from app.core.base import utcnow
from app.inventory.models.stock_item import AgeingBucket, StockItem, StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.stock_item import compute_ageing_bucket, compute_days_in_stock, on_lot_since
from tests.stock_support import create_in_stock_item
from tests.token_support import dealer_group_of

_ZURICH = ZoneInfo("Europe/Zurich")


def _headers(tenant_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=tenant_id,
        group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.INVENTORY}),
    )
    return {"Authorization": f"Bearer {token}"}


def _swiss_today() -> dt.date:
    return utcnow().astimezone(_ZURICH).date()


def _car(db_session, tenant_id: uuid.UUID, vin: str, *, recorded_days_ago: int, bought_days_ago: int | None) -> StockItem:
    """A car on the lot since `recorded_days_ago` (the moment the purchase was recorded), bought
    `bought_days_ago` Swiss calendar days ago — or with no purchase recorded (None)."""

    item = create_in_stock_item(
        db_session,
        tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="VW Golf VIII", condition=StockItemCondition.USED, vin=vin),
    )
    item.in_stock_at = utcnow() - dt.timedelta(days=recorded_days_ago, minutes=5)
    item.purchase_date = None if bought_days_ago is None else _swiss_today() - dt.timedelta(days=bought_days_ago)
    db_session.commit()
    return item


def test_standtage_count_from_the_purchase_date_not_from_the_moment_it_was_recorded(db_session):
    # S-000006: recorded today, bought 21 days ago.
    item = _car(db_session, uuid.uuid4(), "WVWZZZ1KZAW131901", recorded_days_ago=0, bought_days_ago=21)

    assert compute_days_in_stock(item) == 21
    assert item.purchase_date is not None
    expected = dt.datetime.combine(item.purchase_date, dt.time(), tzinfo=_ZURICH).astimezone(dt.UTC)
    assert on_lot_since(item) == expected

    # The ageing cue follows: bought 90 days ago and recorded today is amber, not green.
    item.purchase_date = _swiss_today() - dt.timedelta(days=90)
    assert compute_days_in_stock(item) == 90
    assert compute_ageing_bucket(item) == AgeingBucket.AMBER

    # The count still stops when the car leaves stock.
    item.left_stock_at = expected + dt.timedelta(days=4, hours=2)
    item.purchase_date = _swiss_today() - dt.timedelta(days=21)
    assert compute_days_in_stock(item) == 4


def test_a_car_without_a_recorded_purchase_counts_from_the_moment_it_came_on_the_lot(db_session):
    item = _car(db_session, uuid.uuid4(), "WVWZZZ1KZAW131902", recorded_days_ago=12, bought_days_ago=None)
    assert compute_days_in_stock(item) == 12
    assert on_lot_since(item) == item.in_stock_at

    # A pipeline car has no Standtage, a purchase date or not.
    item.in_stock_at = None
    item.purchase_date = _swiss_today()
    assert compute_days_in_stock(item) is None
    assert compute_ageing_bucket(item) is None


def test_the_read_the_grid_its_filters_and_its_sort_count_from_the_purchase_date(client, db_session):
    tenant_id = uuid.uuid4()
    # Recorded today, bought 21 days ago; recorded 30 days ago with no purchase date; recorded
    # 2 days ago, bought 95 days ago. By recording alone the order would be late, plain, old.
    late = _car(db_session, tenant_id, "WVWZZZ1KZAW131903", recorded_days_ago=0, bought_days_ago=21)
    plain = _car(db_session, tenant_id, "WVWZZZ1KZAW131904", recorded_days_ago=30, bought_days_ago=None)
    old = _car(db_session, tenant_id, "WVWZZZ1KZAW131905", recorded_days_ago=2, bought_days_ago=95)
    headers = _headers(tenant_id)

    read = client.get(f"/v1/inventory/stock-items/{late.id}", headers=headers)
    assert read.status_code == 200, read.text
    assert read.json()["daysInStock"] == 21
    assert read.json()["ageingBucket"] == "green"
    assert client.get(f"/v1/inventory/stock-items/{old.id}", headers=headers).json()["ageingBucket"] == "amber"

    def ids(**params) -> list[str]:
        response = client.get("/v1/inventory/stock-items", params=params, headers=headers)
        assert response.status_code == 200, response.text
        return [row["id"] for row in response.json()["items"]]

    days = {row["id"]: row["daysInStock"] for row in client.get("/v1/inventory/stock-items", headers=headers).json()["items"]}
    assert days == {str(late.id): 21, str(plain.id): 30, str(old.id): 95}

    assert set(ids(filter="daysInStock:atLeast:21")) == {str(late.id), str(plain.id), str(old.id)}
    assert set(ids(filter="daysInStock:equals:21")) == {str(late.id)}
    assert set(ids(filter="daysInStock:greaterThan:21")) == {str(plain.id), str(old.id)}
    assert set(ids(filter="daysInStock:lessThan:22")) == {str(late.id)}
    assert set(ids(filter="daysInStock:between:22,94")) == {str(plain.id)}
    assert set(ids(filter="ageingBucket:is:amber")) == {str(old.id)}
    assert set(ids(filter="ageingBucket:is:green")) == {str(late.id), str(plain.id)}
    assert ids(sort="daysInStock:asc") == [str(late.id), str(plain.id), str(old.id)]
    assert ids(sort="daysInStock:desc") == [str(old.id), str(plain.id), str(late.id)]
    assert ids(sort="ageingBucket:asc")[0] == str(late.id)


def test_the_sorted_grid_pages_through_by_the_purchase_date(client, db_session):
    """The sort key is an expression: a cursor page must carry on from it, never repeat or skip."""

    tenant_id = uuid.uuid4()
    cars = [
        _car(db_session, tenant_id, f"WVWZZZ1KZAW13191{n}", recorded_days_ago=0, bought_days_ago=days)
        for n, days in enumerate((5, 40, 10, 70, 25))
    ]
    headers = _headers(tenant_id)
    seen: list[str] = []
    cursor = None
    while True:
        params = {"sort": "daysInStock:desc", "limit": 2}
        if cursor:
            params["cursor"] = cursor
        page = client.get("/v1/inventory/stock-items", params=params, headers=headers)
        assert page.status_code == 200, page.text
        seen += [row["id"] for row in page.json()["items"]]
        cursor = page.json().get("nextCursor")
        if not cursor:
            break
    by_days = sorted(cars, key=lambda car: car.purchase_date)  # oldest purchase first = most days
    assert seen == [str(car.id) for car in by_days]


def test_the_lists_key_figures_average_standtage_from_the_purchase_date(client, db_session):
    """KAN-1205's key figures (merged after this ticket began): «Ø Standtage» and «über 120 Tage»
    count as the column does, from the purchase date where one is recorded."""

    tenant_id = uuid.uuid4()
    _car(db_session, tenant_id, "WVWZZZ1KZAW131921", recorded_days_ago=0, bought_days_ago=20)
    _car(db_session, tenant_id, "WVWZZZ1KZAW131922", recorded_days_ago=1, bought_days_ago=130)
    _car(db_session, tenant_id, "WVWZZZ1KZAW131923", recorded_days_ago=30, bought_days_ago=None)
    response = client.get("/v1/inventory/stock-items/figures", headers=_headers(tenant_id))
    assert response.status_code == 200, response.text
    assert response.json()["averageDaysInStock"] == 60  # (20 + 130 + 30) / 3
    assert response.json()["overRedDays"] == 1
