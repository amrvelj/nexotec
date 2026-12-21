"""KAN-1287 (ADR-377 (2)) — «Nur leere» on Stock's «Standtage» (`daysInStock`), a derived number its
builder answers: a pipeline car has no days on the lot (`compute_days_in_stock` is None only without
`in_stock_at`). Over HTTP, on Postgres."""

import datetime as dt
import uuid

from app.core.base import utcnow
from app.core.list_query import IS_EMPTY, by_name, grid_schema
from app.inventory.models.stock_item import LifecycleStatus
from app.inventory.services.stock_grid import STOCK_ITEM_COLUMNS
from tests.inventory.test_kan1204_list_query_sets_bounds_empty import _car, _listed


def test_days_in_stock_offers_nur_leere():
    assert IS_EMPTY in by_name(STOCK_ITEM_COLUMNS)["daysInStock"].allowed_operators
    # Served since UIR-01 PR 3e (KAN-1204), when the kit's editor offers it.
    assert IS_EMPTY in next(f for f in grid_schema(STOCK_ITEM_COLUMNS).fields if f.field == "daysInStock").operators


def test_nur_leere_finds_the_pipeline_cars_and_no_car_on_the_lot(client, db_session):
    tenant_id = uuid.uuid4()
    now = utcnow()
    pipeline = _car(tenant_id, stock_number="P-1")
    fresh = _car(tenant_id, stock_number="S-1", in_stock_at=now)
    old = _car(tenant_id, stock_number="S-2", in_stock_at=now - dt.timedelta(days=90))
    for car in (fresh, old):
        car.lifecycle_status = LifecycleStatus.IN_STOCK
    other_betrieb = _car(uuid.uuid4(), stock_number="P-9")
    db_session.add_all([pipeline, fresh, old, other_betrieb])
    db_session.commit()

    assert _listed(client, tenant_id, "daysInStock:isEmpty") == {str(pipeline.id)}
    # A day count still drops the pipeline car (unchanged).
    assert _listed(client, tenant_id, "daysInStock:atLeast:0") == {str(fresh.id), str(old.id)}
