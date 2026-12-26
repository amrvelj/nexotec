"""KAN-1089 — a car bought before KAN-949 keeps an empty vehicle record until the
backfill gives it what the consumer gives a car bought since.

KAN-949's consumer `vehicle.record_on_stock_purchase` learns the configuration and
the mileage from `inventory.pipeline_vehicle.vin_assigned`; a fact published before
carries neither, so the record of such a car stayed without catalogue variant, first
registration, configuration link and stock reading.
`scripts/backfill_vehicle_record_from_stock_purchase.py` reads Stock's items through
`inventory.public` and calls Vehicle's own write (`vehicle.public.backfill_from_stock_purchase`).

Each test buys the car the old way: the purchase booking runs as today, and its
`vin_assigned` fact is delivered to the consumer with the two keys KAN-949 added
removed — as a fact published before. On Postgres.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm.attributes import flag_modified

from app.core.audit_model import AuditEvent
from app.core.outbox_model import OutboxMessage, OutboxStatus
from app.core.outbox_transport import InProcessTransport
from app.inventory.models.stock_item import StockItem
from app.vehicle.consumers import handle_stock_purchase_message
from app.vehicle.models.vehicle_history import OdometerSource, VehicleOdometerReading
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services.stock_purchase_record import CONSUMER_NAME, EVENT_TYPE
from scripts import backfill_vehicle_record_from_stock_purchase as backfill_script
from tests.cross_context.test_kan949_stock_purchase_reaches_vehicle_record import _configured_stock_car
from tests.inventory.test_inventory_purchase_promotes import _auth, _purchase, _token
from tests.sales.test_sales_manual_configuration_link import _session_factory

VIN = "KNAF4813ALL108901"
BOUGHT_AT = dt.datetime(2026, 6, 1, 22, 30, tzinfo=dt.UTC)  # 2 June in Zurich


@pytest.fixture
def factory(engine):
    return _session_factory(engine)


def _vin_assigned(db_session, stock_item_id: str) -> OutboxMessage:
    db_session.expire_all()
    return db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == EVENT_TYPE, OutboxMessage.aggregate_id == uuid.UUID(stock_item_id)
        )
    ).one()


def _deliver(engine, message: OutboxMessage) -> None:
    transport = InProcessTransport(_session_factory(engine))
    transport.register(EVENT_TYPE, consumer_name=CONSUMER_NAME, handler=handle_stock_purchase_message)
    transport.deliver(message)


def _bought_before_kan949(client, db_session, engine, token: str, *, vin: str | None = None) -> tuple[dict, uuid.UUID]:
    """Buys a car whose configuration says 48'500 km and first registration 02.09.2020, and delivers
    its fact as one published before KAN-949: without `configurationId`/`odometerKm`. The car itself
    keeps no km, as one booked before the take-over km was required (KAN-1265 PR 12b), so the
    backfill takes the configuration's."""

    item = _configured_stock_car(client, db_session, token, vin=vin)
    bought = _purchase(client, token, item, vin=VIN)
    assert bought.status_code == 200, bought.text
    message = _vin_assigned(db_session, item["id"])
    message.payload = {k: v for k, v in message.payload.items() if k not in ("configurationId", "odometerKm")}
    flag_modified(message, "payload")
    stock_item = db_session.get(StockItem, uuid.UUID(item["id"]))
    stock_item.in_stock_at = BOUGHT_AT
    stock_item.odometer_km = None
    db_session.commit()
    _deliver(engine, message)
    return item, uuid.UUID(bought.json()["vehicleId"])


def _count(db_session, model, *where) -> int:
    db_session.expire_all()
    return db_session.scalar(select(func.count()).select_from(model).where(*where))


def _readings(db_session, vehicle_id: uuid.UUID) -> list[VehicleOdometerReading]:
    db_session.expire_all()
    return list(
        db_session.scalars(
            select(VehicleOdometerReading)
            .where(VehicleOdometerReading.vehicle_id == vehicle_id)
            .order_by(VehicleOdometerReading.reading_date)
        )
    )


def _summary_changed(db_session, vehicle_id: uuid.UUID) -> int:
    return _count(
        db_session,
        OutboxMessage,
        OutboxMessage.event_type == "vehicle.vehicle_mdm.summary_changed",
        OutboxMessage.aggregate_id == vehicle_id,
    )


def test_a_car_bought_before_kan949_is_given_what_the_consumer_gives_a_new_one(client, db_session, engine, factory):
    token = _token(client)
    item, vehicle_id = _bought_before_kan949(client, db_session, engine, token)

    # The bug: the old fact left the record empty.
    assert client.get(f"/v1/vehicle-mdm/{vehicle_id}/configuration", headers=_auth(token)).status_code == 404
    record = db_session.get(VehicleMdm, vehicle_id)
    assert (record.catalogue_variant_id, record.first_registration_date) == (None, None)
    assert _readings(db_session, vehicle_id) == []

    # The dry run reports and writes nothing.
    dry = backfill_script.backfill(commit=False, session_factory=factory)
    assert dry.records_changed >= 1 and dry.failed == []
    assert client.get(f"/v1/vehicle-mdm/{vehicle_id}/configuration", headers=_auth(token)).status_code == 404
    assert _readings(db_session, vehicle_id) == []
    assert _summary_changed(db_session, vehicle_id) == 0

    report = backfill_script.backfill(commit=True, session_factory=factory)
    assert report.failed == []

    configuration = client.get(f"/v1/vehicle-mdm/{vehicle_id}/configuration", headers=_auth(token))
    assert configuration.status_code == 200, configuration.text
    assert configuration.json()["vin"] == VIN
    detail = client.get(f"/v1/vehicle-mdm/{vehicle_id}", headers=_auth(token)).json()
    assert detail["firstRegistrationDate"] == "2020-09-02"
    assert detail["catalogueVariantId"] is not None
    assert detail["catalogueMatchStatus"] == "matched"
    db_session.expire_all()
    record = db_session.get(VehicleMdm, vehicle_id)
    assert (record.make, record.model) == ("Kia", "ProCeed")

    readings = _readings(db_session, vehicle_id)
    assert [(r.value, r.source, r.reading_date, r.implausible) for r in readings] == [
        (48500, OdometerSource.STOCK_PURCHASE, dt.date(2026, 6, 2), False)
    ]
    assert _summary_changed(db_session, vehicle_id) == 1
    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == vehicle_id, AuditEvent.action == "update")
    ).all()
    assert [(a.reason, a.after) for a in audit] == [
        ("stock_purchase_backfill", {"catalogueVariantId": detail["catalogueVariantId"], "firstRegistrationDate": "2020-09-02"})
    ]
    assert _count(
        db_session,
        AuditEvent,
        AuditEvent.entity_id == uuid.UUID(item["configurationId"]),
        AuditEvent.action == "linked_on_stock_purchase",
    ) == 1

    # Idempotent: a second run writes nothing — no second reading, no second fact, no audit row.
    again = backfill_script.backfill(commit=True, session_factory=factory)
    assert again.failed == []
    assert len(_readings(db_session, vehicle_id)) == 1
    assert _summary_changed(db_session, vehicle_id) == 1
    assert _count(db_session, AuditEvent, AuditEvent.entity_id == vehicle_id, AuditEvent.action == "update") == 1


def test_a_car_the_consumer_already_served_is_left_alone(client, db_session, engine, factory):
    token = _token(client)
    item = _configured_stock_car(client, db_session, token, vin=None)
    bought = _purchase(client, token, item, vin=VIN)
    vehicle_id = uuid.UUID(bought.json()["vehicleId"])
    _deliver(engine, _vin_assigned(db_session, item["id"]))  # today's fact, with both keys
    assert len(_readings(db_session, vehicle_id)) == 1
    assert _summary_changed(db_session, vehicle_id) == 1

    report = backfill_script.backfill(commit=True, session_factory=factory)

    assert report.failed == []
    assert len(_readings(db_session, vehicle_id)) == 1
    assert _summary_changed(db_session, vehicle_id) == 1


def test_what_the_record_knows_is_kept_and_a_later_reading_does_not_flag_the_older_one(
    client, db_session, engine, factory
):
    token = _token(client)
    _item, vehicle_id = _bought_before_kan949(client, db_session, engine, token)
    record = db_session.get(VehicleMdm, vehicle_id)
    record.first_registration_date = dt.date(2020, 9, 1)  # an advisor's value
    db_session.commit()
    # A workshop's reading taken since the purchase, higher than the stock one.
    later = client.post(
        f"/v1/vehicle-mdm/{vehicle_id}/odometer-readings",
        json={"value": 52000, "readingDate": "2026-11-20", "source": "service_visit"},
        headers=_auth(token),
    )
    assert later.status_code == 201, later.text

    assert backfill_script.backfill(commit=True, session_factory=factory).failed == []

    db_session.expire_all()
    record = db_session.get(VehicleMdm, vehicle_id)
    assert record.first_registration_date == dt.date(2020, 9, 1)
    assert record.catalogue_variant_id is not None
    assert [(r.value, r.source, r.implausible) for r in _readings(db_session, vehicle_id)] == [
        (48500, OdometerSource.STOCK_PURCHASE, False),
        (52000, OdometerSource.SERVICE_VISIT, False),
    ]


def test_the_script_exits_non_zero_on_a_dry_run_that_would_write(client, db_session, engine, factory, monkeypatch):
    token = _token(client)
    _bought_before_kan949(client, db_session, engine, token)
    monkeypatch.setattr(
        backfill_script, "backfill", lambda *, commit: _original_backfill(commit=commit, session_factory=factory)
    )

    assert backfill_script.main([]) == 1
    assert backfill_script.main(["--commit"]) == 0
    assert backfill_script.main([]) == 0


_original_backfill = backfill_script.backfill


def test_a_dry_run_refuses_a_commit_on_the_way_and_writes_nothing(client, db_session, engine, factory, monkeypatch):
    token = _token(client)
    _item, vehicle_id = _bought_before_kan949(client, db_session, engine, token)
    real = backfill_script.backfill_from_stock_purchase

    def committing(db, **kwargs):
        learned = real(db, **kwargs)
        db.commit()
        return learned

    monkeypatch.setattr(backfill_script, "backfill_from_stock_purchase", committing)

    report = backfill_script.backfill(commit=False, session_factory=factory)

    assert [reason for _id, reason in report.failed] == [
        "RuntimeError: dry run: a commit was attempted — refused, nothing is written"
    ]
    assert _readings(db_session, vehicle_id) == []
    assert _summary_changed(db_session, vehicle_id) == 0


def test_a_commit_waits_while_a_purchase_fact_is_still_in_flight(client, db_session, engine, factory):
    """Review of KAN-1089: the consumer records a stock_purchase reading without
    asking, so a backfill that wrote while a fact was still in flight would leave
    the record two readings for one purchase. The commit refuses until it is applied."""

    token = _token(client)
    item = _configured_stock_car(client, db_session, token, vin=None)
    bought = _purchase(client, token, item, vin=VIN)
    vehicle_id = uuid.UUID(bought.json()["vehicleId"])
    in_flight = _vin_assigned(db_session, item["id"])  # today's fact, not yet delivered

    refused = backfill_script.backfill(commit=True, session_factory=factory)

    assert refused.unapplied_facts == 1
    assert refused.items_read == 0
    assert _readings(db_session, vehicle_id) == []

    _deliver(engine, in_flight)
    applied = backfill_script.backfill(commit=True, session_factory=factory)

    assert applied.unapplied_facts == 0
    assert applied.failed == []
    assert len(_readings(db_session, vehicle_id)) == 1


def test_a_purchase_booked_while_the_items_are_read_is_counted_before_any_write(
    client, db_session, engine, factory, monkeypatch
):
    """Second review of KAN-1089: the count follows the read, so a car booked while
    the run reads Stock is either not listed or counted: never listed uncounted."""

    token = _token(client)
    _bought_before_kan949(client, db_session, engine, token)
    read = backfill_script._read_all_items
    booked: dict[str, uuid.UUID] = {}

    def read_then_book(session_factory):
        items = read(session_factory)
        late = _configured_stock_car(client, db_session, token, vin=None)
        bought = _purchase(client, token, late, vin="WVWZZZCDZMW862041")
        assert bought.status_code == 200, bought.text
        booked["vehicle_id"] = uuid.UUID(bought.json()["vehicleId"])
        late_fact = _vin_assigned(db_session, late["id"])
        assert late_fact.status != OutboxStatus.PUBLISHED  # in flight
        return items

    monkeypatch.setattr(backfill_script, "_read_all_items", read_then_book)

    report = backfill_script.backfill(commit=True, session_factory=factory)

    assert report.unapplied_facts == 1
    assert report.records_changed == 0
    assert _readings(db_session, booked["vehicle_id"]) == []
