"""KAN-920 (Anto, 2026-12-03, Q2; ADR-254): inventory migration
`5080210c58cf` turns the stock item's single `landed_cost` figure into a
Wagenbuch `landed_cost` line and drops the column.

The figure held the whole acquisition cost (purchase price included) and,
when set, was the margin's basis on its own; the margin's basis is now the
Einstandspreis plus every `landed_cost` line. So the line is what the figure
added to the purchase price — and no margin changes for data already entered.
A difference of zero books nothing. The line is keyed as a purchase line, so
«Einkauf stornieren» reverses it, as it cleared the figure before.

Downgrade puts the figure back from every line not reversed and deletes the
migrated lines and their counter-entries.

The test runs on a database at the heads (no column; a migrated copy of its
own, KAN-1122), so it first runs the downgrade to add it, writes figures, and
runs the upgrade.
"""

import datetime as dt
import importlib.util
import uuid
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from app.inventory.models.stock_item import StockItemCondition
from app.inventory.models.stock_item_ledger import LedgerCategory, StockItemLedger
from app.inventory.schemas.purchase import PurchaseStornoRequest, RecordPurchaseRequest
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.ledger import landed_cost_totals
from app.inventory.services.purchase import record_purchase, storno_purchase
from app.inventory.services.stock_item import create_stock_item
from app.platform.organisation.models.dealership import DealerGroup, Dealership, FranchiseType
from tests.dealership_support import valid_uid
from tests.migration_support import migrated_test_engine
from tests.postgres_only import POSTGRES_SQL
from tests.stock_support import supplier_contact
from tests.vin_support import unique_vin

_PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "inventory" / "5080210c58cf_kan920_landed_cost_becomes_wagenbuch_lines.py"
_PREFIX = "purchase:kan920-landed-cost:"


def _landed(db_session, item) -> Decimal:
    return landed_cost_totals(db_session, tenant_id=item.tenant_id, stock_item_ids=[item.id])[item.id]


def _load():
    spec = importlib.util.spec_from_file_location("kan920_landed_cost_lines", _PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_MIGRATION = _load()


@pytest.fixture()
def engine():
    """The test runs the migration's downgrade() and upgrade(): DDL. On the shared schema, DDL
    has it rebuilt before the next test (tests/conftest.py); each test here takes a migrated
    database of its own instead, emptied as the shared one is (KAN-1122)."""

    with migrated_test_engine() as eng:
        yield eng


@pytest.fixture()
def online(monkeypatch):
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
        address_locality="Zürich", address_canton="ZH", phone="+41441234567", uid=valid_uid(), vat_rate=Decimal("8.10"),
    )
    db_session.add(dealership)
    db_session.commit()
    return dealership


def _item(db_session, tenant_id, *, price: str | None):
    item = create_stock_item(
        db_session, tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="Audi A4", condition=StockItemCondition.USED, vin=unique_vin()),
        actor_id=uuid.uuid4(),
    )
    if price is not None:
        item = record_purchase(
            db_session, item=item,
            data=RecordPurchaseRequest(
                supplier_contact_id=supplier_contact(db_session, tenant_id=tenant_id),
                odometer_km=42_000, key_count=2, supplier_is_vat_registered=False, purchase_price=Decimal(price), purchase_date=dt.date(2026, 3, 15),
            ),
            actor_id=uuid.uuid4(),
        )
    db_session.commit()
    return item


def _figures(engine) -> dict[uuid.UUID, Decimal | None]:
    with engine.connect() as conn:
        return {uuid.UUID(str(i)): v for i, v in conn.execute(sa.text("SELECT id, landed_cost FROM stock_item"))}


def _set_figure(engine, item_id: uuid.UUID, value: str) -> None:
    with engine.begin() as conn:
        conn.execute(sa.text("UPDATE stock_item SET landed_cost = CAST(:v AS numeric) WHERE id = CAST(:i AS uuid)"), {"v": value, "i": str(item_id)})


def _migrated_lines(db_session) -> dict[uuid.UUID, StockItemLedger]:
    db_session.expire_all()
    rows = db_session.scalars(sa.select(StockItemLedger).where(StockItemLedger.source_ref.startswith(_PREFIX))).all()
    return {row.stock_item_id: row for row in rows}


@POSTGRES_SQL
def test_the_figure_becomes_a_wagenbuch_line_that_keeps_the_margin_and_the_downgrade_gives_it_back(db_session, engine, online):
    dealership = _dealership(db_session)
    with_extras = _item(db_session, dealership.id, price="30000.00")
    same_as_price = _item(db_session, dealership.id, price="20000.00")
    below_price = _item(db_session, dealership.id, price="10000.00")
    never_bought = _item(db_session, dealership.id, price=None)
    no_figure = _item(db_session, dealership.id, price="5000.00")

    _run(engine, _MIGRATION.downgrade)  # adds the column the model no longer has
    _set_figure(engine, with_extras.id, "30800.00")
    _set_figure(engine, same_as_price.id, "20000.00")
    _set_figure(engine, below_price.id, "9500.00")
    _set_figure(engine, never_bought.id, "400.00")

    _run(engine, _MIGRATION.upgrade)

    with engine.connect() as conn:
        columns = {c["name"] for c in sa.inspect(conn).get_columns("stock_item")}
    assert "landed_cost" not in columns
    lines = _migrated_lines(db_session)
    assert {item_id: line.amount for item_id, line in lines.items()} == {
        with_extras.id: Decimal("800.00"),
        below_price.id: Decimal("-500.00"),  # the figure lowered the basis; the line keeps that
        never_bought.id: Decimal("400.00"),
    }
    line = lines[with_extras.id]
    assert line.category == LedgerCategory.LANDED_COST
    assert line.is_auto is True
    assert line.source_ref == f"{_PREFIX}{with_extras.id}"
    # Dated the purchase date's start in Switzerland (15 March: CET, UTC+1).
    assert line.occurred_at == dt.datetime(2026, 3, 14, 23, 0, tzinfo=dt.UTC)

    # The margin's basis is what it was: purchase price + lines = the old figure.
    for item, old_figure in ((with_extras, "30800.00"), (same_as_price, "20000.00"), (below_price, "9500.00")):
        db_session.refresh(item)
        assert item.purchase_price + _landed(db_session, item) == Decimal(old_figure)
    db_session.refresh(no_figure)
    assert _landed(db_session, no_figure) == 0

    # «Einkauf stornieren» reverses the migrated line, as it cleared the figure.
    db_session.refresh(with_extras)
    storno_purchase(db_session, item=with_extras, data=PurchaseStornoRequest(reason="Test"), actor_id=uuid.uuid4())
    db_session.commit()
    assert _landed(db_session, with_extras) == 0
    db_session.close()

    _run(engine, _MIGRATION.downgrade)

    figures = _figures(engine)
    assert figures[with_extras.id] is None  # reversed with its purchase
    assert figures[same_as_price.id] is None  # no line was written: the old figure equalled the price
    assert figures[below_price.id] == Decimal("9500.00")
    assert figures[never_bought.id] == Decimal("400.00")
    assert figures[no_figure.id] is None
    with engine.connect() as conn:
        left = conn.execute(
            sa.text("SELECT count(*) FROM stock_item_ledger WHERE source_ref LIKE :p OR source_ref IN"
                    " (SELECT 'storno:' || id::text FROM stock_item_ledger WHERE source_ref LIKE :p)"),
            {"p": f"{_PREFIX}%"},
        ).scalar_one()
        storno_counter_entries = conn.execute(
            sa.text("SELECT count(*) FROM stock_item_ledger WHERE category = 'landed_cost'")
        ).scalar_one()
    assert left == 0
    assert storno_counter_entries == 0
