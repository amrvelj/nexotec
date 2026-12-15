"""KAN-707: Vehicle 360's stock-holding read and «Einkauf stornieren»'s invoice-request read find
an unpublished outbox fact through a partial expression index, not by scanning every fact of
their event type ever written (`app/core/unpublished_facts.py`, core migration 7b3e91c4d2a6).

Each test seeds thousands of published facts and a few pending and dead ones, captures the
statement the read really sends, and asks Postgres for its plan — as a one-off statement, and as
a prepared statement's generic plan, which knows no parameter's value."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import event, insert

from app.core.outbox_model import OutboxMessage, OutboxStatus
from app.inventory.models.sales_contract import InventorySalesContractBackfill
from app.inventory.services.sales_contract import INVOICE_REQUESTED, contract_with_invoice_requested
from app.vehicle.services.stock_holding import VIN_ASSIGNED, held_stock_item
from tests.migration_support import engine_for
from tests.postgres_only import POSTGRES_SQL

VIN_INDEX = "ix_outbox_message_unpublished_vin_assigned_vehicle_id"
INVOICE_INDEX = "ix_outbox_message_unpublished_invoice_requested_stock_item_id"
PUBLISHED_FACTS = 4000


@pytest.fixture()
def engine(engine, request):
    """The plan tests ANALYZE the outbox, which on the shared schema has it rebuilt before the
    next test (tests/conftest.py), so such a test asks for `migrated_database` and runs on a
    migrated database of its own, emptied as the shared one is (KAN-1122); the other tests keep
    the shared schema."""

    with engine_for(request, engine) as chosen:
        yield chosen


@pytest.fixture()
def migrated_database():
    """Asked for by a test that runs DDL: it runs on a migrated copy (`engine`)."""


def _seed(db_session, *, event_type: str, key: str, tenant_id: uuid.UUID) -> uuid.UUID:
    """Published facts of `event_type` for other ids, a pending and a dead one naming the id
    returned, and a pending one of another event type naming it too."""

    now = dt.datetime.now(dt.UTC)
    target = uuid.uuid4()

    def row(status: OutboxStatus, payload_id: uuid.UUID, kind: str = event_type) -> dict:
        return {
            "id": uuid.uuid4(), "event_type": kind, "event_version": 1, "occurred_at": now,
            "tenant_id": tenant_id, "producer": "test", "aggregate_type": "test", "aggregate_id": uuid.uuid4(),
            "correlation_id": uuid.uuid4(), "payload": {key: str(payload_id)}, "status": status.value,
            "attempts": 0, "next_attempt_at": now, "created_at": now,
        }

    rows = [row(OutboxStatus.PUBLISHED, uuid.uuid4()) for _ in range(PUBLISHED_FACTS)]
    rows += [row(OutboxStatus.PENDING, target), row(OutboxStatus.DEAD, target), row(OutboxStatus.PENDING, target, "x.y.z")]
    db_session.execute(insert(OutboxMessage.__table__), rows)
    db_session.commit()
    db_session.connection().exec_driver_sql("ANALYZE outbox_message")
    db_session.commit()
    return target


def _statements(db_session, read) -> list[tuple[str, dict]]:
    """The statements the read sends that select from outbox_message, with their parameters."""

    seen: list[tuple[str, dict]] = []
    engine = db_session.get_bind()

    def capture(conn, cursor, statement, parameters, context, executemany):
        if "FROM outbox_message" in statement:
            seen.append((statement, dict(parameters or {})))

    event.listen(engine, "before_cursor_execute", capture)
    try:
        read()
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert seen, "the read sent no statement over outbox_message"
    return seen


def _index_names(plan) -> set[str]:
    names: set[str] = set()
    stack = [plan]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if "Index Name" in node:
                names.add(node["Index Name"])
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return names


def _plan_indexes(db_session, statement: str, parameters: dict, *, generic: bool) -> set[str]:
    connection = db_session.connection()
    if generic:
        connection.exec_driver_sql("SET plan_cache_mode = force_generic_plan")
    try:
        (plan,) = connection.exec_driver_sql("EXPLAIN (FORMAT JSON) " + statement, parameters).scalar_one()
        if not generic:
            return _index_names(plan)
        # A generic plan, as a prepared statement's: the parameters are $n the planner cannot read.
        names = sorted(parameters)
        numbered = statement
        for position, name in enumerate(names, start=1):
            numbered = numbered.replace(f"%({name})s", f"${position}")
        connection.exec_driver_sql(f"PREPARE kan707 AS {numbered}")
        values = ", ".join("NULL" for _ in names)
        explained = connection.exec_driver_sql(
            f"EXPLAIN (FORMAT JSON) EXECUTE kan707({values})" if names else "EXPLAIN (FORMAT JSON) EXECUTE kan707"
        ).scalar_one()
        connection.exec_driver_sql("DEALLOCATE kan707")
        return _index_names(explained)
    finally:
        connection.exec_driver_sql("RESET plan_cache_mode")
        db_session.rollback()


@POSTGRES_SQL
def test_the_stock_holding_read_finds_an_unapplied_vin_assigned_fact_by_its_index(db_session, migrated_database):
    tenant_id = uuid.uuid4()
    vehicle_id = _seed(db_session, event_type=VIN_ASSIGNED, key="vehicleId", tenant_id=tenant_id)

    statements = _statements(db_session, lambda: held_stock_item(db_session, tenant_id=tenant_id, vehicle_id=vehicle_id))

    (statement, parameters), *_ = [s for s in statements if "vehicleId" in s[0]]
    assert "'vehicleId'" in statement and f"'{VIN_ASSIGNED}'" in statement and "'published'" in statement
    assert VIN_INDEX in _plan_indexes(db_session, statement, parameters, generic=False)
    assert VIN_INDEX in _plan_indexes(db_session, statement, parameters, generic=True)


@POSTGRES_SQL
def test_the_invoice_request_read_finds_an_unapplied_fact_by_its_index_once_the_backfill_is_recorded(db_session, migrated_database):
    tenant_id = uuid.uuid4()
    stock_item_id = _seed(db_session, event_type=INVOICE_REQUESTED, key="stockItemId", tenant_id=tenant_id)
    db_session.add(InventorySalesContractBackfill(contracts_read=0, rows_written=0))
    db_session.commit()

    statements = _statements(
        db_session, lambda: contract_with_invoice_requested(db_session, tenant_id=tenant_id, stock_item_id=stock_item_id)
    )

    (statement, parameters), *_ = [s for s in statements if "stockItemId" in s[0]]
    assert "'stockItemId'" in statement and f"'{INVOICE_REQUESTED}'" in statement and "'published'" in statement
    assert INVOICE_INDEX in _plan_indexes(db_session, statement, parameters, generic=False)
    assert INVOICE_INDEX in _plan_indexes(db_session, statement, parameters, generic=True)


def _one_fact(db_session, *, event_type: str, key: str, target: uuid.UUID, status: OutboxStatus, tenant_id) -> uuid.UUID:
    now = dt.datetime.now(dt.UTC)
    aggregate_id = uuid.uuid4()
    db_session.execute(
        insert(OutboxMessage.__table__),
        [{
            "id": uuid.uuid4(), "event_type": event_type, "event_version": 1, "occurred_at": now,
            "tenant_id": tenant_id, "producer": "test", "aggregate_type": "test", "aggregate_id": aggregate_id,
            "correlation_id": uuid.uuid4(), "payload": {key: str(target)}, "status": status.value,
            "attempts": 0, "next_attempt_at": now, "created_at": now,
        }],
    )
    db_session.commit()
    return aggregate_id


# (status, event type) of the one fact naming the id, and whether the read must count it.
_CASES = [
    pytest.param(OutboxStatus.PENDING, None, True, id="pending"),
    pytest.param(OutboxStatus.DEAD, None, True, id="dead"),
    pytest.param(OutboxStatus.PUBLISHED, None, False, id="published"),
    pytest.param(OutboxStatus.PENDING, "inventory.stock_item.added", False, id="another-event-type"),
]


@POSTGRES_SQL
@pytest.mark.parametrize(("status", "other_type", "counts"), _CASES)
def test_the_stock_holding_read_keeps_its_meaning(db_session, status, other_type, counts):
    """The indexed shape keeps the read's meaning: a pending or dead-lettered fact of its own event
    type counts, a published one or another event type's does not (ADR-160's fail-safe)."""

    tenant_id, vehicle_id = uuid.uuid4(), uuid.uuid4()
    stock_item_id = _one_fact(
        db_session, event_type=other_type or VIN_ASSIGNED, key="vehicleId", target=vehicle_id, status=status,
        tenant_id=tenant_id,
    )

    held = held_stock_item(db_session, tenant_id=tenant_id, vehicle_id=vehicle_id)

    assert (held.stock_item_id if held else None) == (stock_item_id if counts else None)


@POSTGRES_SQL
@pytest.mark.parametrize(("status", "other_type", "counts"), _CASES)
def test_the_invoice_request_read_keeps_its_meaning_once_the_backfill_is_recorded(
    db_session, status, other_type, counts
):
    tenant_id, stock_item_id = uuid.uuid4(), uuid.uuid4()
    db_session.add(InventorySalesContractBackfill(contracts_read=0, rows_written=0))
    db_session.commit()
    contract_id = _one_fact(
        db_session, event_type=other_type or INVOICE_REQUESTED, key="stockItemId", target=stock_item_id,
        status=status, tenant_id=tenant_id,
    )

    found = contract_with_invoice_requested(db_session, tenant_id=tenant_id, stock_item_id=stock_item_id)

    assert found == (str(contract_id) if counts else None)
