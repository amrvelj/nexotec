"""KAN-939 — the planner's bookings follow the car, and only the car.

1. `planning.order_bookings_on_vehicle_identified` moved every booking of the order that carried
   *another* car, with no «from»: a later writer re-identifying an order would move bookings it
   should not. The fact now names the car the order left (`fromCarId`), and only those move.
2. A vehicle merge did not move Planning's bookings: a booking kept naming the merged duplicate.
   `planning.bookings_on_vehicle_merged` (composed in `app/planning_vehicle_merge.py`) moves them to
   the record the car lives on, a merge delivered out of order included. On Postgres.
"""

import datetime as dt
import uuid

from sqlalchemy import select

from app.core.base import utcnow
from app.core.consumer import consume_once
from app.core.outbox_model import OutboxMessage
from app.core.uuid7 import uuid7
from app.planning.consumers import ORDER_VEHICLE_IDENTIFIED_CONSUMER_NAME, handle_order_vehicle_identified_message
from app.planning.models.booking import Booking, BookingKind, BookingStatus
from app.planning_vehicle_merge import CONSUMER_NAME as MERGED_CONSUMER
from app.planning_vehicle_merge import move_planner_bookings_on_vehicle_merged
from app.vehicle.services.merge import MERGED_EVENT, merge_vehicles
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from app.worker import register_handlers
from tests.cross_context.test_consumer_redelivery_idempotency import _RecordingTransport
from tests.postgres_only import ROW_LOCKS
from tests.vin_support import unique_vin


def _booking(db, *, tenant_id: uuid.UUID, reference_id: uuid.UUID, car_id: uuid.UUID) -> Booking:
    now = utcnow()
    booking = Booking(
        tenant_id=tenant_id, kind=BookingKind.DROP_OFF, status=BookingStatus.BOOKED,
        starts_at=now + dt.timedelta(days=2), ends_at=now + dt.timedelta(days=2, minutes=30),
        reference_type="aftersales.order", reference_id=reference_id, reference_label="SA-1",
        reference_label_refreshed_at=now, vehicle_id=car_id, vehicle_label="VW Golf",
        vehicle_label_refreshed_at=now,
    )
    db.add(booking)
    db.commit()
    return booking


def _car_of(db, booking_id: uuid.UUID) -> uuid.UUID | None:
    db.expire_all()
    return db.get(Booking, booking_id).vehicle_id


def _identified(*, tenant_id, order_id, vehicle_id, from_car_id) -> OutboxMessage:
    return OutboxMessage(
        id=uuid7(), event_type="aftersales.service_order.vehicle_identified", tenant_id=tenant_id,
        aggregate_type="service_order", aggregate_id=order_id, producer="aftersales",
        payload={"vehicleId": str(vehicle_id), "vehicleLabel": "VW Golf · WVW", "fromCarId": str(from_car_id)},
    )


def test_the_identified_fact_moves_only_the_bookings_carrying_the_car_the_order_left(db_session):
    tenant_id, order_id = uuid.uuid4(), uuid.uuid4()
    configuration_id, other_car_id, record_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    on_configuration = _booking(db_session, tenant_id=tenant_id, reference_id=order_id, car_id=configuration_id)
    on_other_car = _booking(db_session, tenant_id=tenant_id, reference_id=order_id, car_id=other_car_id)

    handle_order_vehicle_identified_message(
        db_session,
        _identified(tenant_id=tenant_id, order_id=order_id, vehicle_id=record_id, from_car_id=configuration_id),
    )
    db_session.commit()

    assert _car_of(db_session, on_configuration.id) == record_id
    assert _car_of(db_session, on_other_car.id) == other_car_id  # not the car the order left: untouched


def test_a_corrected_vin_moves_the_bookings_of_every_car_the_order_named_and_no_other(db_session):
    """KAN-935: `formerCarIds` — the correction may be delivered before the entry's own fact, while the
    bookings still carry the configuration; the entry's fact then finds none left on it."""

    tenant_id, order_id = uuid.uuid4(), uuid.uuid4()
    configuration_id, wrong_id, corrected_id, other_car_id = (uuid.uuid4() for _ in range(4))
    waiting, moved, other = (
        _booking(db_session, tenant_id=tenant_id, reference_id=order_id, car_id=car_id)
        for car_id in (configuration_id, wrong_id, other_car_id)
    )
    correction = _identified(tenant_id=tenant_id, order_id=order_id, vehicle_id=corrected_id, from_car_id=wrong_id)
    correction.payload["formerCarIds"] = [str(configuration_id), str(wrong_id)]
    entry = _identified(tenant_id=tenant_id, order_id=order_id, vehicle_id=wrong_id, from_car_id=configuration_id)

    for message in (correction, entry):
        handle_order_vehicle_identified_message(db_session, message)
    db_session.commit()

    assert [_car_of(db_session, b.id) for b in (waiting, moved, other)] == [corrected_id, corrected_id, other_car_id]


def test_a_fact_from_before_kan939_without_a_from_still_moves_the_orders_bookings(db_session):
    tenant_id, order_id, configuration_id, record_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    booking = _booking(db_session, tenant_id=tenant_id, reference_id=order_id, car_id=configuration_id)
    message = _identified(tenant_id=tenant_id, order_id=order_id, vehicle_id=record_id, from_car_id=configuration_id)
    del message.payload["fromCarId"]

    handle_order_vehicle_identified_message(db_session, message)
    db_session.commit()

    assert _car_of(db_session, booking.id) == record_id


def _merge(db, *, duplicate_id, survivor_id) -> OutboxMessage:
    merge_vehicles(db, survivor_id=survivor_id, duplicate_id=duplicate_id, actor_id=uuid.uuid4())
    db.commit()
    return db.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == MERGED_EVENT, OutboxMessage.aggregate_id == duplicate_id)
    ).one()


def _deliver(db, message) -> bool:
    return consume_once(db, message=message, consumer_name=MERGED_CONSUMER, handler=move_planner_bookings_on_vehicle_merged)


def test_both_consumers_are_registered():
    transport = _RecordingTransport()
    register_handlers(transport)
    assert transport.registrations[MERGED_CONSUMER][0] == MERGED_EVENT
    assert transport.registrations[ORDER_VEHICLE_IDENTIFIED_CONSUMER_NAME][0] == (
        "aftersales.service_order.vehicle_identified"
    )


def test_a_vehicle_merge_moves_the_bookings_of_the_merged_record_in_every_betrieb(db_session):
    survivor = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    duplicate = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    here = _booking(db_session, tenant_id=uuid.uuid4(), reference_id=uuid.uuid4(), car_id=duplicate.id)
    there = _booking(db_session, tenant_id=uuid.uuid4(), reference_id=uuid.uuid4(), car_id=duplicate.id)
    elsewhere = _booking(db_session, tenant_id=uuid.uuid4(), reference_id=uuid.uuid4(), car_id=uuid.uuid4())

    message = _merge(db_session, duplicate_id=duplicate.id, survivor_id=survivor.id)
    assert _deliver(db_session, message) is True

    assert _car_of(db_session, here.id) == survivor.id
    assert _car_of(db_session, there.id) == survivor.id
    assert _car_of(db_session, elsewhere.id) != survivor.id

    assert _deliver(db_session, message) is False  # redelivery: skipped by eventId
    move_planner_bookings_on_vehicle_merged(db_session, message)  # by hand: nothing left to move
    db_session.commit()
    assert _car_of(db_session, here.id) == survivor.id


def test_a_merge_delivered_after_a_later_one_lands_on_the_live_record(db_session):
    first = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    middle = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    end = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    booking = _booking(db_session, tenant_id=uuid.uuid4(), reference_id=uuid.uuid4(), car_id=first.id)

    first_into_middle = _merge(db_session, duplicate_id=first.id, survivor_id=middle.id)
    middle_into_end = _merge(db_session, duplicate_id=middle.id, survivor_id=end.id)
    assert _deliver(db_session, middle_into_end) is True
    assert _deliver(db_session, first_into_middle) is True

    assert _car_of(db_session, booking.id) == end.id


# KAN-1048: the hook waits for a FOR UPDATE that SQLite never renders, and books from a second
# session while the first holds the lock — neither exists on the fast lane.
@ROW_LOCKS
def test_a_betrieb_that_books_the_merged_record_meanwhile_is_moved_under_its_own_lock(db_session, engine, monkeypatch):
    """Review finding: the move locked the Betriebe it had found, then read every Betrieb's rows in
    one statement, so a booking another Betrieb committed just before that row read moved without
    that Betrieb's lock. The late booking is committed right before the first row read; every
    moved booking's Betrieb must have been locked."""

    from sqlalchemy import event
    from sqlalchemy.orm import Session

    from app.planning.services import bookings as bookings_service

    survivor = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    duplicate = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    first_betrieb, late_betrieb = uuid.uuid4(), uuid.uuid4()
    _booking(db_session, tenant_id=first_betrieb, reference_id=uuid.uuid4(), car_id=duplicate.id)
    message = _merge(db_session, duplicate_id=duplicate.id, survivor_id=survivor.id)

    locked: list[uuid.UUID] = []
    late: list[uuid.UUID] = []
    real_lock = bookings_service.lock_bookings

    def recording_lock(db, dealership_id):
        real_lock(db, dealership_id)
        locked.append(dealership_id)

    def meanwhile(conn, cursor, statement, parameters, context, executemany):
        if late or "FOR UPDATE" not in statement or "planning_booking" not in statement:
            return
        with Session(engine) as other:  # another Betrieb books the merged record just now
            late.append(_booking(other, tenant_id=late_betrieb, reference_id=uuid.uuid4(), car_id=duplicate.id).id)

    monkeypatch.setattr(bookings_service, "lock_bookings", recording_lock)
    event.listen(engine, "before_cursor_execute", meanwhile)
    try:
        assert _deliver(db_session, message) is True
    finally:
        event.remove(engine, "before_cursor_execute", meanwhile)

    assert late, "the hook never ran"
    assert _car_of(db_session, late[0]) == survivor.id
    assert late_betrieb in locked  # never moved without its Betrieb's lock


def test_every_other_order_fact_carries_from_car_id_as_null():
    """Review finding: `fromCarId` is part of the order's one payload shape (ADR-202), null on
    every fact but `vehicle_identified`."""

    from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
    from app.aftersales.services.service_order import _event_payload

    order = ServiceOrder(
        id=uuid.uuid4(), tenant_id=uuid.uuid4(), order_number="SA-939", state=ServiceOrderState.DRAFT,
        location_id=uuid.uuid4(), order_date=dt.date(2026, 12, 4), contact_id=uuid.uuid4(),
        invoice_recipient_contact_id=uuid.uuid4(), vehicle_id=uuid.uuid4(),
    )

    payload = _event_payload(order)

    assert "fromCarId" in payload and payload["fromCarId"] is None
