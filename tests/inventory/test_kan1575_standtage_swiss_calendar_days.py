"""KAN-1575: Standtage are Swiss calendar days, not elapsed 24-hour periods.

The count ran `(now - on_lot_since).days`. `on_lot_since` is the start of the Swiss day of the
purchase date, as an instant; across a daylight-saving change a Swiss day is 23 or 25 hours, so a
car bought in summer time counted one day too many in a winter evening's last hour (23:00–24:00),
and a car bought in winter time one too few in a summer night's first hour (00:00–01:00). The
read, the grid's filters and the key figures all counted so (found red at 23:35 on 23.12.2026).
Each test pins the clock to such an hour.
"""

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

import pytest

from app.core.auth import AccessRole, create_access_token
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services import stock_grid, stock_item, stock_list
from app.inventory.services.stock_item import compute_days_in_stock, swiss_days_between
from tests.stock_support import create_in_stock_item
from tests.token_support import dealer_group_of

_ZURICH = ZoneInfo("Europe/Zurich")

# A winter evening's last hour, for a car bought in summer time (CEST → CET between them).
WINTER_LATE = dt.datetime(2026, 12, 23, 23, 30, tzinfo=_ZURICH)
BOUGHT_IN_SUMMER = dt.date(2026, 9, 24)  # 90 Swiss days before 23.12.2026
# A summer night's first hour, for a car bought in winter time (CET → CEST between them).
SUMMER_EARLY = dt.datetime(2026, 7, 15, 0, 30, tzinfo=_ZURICH)
BOUGHT_IN_WINTER = dt.date(2026, 1, 15)  # 181 Swiss days before 15.07.2026


@pytest.fixture
def frozen_clock(monkeypatch):
    def freeze(at: dt.datetime) -> None:
        now = at.astimezone(dt.UTC)
        for module in (stock_item, stock_grid, stock_list):
            monkeypatch.setattr(module, "utcnow", lambda: now)

    return freeze


def _headers(tenant_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=tenant_id,
        group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.INVENTORY}),
    )
    return {"Authorization": f"Bearer {token}"}


def _car(db_session, tenant_id: uuid.UUID, vin: str, *, bought: dt.date | None, on_lot: dt.datetime) -> StockItem:
    item = create_in_stock_item(
        db_session,
        tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="VW Golf VIII", condition=StockItemCondition.USED, vin=vin),
    )
    item.in_stock_at = on_lot.astimezone(dt.UTC)
    item.purchase_date = bought
    db_session.commit()
    return item


@pytest.mark.parametrize(
    ("now", "bought", "expected"),
    [(WINTER_LATE, BOUGHT_IN_SUMMER, 90), (SUMMER_EARLY, BOUGHT_IN_WINTER, 181)],
    ids=["winter-23:30-bought-in-summer", "summer-00:30-bought-in-winter"],
)
def test_standtage_are_swiss_calendar_days_across_a_daylight_saving_change(
    db_session, frozen_clock, now, bought, expected
):
    frozen_clock(now)
    item = _car(db_session, uuid.uuid4(), "WVWZZZ1KZAW157501", bought=bought, on_lot=now - dt.timedelta(hours=1))
    assert compute_days_in_stock(item) == expected


def test_a_car_without_a_purchase_counts_from_the_swiss_day_it_came_on_the_lot(db_session, frozen_clock):
    # Came on the lot at 23:50 yesterday: one Swiss day at 00:10, not zero.
    now = dt.datetime(2026, 12, 24, 0, 10, tzinfo=_ZURICH)
    frozen_clock(now)
    item = _car(db_session, uuid.uuid4(), "WVWZZZ1KZAW157502", bought=None, on_lot=now - dt.timedelta(minutes=20))
    assert compute_days_in_stock(item) == 1
    # And the count stops at the Swiss day it left stock.
    item.left_stock_at = dt.datetime(2026, 12, 25, 23, 59, tzinfo=_ZURICH).astimezone(dt.UTC)
    assert compute_days_in_stock(item) == 2


def test_swiss_days_between_never_goes_below_zero():
    later = dt.datetime(2026, 12, 24, 12, tzinfo=dt.UTC)
    assert swiss_days_between(later, later - dt.timedelta(days=3)) == 0


@pytest.mark.parametrize(
    ("now", "bought", "expected"),
    [(WINTER_LATE, BOUGHT_IN_SUMMER, 90), (SUMMER_EARLY, BOUGHT_IN_WINTER, 181)],
    ids=["winter-23:30-bought-in-summer", "summer-00:30-bought-in-winter"],
)
def test_the_read_the_grid_filters_and_the_figures_count_the_same_swiss_days(
    client, db_session, frozen_clock, now, bought, expected
):
    frozen_clock(now)
    tenant_id = uuid.uuid4()
    car = _car(db_session, tenant_id, "WVWZZZ1KZAW157503", bought=bought, on_lot=now - dt.timedelta(hours=1))
    headers = _headers(tenant_id)

    read = client.get(f"/v1/inventory/stock-items/{car.id}", headers=headers)
    assert read.status_code == 200, read.text
    assert read.json()["daysInStock"] == expected

    def ids(**params) -> set[str]:
        response = client.get("/v1/inventory/stock-items", params=params, headers=headers)
        assert response.status_code == 200, response.text
        return {row["id"] for row in response.json()["items"]}

    assert ids(filter=f"daysInStock:equals:{expected}") == {str(car.id)}
    assert ids(filter=f"daysInStock:atLeast:{expected + 1}") == set()
    assert ids(filter=f"daysInStock:atMost:{expected - 1}") == set()

    figures = client.get("/v1/inventory/stock-items/figures", headers=headers)
    assert figures.status_code == 200, figures.text
    assert figures.json()["averageDaysInStock"] == expected
