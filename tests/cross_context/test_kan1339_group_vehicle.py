"""KAN-1339 (ADR-043 as amended): what fills Vehicle's projection of the cars a dealer group knows: the
other contexts' facts, each from its real producer; the fill for the cars from before; and the
nightly checks for what both missed. On Postgres."""

import datetime as dt
import logging
import uuid

import pytest
from sqlalchemy import delete, func, select, update

from app import group_vehicle_fill
from app.core import daily_scheduler
from app.core.consumer import consume_once
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import ReconciliationAlarm, run_reconciliation
from app.core.reconciliation_model import ReconciliationOrphan
from app.daily_job_registry import register_daily_jobs
from app.group_vehicle_fill import fill_group_vehicles, run_daily_group_vehicle_fill
from app.platform.organisation.models.dealership import Dealership
from app.vehicle import reconciliation as vehicle_reconciliation
from app.vehicle.consumers import handle_group_vehicle_message
from app.vehicle.models.group_vehicle import GroupVehicle, GroupVehicleFill
from app.vehicle.models.stock_holding import VehicleStockHolding
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services.group_vehicle import CONSUMERS, note_vehicles_known_to_groups
from app.vehicle.services.merge import merge_vehicles
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from scripts import backfill_group_vehicle
from tests.group_vehicle_facts import PRODUCERS
from tests.group_vehicle_support import projection_filled
from tests.inventory.test_inventory_invoicing_gate import _make_dealership
from tests.vin_support import unique_vin


def _pairs(db) -> set[tuple[uuid.UUID, uuid.UUID]]:
    db.expire_all()
    return {(g, v) for g, v in db.execute(select(GroupVehicle.group_id, GroupVehicle.vehicle_id))}


def _forget(db) -> None:
    """As before the projection existed: nothing in it, no fact on its way."""

    db.execute(delete(GroupVehicle))
    db.execute(delete(OutboxMessage))
    db.commit()


# --- the facts ---------------------------------------------------------------------------------


def test_every_consumed_fact_has_its_producer_here():
    assert set(PRODUCERS) == set(CONSUMERS)


@pytest.mark.parametrize("event_type", sorted(PRODUCERS))
def test_the_fact_brings_the_car_into_its_groups_list(db_session, event_type):
    garage = _make_dealership(db_session)
    fact = PRODUCERS[event_type](db_session, garage)
    db_session.execute(delete(GroupVehicle))
    db_session.commit()
    message = db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == event_type, OutboxMessage.payload["vehicleId"].as_string() == str(fact.vehicle_id)
        )
    ).one()

    applied = consume_once(
        db_session, message=message, consumer_name=CONSUMERS[event_type], handler=handle_group_vehicle_message
    )

    assert applied
    assert _pairs(db_session) == {(garage.dealer_group_id, fact.vehicle_id)}


def test_a_trade_in_saved_again_with_the_same_car_states_nothing_new(db_session):
    from app.sales.models.offer import SalesOffer
    from app.sales.services.trade_in import set_trade_in

    garage = _make_dealership(db_session)
    event_type = "sales.offer.trade_in_vehicle_linked"
    fact = PRODUCERS[event_type](db_session, garage)
    offer = db_session.get(SalesOffer, fact.aggregate_id)

    set_trade_in(
        db_session, deal=offer, group_id=garage.dealer_group_id, vin=db_session.get(VehicleMdm, fact.vehicle_id).vin,
        plate=None, canton=None, vehicle_label="VW Golf Variant", contact_id=None, actor_id=uuid.uuid4(),
    )

    published = select(func.count()).select_from(OutboxMessage).where(OutboxMessage.event_type == event_type)
    assert db_session.scalar(published) == 1


def test_a_fact_naming_a_merged_record_counts_for_the_one_the_car_lives_on(db_session):
    garage = _make_dealership(db_session)
    fact = PRODUCERS["valuation.created"](db_session, garage)
    survivor = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    merge_vehicles(db_session, survivor_id=survivor.id, duplicate_id=fact.vehicle_id, actor_id=uuid.uuid4())

    message = db_session.scalars(select(OutboxMessage).where(OutboxMessage.event_type == fact.event_type)).one()
    handle_group_vehicle_message(db_session, message)
    db_session.commit()

    assert _pairs(db_session) == {(garage.dealer_group_id, survivor.id)}


# --- the fill ----------------------------------------------------------------------------------


def test_the_fill_finds_every_car_from_before_the_facts_were_consumed(db_session):
    """Two groups, every kind of row each: each group gets its own cars, never the other's."""

    garages = [_make_dealership(db_session), _make_dealership(db_session)]
    expected = {
        (garage.dealer_group_id, produce(db_session, garage).vehicle_id)
        for garage in garages
        for produce in PRODUCERS.values()
    }
    nobodys = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    _forget(db_session)

    report = fill_group_vehicles(db_session)

    assert _pairs(db_session) == expected
    assert nobodys.id not in {vehicle_id for _group, vehicle_id in _pairs(db_session)}
    assert (report.total, report.first) == (len(expected), True)
    assert db_session.scalars(select(GroupVehicleFill)).one().rows_added == len(expected)


def test_a_second_fill_adds_nothing_and_a_page_boundary_loses_no_car(db_session, monkeypatch):
    monkeypatch.setattr(group_vehicle_fill, "_PAGE", 2)
    garage = _make_dealership(db_session)
    expected = {(garage.dealer_group_id, PRODUCERS["valuation.created"](db_session, garage).vehicle_id) for _ in range(5)}
    _forget(db_session)

    assert fill_group_vehicles(db_session).total == 5
    assert _pairs(db_session) == expected
    assert fill_group_vehicles(db_session).total == 0
    assert db_session.scalar(select(func.count()).select_from(GroupVehicleFill)) == 1


def test_a_sold_car_stays_one_the_group_knows(db_session):
    garage = _make_dealership(db_session)
    fact = PRODUCERS["inventory.pipeline_vehicle.vin_assigned"](db_session, garage)
    from app.inventory.models.stock_item import StockItem

    db_session.execute(update(StockItem).values(left_stock_at=dt.datetime.now(dt.UTC)))
    db_session.execute(delete(VehicleStockHolding))
    _forget(db_session)

    fill_group_vehicles(db_session)

    assert _pairs(db_session) == {(garage.dealer_group_id, fact.vehicle_id)}


def test_the_fill_moves_a_row_a_merge_missed(db_session):
    """Written by a transaction that read the record before its merge and committed after it."""

    group_id = _make_dealership(db_session).dealer_group_id
    duplicate, middle, survivor = (
        create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None) for _ in range(3)
    )
    merge_vehicles(db_session, survivor_id=middle.id, duplicate_id=duplicate.id, actor_id=uuid.uuid4())
    merge_vehicles(db_session, survivor_id=survivor.id, duplicate_id=middle.id, actor_id=uuid.uuid4())
    db_session.add(GroupVehicle(group_id=group_id, vehicle_id=duplicate.id))
    db_session.commit()

    fill_group_vehicles(db_session)

    assert _pairs(db_session) == {(group_id, survivor.id)}


def test_the_script_writes_nothing_without_commit(db_session, engine):
    from sqlalchemy.orm import sessionmaker

    garage = _make_dealership(db_session)
    fact = PRODUCERS["valuation.created"](db_session, garage)
    _forget(db_session)
    sessions = sessionmaker(bind=engine)

    dry = backfill_group_vehicle.backfill(commit=False, session_factory=sessions)
    assert dry.total == 1
    assert _pairs(db_session) == set()
    assert db_session.scalar(select(func.count()).select_from(GroupVehicleFill)) == 0

    done = backfill_group_vehicle.backfill(commit=True, session_factory=sessions)
    assert done.total == 1
    assert _pairs(db_session) == {(garage.dealer_group_id, fact.vehicle_id)}


def test_the_fill_is_a_daily_job_after_reconciliation(monkeypatch):
    monkeypatch.setattr(daily_scheduler, "_REGISTRY", {})
    register_daily_jobs()
    jobs = list(daily_scheduler._REGISTRY)
    assert jobs.index("vehicle.group_vehicles.fill") > jobs.index("reconciliation.run_all")


def test_a_car_a_later_run_adds_is_a_warning(db_session, caplog):
    garage = _make_dealership(db_session)
    with caplog.at_level(logging.INFO, logger="app.group_vehicle_fill"):
        run_daily_group_vehicle_fill(db_session)
        assert [record.levelno for record in caplog.records] == [logging.INFO]
        caplog.clear()
        PRODUCERS["valuation.created"](db_session, garage)  # its fact is never delivered
        run_daily_group_vehicle_fill(db_session)
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert "valuations: 1" in caplog.text


# --- the nightly checks ------------------------------------------------------------------------

_LABELS = {
    "inventory.pipeline_vehicle.vin_assigned": "stock item's car missing from vehicle_group_vehicle",
    "aftersales.service_order.created": "workshop order's car missing from vehicle_group_vehicle",
    "aftersales.service_order.vehicle_identified": "workshop order's car missing from vehicle_group_vehicle",
    "valuation.created": "valuation's car missing from vehicle_group_vehicle",
    "sales.offer.trade_in_vehicle_linked": "offer's trade-in car missing from vehicle_group_vehicle",
    "sales.contract.trade_in_vehicle_linked": "contract's trade-in car missing from vehicle_group_vehicle",
    "contact.vehicle_party.linked": "contact's car missing from vehicle_group_vehicle",
}


def _findings(db) -> set[str]:
    checks = [check for check in vehicle_reconciliation.CHECKS if "vehicle_group_vehicle" in check.label]
    db.execute(delete(ReconciliationOrphan))
    db.commit()
    try:
        run_reconciliation(db, context="vehicle", checks=checks)
    except ReconciliationAlarm:
        pass  # raised once the findings are stored
    return set(db.scalars(select(ReconciliationOrphan.check_label)).all())


@pytest.mark.parametrize("event_type", sorted(PRODUCERS))
def test_a_car_missing_from_its_groups_list_is_reported(db_session, monkeypatch, event_type):
    garage = _make_dealership(db_session)
    PRODUCERS[event_type](db_session, garage)
    _forget(db_session)
    monkeypatch.setattr(vehicle_reconciliation, "_OUTBOX_LAG_GRACE", dt.timedelta(0))
    assert _findings(db_session) == set(), "before the first fill every car is missing: nothing to report"

    projection_filled(db_session)
    _age_every_owner_row(db_session)
    assert _findings(db_session) == {_LABELS[event_type]}

    fill_group_vehicles(db_session)
    assert _findings(db_session) == set()


def test_a_row_naming_a_merged_record_or_an_unknown_group_is_reported(db_session):
    duplicate, survivor = (create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None) for _ in range(2))
    merge_vehicles(db_session, survivor_id=survivor.id, duplicate_id=duplicate.id, actor_id=uuid.uuid4())
    db_session.execute(update(VehicleMdm).values(updated_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)))
    db_session.add(GroupVehicle(group_id=_make_dealership(db_session).dealer_group_id, vehicle_id=duplicate.id))
    note_vehicles_known_to_groups(db_session, [(uuid.uuid4(), survivor.id)])
    db_session.commit()

    assert _findings(db_session) == {
        "vehicle_group_vehicle names a merged vehicle_mdm record",
        "vehicle_group_vehicle.group_id -> dealer_group.id",
    }


def _age_every_owner_row(db) -> None:
    from app.aftersales.models.service_order import ServiceOrder
    from app.contact.models.vehicle_party import VehicleParty
    from app.inventory.models.stock_item import StockItem
    from app.sales.models.contract import SalesContract
    from app.sales.models.offer import SalesOffer
    from app.valuation.models.valuation import Valuation

    long_ago = dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)
    for model in (StockItem, ServiceOrder, Valuation, SalesOffer, SalesContract, VehicleParty):
        db.execute(update(model).values(updated_at=long_ago))
    db.commit()


def test_a_betrieb_that_does_not_exist_notes_nothing(db_session):
    from app.vehicle.services.group_vehicle import note_betrieb_knows

    car = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)

    assert note_betrieb_knows(db_session, tenant_id=uuid.uuid4(), vehicle_id=car.id) is False
    assert db_session.scalar(select(func.count()).select_from(Dealership)) == 0
    assert _pairs(db_session) == set()
