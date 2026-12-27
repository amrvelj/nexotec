"""KAN-1112 (ADR-NEW-1112): each sort of the list «Fahrzeuge» is one read of its own index, from the
first row, in both directions, for the caller's group alone; and stays so while a fact is pending, when
a few cars are worked out live and merged in. On Postgres: it reads the plans of the list's own statements."""

import datetime as dt
import json
import os
import uuid

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.outbox import OutboxEvent, publish
from app.vehicle.models.group_vehicle import INDEXED_SORTS
from app.vehicle.services.group_vehicle import CONSUMERS, PARTY_LINKED, note_group_knows
from app.vehicle.services.vehicle_grid import VEHICLE_COLUMNS
from app.vehicle.services.vehicle_history import OdometerSource, record_odometer_reading
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.group_vehicle_support import projection_filled
from tests.inventory.test_inventory_invoicing_gate import _make_dealership
from tests.vehicle.test_kan1112_list_read_model import _items
from tests.vin_support import unique_vin

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="reads Postgres plans (ADR-011)")

# The field a user sorts by -> the value on the row it is ordered by.
SORTED_BY = {
    spec.api_name: (spec.sort_column if spec.sort_column is not None else spec.column).key for spec in VEHICLE_COLUMNS
}


@pytest.fixture
def garage(db_session):
    """A group with a few cars, another group's car it does not know, and the first fill recorded."""

    ours, theirs = _make_dealership(db_session), _make_dealership(db_session)
    for number in range(4):
        car = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
        note_group_knows(db_session, group_id=(ours if number else theirs).dealer_group_id, vehicle_id=car.id)
        record_odometer_reading(
            db_session, vehicle_id=car.id, value=10_000 * number, reading_date=dt.date(2026, 1, 1),
            source=OdometerSource.MANUAL, recording_tenant_id=ours.id if number else theirs.id, commit=False,
        )
    projection_filled(db_session)
    return ours, car


def _page_plan(client, engine, garage, sort: str) -> list[dict]:
    """The nodes of the plan of the statement that reads the page, from the top, when Postgres may
    neither sort nor read a table whole unless it has to."""

    statements: list[tuple[str, object]] = []

    def keep(_conn, _cursor, statement, parameters, *_rest):
        if "ORDER BY" in statement and "vehicle_group_vehicle" in statement and "LIMIT" in statement:
            statements.append((statement, parameters))

    event.listen(engine, "before_cursor_execute", keep)
    try:
        _items(client, garage, sort=sort, limit=100)
    finally:
        event.remove(engine, "before_cursor_execute", keep)
    statement, parameters = statements[-1]
    with Session(engine) as db:
        connection = db.connection()
        for setting in ("enable_sort", "enable_incremental_sort", "enable_seqscan", "enable_bitmapscan"):
            connection.exec_driver_sql(f"SET LOCAL {setting} = off")
        plan = connection.exec_driver_sql(f"EXPLAIN (FORMAT JSON) {statement}", parameters).scalar_one()
        db.rollback()
    plan = json.loads(plan) if isinstance(plan, str) else plan
    nodes, waiting = [], [plan[0]["Plan"]]
    while waiting:
        node = waiting.pop(0)
        nodes.append(node)
        waiting = [*node.get("Plans", []), *waiting]
    return nodes


def test_every_sort_of_the_list_has_its_indexes():
    assert set(SORTED_BY.values()) == set(INDEXED_SORTS)


@pytest.mark.parametrize("direction", ["asc", "desc"])
@pytest.mark.parametrize("field", sorted(SORTED_BY))
def test_a_sort_reads_its_index_and_sorts_nothing(client, engine, garage, field, direction):
    nodes = _page_plan(client, engine, garage[0], f"{field}:{direction}")

    index = f"ix_vehicle_group_vehicle_{SORTED_BY[field]}_{direction}"
    [read] = [node for node in nodes if node.get("Index Name") == index]
    assert "group_id" in read["Index Cond"]
    assert not [node["Node Type"] for node in nodes if "Sort" in node["Node Type"]]


@pytest.mark.parametrize("sort", ["make:asc", "make:desc", "plate:desc", "mileage:asc", "vehicleNumber:asc", "updatedAt:desc"])
def test_a_pending_fact_is_merged_into_the_index_order(client, db_session, engine, garage, sort):
    """Staging runs no worker, so a fact is always pending there: the group's stored cars are still read
    in the index's order, and only the cars worked out live are sorted."""

    ours, _car = garage
    new = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    assert PARTY_LINKED in CONSUMERS
    publish(db_session, OutboxEvent(
        event_type=PARTY_LINKED, tenant_id=ours.dealer_group_id, producer="contact", aggregate_type="vehicle_party",
        aggregate_id=uuid.uuid4(), payload={"vehicleId": str(new.id)},
    ))
    db_session.commit()
    assert str(new.id) in {item["id"] for item in _items(client, ours)}

    nodes = _page_plan(client, engine, ours, sort)

    field, direction = sort.split(":")
    [merge] = [node for node in nodes if node["Node Type"] == "Merge Append"]
    stored, live = merge["Plans"]
    assert stored["Index Name"] == f"ix_vehicle_group_vehicle_{SORTED_BY[field]}_{direction}"
    assert "group_id" in stored["Index Cond"]
    above = nodes[: nodes.index(merge)]
    assert not [node["Node Type"] for node in above if "Sort" in node["Node Type"]]
    assert live["Node Type"] == "Sort"
