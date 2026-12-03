"""KAN-920 (ADR-PH920): platform migration `b7d2e4f6a920` drops the retired
`landedCost` column from the stock list's stored layout and saved views — a
stored sort on it would have the list refuse every request (422
`unknown_field`). Other columns, other grids and other users stay as they are.
The migration is loaded by path and run against the test schema (the real
`alembic upgrade heads` is `scripts/dev/check`'s migration lane)."""

import importlib.util
import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import text

from app.platform.organisation.models.dealership import DealerGroup, Dealership, FranchiseType
from tests.dealership_support import valid_uid
from tests.identapi_support import make_user
from tests.postgres_only import POSTGRES_SQL

_PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "platform" / "b7d2e4f6a920_kan920_landed_cost_column_leaves_stored_grid_state.py"


def _load():
    spec = importlib.util.spec_from_file_location("kan920_stored_grid_state", _PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_MIGRATION = _load()


@pytest.fixture()
def online(monkeypatch):
    """Outside an alembic run there is no environment to ask; this run is online."""

    monkeypatch.setattr(_MIGRATION, "context", SimpleNamespace(is_offline_mode=lambda: False))


def _run(engine, step) -> None:
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        step()


def _dealership(db_session) -> Dealership:
    group = DealerGroup(name="Garage AG group")
    db_session.add(group)
    db_session.flush()
    dealership = Dealership(
        id=uuid.uuid4(), dealer_group_id=group.id, legal_name="Garage AG", franchise_type=FranchiseType.INDEPENDENT,
        address_street="Bahnhofstrasse", address_house_number="1", address_postal_code="8001",
        address_locality="Zürich", address_canton="ZH", phone="+41441234567", uid=valid_uid(),
    )
    db_session.add(dealership)
    db_session.commit()
    return dealership


def test_without_column_drops_every_entry_naming_it_and_nothing_else():
    document = {
        "columnLayout": {"order": ["stockNumber", "landedCost", "listPrice"], "hidden": ["landedCost"], "widths": {"landedCost": 120, "listPrice": 90}},
        "sort": [{"field": "landedCost", "direction": "desc"}, {"field": "listPrice", "direction": "asc"}],
    }
    assert _MIGRATION.without_column(document) == {
        "columnLayout": {"order": ["stockNumber", "listPrice"], "hidden": [], "widths": {"listPrice": 90}},
        "sort": [{"field": "listPrice", "direction": "asc"}],
    }


@POSTGRES_SQL
def test_the_stock_lists_stored_layout_and_views_lose_the_column_and_nothing_else(db_session, engine, online):
    user = make_user(db_session, tenant_id=_dealership(db_session).id)
    layout = {
        "schemaVersion": 1,
        "columnLayout": {"order": ["stockNumber", "landedCost", "listPrice"], "hidden": [], "widths": {"landedCost": 120}},
        "sort": [{"field": "landedCost", "direction": "desc"}],
    }
    views = {"views": [{"id": "v1", "name": "Teure Nebenkosten", "snapshot": {
        "sort": [{"field": "landedCost", "direction": "desc"}, {"field": "stockNumber", "direction": "asc"}],
        "filters": [
            {"id": "f1", "fieldId": "landedCost", "type": "number", "condition": "greaterThan", "value": 1000},
            {"id": "f2", "fieldId": "listPrice", "type": "number", "condition": "lessThan", "value": 30000},
        ],
    }}]}
    other = {"schemaVersion": 1, "columnLayout": None, "sort": [{"field": "landedCost", "direction": "asc"}]}
    with engine.begin() as conn:
        insert = text("INSERT INTO user_preference (user_id, scope, payload, schema_version, updated_at)"
                      " VALUES (:u, :s, CAST(:p AS JSON), 1, now())")
        conn.execute(insert, [
            {"u": user.id, "s": "grid:inventory.stock.list", "p": json.dumps(layout)},
            {"u": user.id, "s": "views:inventory.stock.list", "p": json.dumps(views)},
            {"u": user.id, "s": "grid:some.other.list", "p": json.dumps(other)},
        ])

    _run(engine, _MIGRATION.upgrade)

    with engine.connect() as conn:
        stored = {scope: payload for scope, payload in conn.execute(text("SELECT scope, payload FROM user_preference WHERE user_id = :u"), {"u": user.id})}
    assert stored["grid:inventory.stock.list"] == {
        "schemaVersion": 1,
        "columnLayout": {"order": ["stockNumber", "listPrice"], "hidden": [], "widths": {}},
        "sort": [],
    }
    snapshot = stored["views:inventory.stock.list"]["views"][0]["snapshot"]
    assert snapshot["sort"] == [{"field": "stockNumber", "direction": "asc"}]
    assert [f["fieldId"] for f in snapshot["filters"]] == ["listPrice"]
    assert stored["grid:some.other.list"] == other  # another grid's column of that name is not this one

    _run(engine, _MIGRATION.downgrade)  # deliberately a no-op
