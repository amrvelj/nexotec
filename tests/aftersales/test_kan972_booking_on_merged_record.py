"""KAN-972 — a booking written after a vehicle merge carries the record the car lives on.

`aftersales.vehicle_merged` (moves the orders) and `planning.bookings_on_vehicle_merged` (moves the
bookings, KAN-939) consume `vehicle.vehicle_mdm.merged` in no fixed order. When Planning's ran first,
an order still naming the merged record booked work — and the planner's follow of a clock start —
on that record, and nothing moved it again (the same-car rule then saw two cars). Aftersales now
hands the planner the live record (`service_order.live_planner_car_id`). On Postgres, through the API.
"""

import uuid

from sqlalchemy import select

from app.aftersales.models.service_order import ServiceOrder
from app.core.outbox_model import OutboxMessage
from app.planning_vehicle_merge import move_planner_bookings_on_vehicle_merged
from app.vehicle.services.merge import MERGED_EVENT, merge_vehicles
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.aftersales import test_kan814_follow_start as follow_start
from tests.aftersales.test_kan814_follow_start import _book, _follows, _labour, _order, _start, _user, _work, at
from tests.aftersales.test_kan814_follow_start import _ok as ok
from tests.vin_support import unique_vin

# The fixtures of the KAN-814 follow tests, used here as they are.
betrieb = follow_start.betrieb
planner = follow_start.planner
clock_at = follow_start.clock_at
session_factory = follow_start.session_factory


def _merge_the_orders_car_away(db, order: dict) -> uuid.UUID:
    """The order's car is merged into another record; Planning's consumer runs (nothing of this
    order is booked yet), Aftersales' has not: the order still names the merged record."""

    merged_id = db.scalar(select(ServiceOrder.vehicle_id).where(ServiceOrder.id == uuid.UUID(order["id"])))
    survivor = create_vehicle_mdm(db, vin=unique_vin(), catalogue_variant_id=None)
    db.commit()
    merge_vehicles(db, survivor_id=survivor.id, duplicate_id=merged_id, actor_id=uuid.uuid4())
    db.commit()
    fact = db.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == MERGED_EVENT, OutboxMessage.aggregate_id == merged_id)
    ).one()
    move_planner_bookings_on_vehicle_merged(db, fact)
    db.commit()
    db.expire_all()
    assert db.scalar(select(ServiceOrder.vehicle_id).where(ServiceOrder.id == uuid.UUID(order["id"]))) == merged_id
    return survivor.id


def test_work_booked_on_an_order_still_naming_a_merged_record_carries_the_live_record(
    client, db_session, betrieb, planner
):
    order = _order(client, db_session, betrieb)
    survivor_id = _merge_the_orders_car_away(db_session, order)

    _book(client, betrieb, order, planner.lift_1, [planner.lea], at(9), at(10))

    (work,) = _work(db_session, order)
    assert work.vehicle is not None and work.vehicle.id == survivor_id


def test_a_clock_start_on_an_order_still_naming_a_merged_record_follows_on_the_live_record(
    client, db_session, betrieb, planner, clock_at
):
    lea = _user(db_session, planner.lea)
    order = _order(client, db_session, betrieb)
    survivor_id = _merge_the_orders_car_away(db_session, order)

    ok(_start(client, betrieb, lea, _labour(order)[0]["id"]), 201)

    (follow,) = _follows(db_session)
    assert follow.vehicle_id == survivor_id
    assert all(record.vehicle is not None and record.vehicle.id == survivor_id for record in _work(db_session, order))
