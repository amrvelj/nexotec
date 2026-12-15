"""KAN-1081: Carmarket and Autolina are retired from the API's channel enum.

- a route for either channel is refused (422: the path's channel is no member);
- inventory migration `5427890e6bf8` audits and deletes every listing and due
  feed of the two channels, keeps AutoScout24's, and narrows both CHECK
  constraints — run here for real on seeded rows (`migrations-scripts.md`: a
  data step is proven by a run and a query). The schema is at the heads (a
  migrated copy of the test's own, KAN-1122), so the migration's own `downgrade()`
  (three values allowed) runs first to let the old rows in, then `upgrade()` (the
  `test_kan718_*` pattern).
"""

import datetime as dt
import importlib.util
import json
import pathlib
import uuid

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.exc import IntegrityError

from app.inventory.models.stock_item_publishing import MarketplaceChannel
from app.inventory.services.publishing import publish
from tests.inventory.test_inventory_marketplace_transmission import _make_ready_item
from tests.migration_support import engine_for
from tests.postgres_only import POSTGRES_SQL
from tests.sales.test_sales_manual_configuration_link import _dealership

_VERSIONS = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions" / "inventory"
_AS24 = MarketplaceChannel.AUTOSCOUT24


def _load():
    (path,) = sorted(_VERSIONS.glob("5427890e6bf8_*.py"))
    spec = importlib.util.spec_from_file_location("kan1081_retire_channels", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_MIGRATION = _load()


@pytest.fixture()
def engine(engine, request):
    """The migration tests run its downgrade() and upgrade(): DDL. On the shared schema, DDL has
    it rebuilt before the next test (tests/conftest.py), so such a test asks for
    `migrated_database` and runs on a migrated database of its own, emptied as the shared one is
    (KAN-1122); the other tests keep the shared schema."""

    with engine_for(request, engine) as chosen:
        yield chosen


@pytest.fixture()
def migrated_database():
    """Asked for by a test that runs DDL: it runs on a migrated copy (`engine`)."""


def _run(engine, step) -> None:
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        step()


def test_the_enum_names_autoscout24_alone():
    assert [channel.value for channel in MarketplaceChannel] == ["autoscout24"]


@pytest.mark.parametrize("channel", ["carmarket", "autolina"])
def test_a_route_for_a_retired_channel_is_refused(client, db_session, channel):
    from tests.inventory.test_inventory_idempotency import _headers, _item, _token

    token = _token()
    item = _item(client, db_session, token)
    base = f"/v1/inventory/stock-items/{item['id']}/publishing/{channel}"
    for method, path in (("get", base), ("patch", base), ("post", f"{base}/publish"), ("post", f"{base}/unpublish")):
        kwargs = {"json": {"bemerkungen": "x"}} if method == "patch" else {}
        response = getattr(client, method)(path, headers={**_headers(token), "If-Match": "1"}, **kwargs)
        assert response.status_code == 422, (method, path, response.status_code)
    # And AutoScout24's still answers.
    assert client.get(f"/v1/inventory/stock-items/{item['id']}/publishing/autoscout24", headers=_headers(token)).status_code == 200


def _copy_as(engine, publishing_id: uuid.UUID, channel: str, state: str) -> uuid.UUID:
    """A row of a retired channel, as the API wrote them before KAN-1081: a copy of an AutoScout24 row."""

    columns = [c["name"] for c in sa.inspect(engine).get_columns("stock_item_publishing") if c["name"] not in ("id", "channel", "state")]
    new_id = uuid.uuid4()
    listed = ", ".join(f'"{name}"' for name in columns)
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                f"INSERT INTO stock_item_publishing (id, channel, state, {listed}) "
                f"SELECT :id, :channel, :state, {listed} FROM stock_item_publishing WHERE id = :source"
            ),
            {"id": new_id, "channel": channel, "state": state, "source": publishing_id},
        )
    return new_id


@POSTGRES_SQL
def test_the_migration_audits_and_deletes_the_retired_channels_rows(db_session, engine, migrated_database):
    dealership = _dealership(db_session)
    item = _make_ready_item(db_session, dealership.id, vin="WVWZZZ1KZAW108101")
    kept = publish(db_session, item=item, channel=_AS24, actor_id=uuid.uuid4()).id
    db_session.commit()
    _run(engine, _MIGRATION.downgrade)  # the three-value constraints, as before KAN-1081
    carmarket = _copy_as(engine, kept, "carmarket", "published")
    autolina = _copy_as(engine, kept, "autolina", "not_published")
    now = dt.datetime.now(dt.UTC)
    with engine.begin() as conn:
        for channel in ("carmarket", "autoscout24"):
            conn.execute(
                sa.text(
                    "INSERT INTO inventory_marketplace_feed_due (id, tenant_id, channel, first_change_at, last_change_at,"
                    " due_at, changes, attempts, created_at, updated_at)"
                    " VALUES (:id, :tenant, :channel, :now, :now, :now, 1, 0, :now, :now)"
                ),
                {"id": uuid.uuid4(), "tenant": dealership.id, "channel": channel, "now": now},
            )

    _run(engine, _MIGRATION.upgrade)

    with engine.connect() as conn:
        listings = conn.execute(sa.text("SELECT id, channel FROM stock_item_publishing")).all()
        due = conn.execute(sa.text("SELECT channel FROM inventory_marketplace_feed_due")).scalars().all()
        audits = conn.execute(
            sa.text(
                "SELECT entity_id, tenant_id, action, actor_id, before, reason FROM audit_event"
                " WHERE entity_type = 'stock_item_publishing' AND action = 'channel_retired' ORDER BY entity_id"
            )
        ).mappings().all()
    assert [(uuid.UUID(str(row.id)), row.channel) for row in listings] == [(kept, "autoscout24")]
    assert due == ["autoscout24"]
    assert {uuid.UUID(str(a["entity_id"])) for a in audits} == {carmarket, autolina}
    for audit in audits:
        before = audit["before"] if isinstance(audit["before"], dict) else json.loads(audit["before"])
        assert uuid.UUID(str(audit["tenant_id"])) == dealership.id and audit["actor_id"] is None
        assert before["stock_item_id"] == str(item.id)
        assert before["channel"] == ("carmarket" if uuid.UUID(str(audit["entity_id"])) == carmarket else "autolina")
        assert "KAN-1081" in audit["reason"]

    # The narrowed constraints refuse a retired channel from now on.
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(sa.text("UPDATE stock_item_publishing SET channel = 'autolina' WHERE id = :id"), {"id": kept})


@POSTGRES_SQL
def test_with_no_retired_rows_the_migration_changes_no_listing(db_session, engine, migrated_database):
    dealership = _dealership(db_session)
    item = _make_ready_item(db_session, dealership.id, vin="WVWZZZ1KZAW108102")
    kept = publish(db_session, item=item, channel=_AS24, actor_id=uuid.uuid4()).id
    db_session.commit()

    _run(engine, _MIGRATION.downgrade)
    _run(engine, _MIGRATION.upgrade)

    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT id FROM stock_item_publishing")).scalars().all() == [kept]
        assert conn.execute(
            sa.text("SELECT count(*) FROM audit_event WHERE action = 'channel_retired'")
        ).scalar_one() == 0


@pytest.mark.parametrize(
    "event_type", ["inventory.stock_item.published", "inventory.stock_item.unpublished", "inventory.stock_item.listing_changed"]
)
def test_a_message_written_for_a_retired_channel_is_skipped_not_a_dead_letter(db_session, event_type, caplog):
    """An outbox message from before KAN-1081 naming Carmarket is replayed: the consumer skips it, logged."""

    from app.core.base import utcnow
    from app.core.outbox_model import OutboxMessage, OutboxStatus
    from app.core.uuid7 import uuid7
    from app.inventory import consumers

    handler = {
        "inventory.stock_item.published": consumers.handle_stock_item_published_message,
        "inventory.stock_item.unpublished": consumers.handle_stock_item_unpublished_message,
        "inventory.stock_item.listing_changed": consumers.handle_stock_item_listing_changed_message,
    }[event_type]
    message = OutboxMessage(
        id=uuid7(), event_type=event_type, event_version=1, occurred_at=utcnow(), tenant_id=uuid.uuid4(),
        producer="inventory", aggregate_type="stock_item", aggregate_id=uuid.uuid4(), correlation_id=uuid7(),
        causation_id=None, payload={"channel": "carmarket"}, status=OutboxStatus.PENDING, attempts=0,
        next_attempt_at=utcnow(),
    )
    with caplog.at_level("WARNING", logger="app.inventory.consumers"):
        handler(db_session, message)  # raises nothing
    assert any("retired channel" in record.getMessage() for record in caplog.records)
