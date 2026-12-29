"""KAN-523 — a sold car leaves with its plate: entered at «Rechnung anfordern»
(Anto, 2026-11-01), kept on the contract's registration and stated in
`sales.contract.plate_recorded` (KAN-1379), recorded on the car's vehicle-mdm
record in the delivering Betrieb's group register by the vehicle consumer, and
found by the search box.

A plate current on another car of the group is refused until the user
confirms the move (Anto, 2026-11-01: "Ask before moving, yes"), as Vehicle
360's «Kontrollschild erfassen» does.

Events are delivered the way production delivers them: the real outbox row,
through `consume_once` with the handler `app/worker.py` registers.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import func, select

from app.core.audit_model import AuditEvent
from app.core.auth import create_access_token
from app.core.consumer import consume_once
from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.outbox_model import OutboxMessage
from app.db import SessionLocal
from app.sales.services.contract import request_invoice
from app.sales.services.invoice_handover import HandoverPlate
from app.vehicle.consumers import handle_contract_plate_recorded_message
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.services.plate import resolve_plate
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.plate_support import seed_plate
from tests.sales.test_sales_manual_configuration_link import (
    _confirmed_manual_contract,
    _dealership,
    _deliver_added,
    _session_factory,
    _stock_buys_it,
    _stock_creates_the_pipeline_item,
)
from tests.swiss_day_support import FROZEN_INSTANT, freeze_swiss_clock

# The Swiss day the application reads, held still for every test of this
# module (KAN-1139): never a day taken from the wall clock at import.
TODAY = FROZEN_INSTANT.date()


@pytest.fixture(autouse=True)
def _the_swiss_day_stands_still(monkeypatch):
    assert freeze_swiss_clock(monkeypatch) == TODAY


@pytest.fixture()
def app_sessions_on_the_test_engine(monkeypatch, engine):
    """The plate check runs on a session of its own, from app.db.SessionLocal."""

    monkeypatch.setitem(SessionLocal.kw, "bind", engine)


def _invoiceable_contract(db_session, engine):
    dealership = _dealership(db_session)
    contract = _confirmed_manual_contract(db_session, engine, dealership)
    item = _stock_creates_the_pipeline_item(db_session, contract)
    _deliver_added(db_session, item)
    _stock_buys_it(db_session, item)
    db_session.refresh(contract)
    db_session.refresh(item)
    assert contract.is_invoiceable is True
    return dealership, contract, item


def _messages(db_session, contract, event_type: str) -> list[OutboxMessage]:
    return list(
        db_session.scalars(
            select(OutboxMessage).where(OutboxMessage.event_type == event_type, OutboxMessage.aggregate_id == contract.id)
        )
    )


def _invoice_message(db_session, contract) -> OutboxMessage:
    [message] = _messages(db_session, contract, "sales.contract.invoice_requested")
    return message


def _plate_message(db_session, contract) -> OutboxMessage:
    [message] = _messages(db_session, contract, "sales.contract.plate_recorded")
    return message


def _deliver(db_session, message) -> bool:
    return consume_once(
        db_session, message=message, consumer_name="vehicle.plate_on_contract_plate_recorded",
        handler=handle_contract_plate_recorded_message,
    )


def _other_car(db_session):
    car = create_vehicle_mdm(db_session, vin="ZAR94000007123456", catalogue_variant_id=None)
    db_session.commit()
    return car


def test_the_plate_entered_at_rechnung_anfordern_is_on_the_car_and_found_by_search(db_session, engine):
    dealership, contract, item = _invoiceable_contract(db_session, engine)
    group = dealership.dealer_group_id
    actor = uuid.uuid4()

    request_invoice(
        db_session, contract=contract, actor_id=actor, group_id=group,
        plate=HandoverPlate(plate="zh 123 456", canton="zh"), session_factory=_session_factory(engine),
    )

    message = _plate_message(db_session, contract)
    payload = message.payload
    assert (payload["plate"], payload["canton"], payload["moveFrom"]) == ("ZH 123456", "ZH", [])
    assert (payload["vehicleId"], payload["groupId"]) == (str(item.vehicle_id), str(group))
    assert (payload["validFrom"], payload["revision"], payload["replaces"]) == (TODAY.isoformat(), 1, None)
    assert payload["recordedBy"] == str(actor)
    # The invoice request says who asked and when; the plate has one fact, not two.
    asked = _invoice_message(db_session, contract).payload
    assert (asked["plate"], asked["canton"], asked["vehicleId"], asked["vin"]) == (None, None, None, None)
    assert (asked["requestedOn"], asked["requestedBy"]) == (TODAY.isoformat(), str(actor))
    # Nothing is on the car until vehicle-mdm consumes the event.
    assert resolve_plate(db_session, group_id=group, plate="ZH 123456", canton="ZH") == []

    assert _deliver(db_session, message) is True

    [row] = resolve_plate(db_session, group_id=group, plate="ZH 123456", canton="ZH")
    assert row.vehicle_id == item.vehicle_id
    assert row.valid_from == TODAY  # «eingelöst am» is open: the day invoicing was requested
    assert row.recording_tenant_id == dealership.id


def test_the_delivery_date_says_nothing_about_the_plate(db_session, engine):
    """KAN-1379: it is «Auslieferung geplant», and plans move. Until then the plate was dated from it."""

    dealership, contract, item = _invoiceable_contract(db_session, engine)
    contract.delivery_date = dt.date(2026, 11, 20)
    db_session.commit()

    request_invoice(
        db_session, contract=contract, actor_id=uuid.uuid4(), group_id=dealership.dealer_group_id,
        plate=HandoverPlate(plate="123456", canton="BE"), session_factory=_session_factory(engine),
    )
    _deliver(db_session, _plate_message(db_session, contract))

    row = db_session.scalars(select(VehiclePlate).where(VehiclePlate.vehicle_id == item.vehicle_id)).one()
    assert (row.plate, row.valid_from) == ("BE 123456", TODAY)


def test_without_a_plate_nothing_is_recorded(db_session, engine):
    dealership, contract, _item = _invoiceable_contract(db_session, engine)

    request_invoice(db_session, contract=contract, actor_id=uuid.uuid4(), group_id=dealership.dealer_group_id)

    message = _invoice_message(db_session, contract)
    assert {k: message.payload[k] for k in ("plate", "canton", "vehicleId", "vin", "moveFrom")} == {
        "plate": None, "canton": None, "vehicleId": None, "vin": None, "moveFrom": [],
    }
    assert _messages(db_session, contract, "sales.contract.plate_recorded") == []
    assert db_session.scalar(select(func.count()).select_from(VehiclePlate)) == 0


def test_the_request_is_audited_without_the_plate_value(db_session, engine):
    dealership, contract, _item = _invoiceable_contract(db_session, engine)
    actor = uuid.uuid4()

    request_invoice(
        db_session, contract=contract, actor_id=actor, group_id=dealership.dealer_group_id,
        plate=HandoverPlate(plate="ZH 123456", canton="ZH"), session_factory=_session_factory(engine),
    )

    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == contract.id, AuditEvent.action == "invoice_requested")
    ).one()
    assert audit.actor_id == actor
    assert audit.after == {
        "deliveryDate": None, "requestedOn": TODAY.isoformat(), "withPlate": True,
    }
    rows = db_session.scalars(select(AuditEvent).where(AuditEvent.entity_id == contract.id)).all()
    assert {row.action for row in rows} >= {"invoice_requested", "plate_recorded", "registration_point_changed"}
    assert not [row.action for row in rows if "123456" in f"{row.before} {row.after}"]


def test_a_plate_on_another_car_of_the_group_is_refused_naming_it_and_nothing_is_published(db_session, engine):
    dealership, contract, _item = _invoiceable_contract(db_session, engine)
    group = dealership.dealer_group_id
    old_car = _other_car(db_session)
    seed_plate(db_session, vehicle_id=old_car.id, group_id=group, plate="ZH 123456")

    with pytest.raises(ConflictError) as refused:
        request_invoice(
            db_session, contract=contract, actor_id=uuid.uuid4(), group_id=group,
            plate=HandoverPlate(plate="ZH 123456", canton="ZH"), session_factory=_session_factory(engine),
        )
    details = refused.value.details
    assert details["reason"] == "plate_current_on_other_vehicle"
    assert [h["vehicleId"] for h in details["holders"]] == [str(old_car.id)]
    db_session.rollback()
    assert db_session.scalar(
        select(func.count()).select_from(OutboxMessage).where(
            OutboxMessage.event_type.in_(["sales.contract.invoice_requested", "sales.contract.plate_recorded"])
        )
    ) == 0


def test_the_confirmed_move_ends_the_old_cars_assignment_the_day_before(db_session, engine):
    dealership, contract, item = _invoiceable_contract(db_session, engine)
    group = dealership.dealer_group_id
    old_car = _other_car(db_session)
    old = seed_plate(db_session, vehicle_id=old_car.id, group_id=group, plate="ZH 123456")

    request_invoice(
        db_session, contract=contract, actor_id=uuid.uuid4(), group_id=group,
        plate=HandoverPlate(plate="ZH 123456", canton="ZH", move_from=[(old.id, old.version)]),
        session_factory=_session_factory(engine),
    )
    message = _plate_message(db_session, contract)
    assert message.payload["moveFrom"] == [{"plateId": str(old.id), "version": old.version}]
    _deliver(db_session, message)

    db_session.refresh(old)
    assert old.valid_to == TODAY - dt.timedelta(days=1)
    [current] = resolve_plate(db_session, group_id=group, plate="ZH 123456", canton="ZH")
    assert current.vehicle_id == item.vehicle_id


def test_a_stale_answer_is_refused(db_session, engine):
    dealership, contract, _item = _invoiceable_contract(db_session, engine)
    group = dealership.dealer_group_id
    old_car = _other_car(db_session)
    old = seed_plate(db_session, vehicle_id=old_car.id, group_id=group, plate="ZH 123456")

    with pytest.raises(ConflictError) as refused:
        request_invoice(
            db_session, contract=contract, actor_id=uuid.uuid4(), group_id=group,
            plate=HandoverPlate(plate="ZH 123456", canton="ZH", move_from=[(old.id, old.version + 1)]),
            session_factory=_session_factory(engine),
        )
    assert refused.value.details.get("currentVersion") == old.version


def test_another_groups_plate_is_neither_named_nor_moved(db_session, engine):
    dealership, contract, item = _invoiceable_contract(db_session, engine)
    their_car = _other_car(db_session)
    theirs = seed_plate(db_session, vehicle_id=their_car.id, group_id=uuid.uuid4(), plate="ZH 123456")

    request_invoice(
        db_session, contract=contract, actor_id=uuid.uuid4(), group_id=dealership.dealer_group_id,
        plate=HandoverPlate(plate="ZH 123456", canton="ZH"), session_factory=_session_factory(engine),
    )
    _deliver(db_session, _plate_message(db_session, contract))

    db_session.refresh(theirs)
    assert theirs.valid_to is None
    [ours] = resolve_plate(db_session, group_id=dealership.dealer_group_id, plate="ZH 123456", canton="ZH")
    assert ours.vehicle_id == item.vehicle_id


def test_a_misspelt_plate_is_refused_before_anything_is_written(db_session, engine):
    dealership, contract, _item = _invoiceable_contract(db_session, engine)

    with pytest.raises(UnprocessableEntityError) as refused:
        request_invoice(
            db_session, contract=contract, actor_id=uuid.uuid4(), group_id=dealership.dealer_group_id,
            plate=HandoverPlate(plate="ZH 0123", canton="ZH"), session_factory=_session_factory(engine),
        )
    assert refused.value.details == {"reason": "plate_invalid"}


def test_a_second_request_is_refused_and_a_repeated_event_records_the_plate_once(db_session, engine):
    """KAN-539 (Anto, 2026-11-03, option A): the request happens once per
    contract, so a second one is refused before a second event exists. The
    consumer stays idempotent by content all the same: delivery is
    at-least-once, and the same handover delivered under another message
    id (a republished row) records the plate once."""

    dealership, contract, item = _invoiceable_contract(db_session, engine)
    group = dealership.dealer_group_id
    request_invoice(
        db_session, contract=contract, actor_id=uuid.uuid4(), group_id=group,
        plate=HandoverPlate(plate="ZH 123456", canton="ZH"), session_factory=_session_factory(engine),
    )
    with pytest.raises(ConflictError) as refused:
        request_invoice(
            db_session, contract=contract, actor_id=uuid.uuid4(), group_id=group,
            plate=HandoverPlate(plate="ZH 123456", canton="ZH"), session_factory=_session_factory(engine),
        )
    assert refused.value.details["reason"] == "invoice_already_requested"
    db_session.rollback()

    first = _plate_message(db_session, contract)
    republished = OutboxMessage(
        event_type=first.event_type, event_version=first.event_version, occurred_at=first.occurred_at,
        tenant_id=first.tenant_id, producer=first.producer, aggregate_type=first.aggregate_type,
        aggregate_id=first.aggregate_id, correlation_id=first.correlation_id, payload=dict(first.payload),
    )
    db_session.add(republished)
    db_session.commit()
    for message in (first, republished):
        assert _deliver(db_session, message) is True

    assert db_session.scalar(
        select(func.count()).select_from(VehiclePlate).where(VehiclePlate.vehicle_id == item.vehicle_id)
    ) == 1


def test_a_plate_moved_by_someone_else_meanwhile_is_not_recorded_silently(db_session, engine):
    """The user answered at version 1; before vehicle-mdm consumes the event the
    old car's assignment changed. The consumer refuses (the event is retried,
    then dead-lettered — the alarm reaches a person), never moves a plate on
    an answer the user did not give."""

    dealership, contract, _item = _invoiceable_contract(db_session, engine)
    group = dealership.dealer_group_id
    old_car = _other_car(db_session)
    old = seed_plate(db_session, vehicle_id=old_car.id, group_id=group, plate="ZH 123456")
    request_invoice(
        db_session, contract=contract, actor_id=uuid.uuid4(), group_id=group,
        plate=HandoverPlate(plate="ZH 123456", canton="ZH", move_from=[(old.id, old.version)]),
        session_factory=_session_factory(engine),
    )
    old.version += 1
    db_session.commit()

    with pytest.raises(ConflictError):
        _deliver(db_session, _plate_message(db_session, contract))
    db_session.rollback()
    db_session.refresh(old)
    assert old.valid_to is None


# --- the HTTP contract the «Rechnung anfordern» dialog uses ------------------------


def _headers(dealership, user=None) -> dict[str, str]:
    token = create_access_token(
        user_id=user or uuid.uuid4(), tenant_id=dealership.id, group_id=dealership.dealer_group_id,
        roles=frozenset(), is_dealer_manager=True,
    )
    return {"Authorization": f"Bearer {token}"}


def _post(client, dealership, contract, body=None, user=None):
    headers = {**_headers(dealership, user), "If-Match": str(contract.version)}
    path = f"/v1/sales/contracts/{contract.id}/request-invoice"
    return client.post(path, json=body, headers=headers) if body is not None else client.post(path, headers=headers)


@pytest.mark.usefixtures("app_sessions_on_the_test_engine")
def test_api_the_refusal_names_the_other_car_and_the_answer_moves_it(client, db_session, engine):
    dealership, contract, _item = _invoiceable_contract(db_session, engine)
    old_car = _other_car(db_session)
    old = seed_plate(db_session, vehicle_id=old_car.id, group_id=dealership.dealer_group_id, plate="ZH 123456")
    user = uuid.uuid4()

    refused = _post(client, dealership, contract, {"plate": "ZH 123456", "canton": "ZH"}, user=user)
    assert refused.status_code == 409, refused.text
    details = refused.json()["error"]["details"]
    assert details["reason"] == "plate_current_on_other_vehicle"
    [holder] = details["holders"]
    assert (holder["vehicleId"], holder["vin"], holder["version"]) == (str(old_car.id), old_car.vin, old.version)
    assert "holdersWithheld" not in details
    # Naming the other car is a plain read (KAN-1129): the refused request wrote no audit row.
    assert db_session.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.actor_id == user)) == 0

    answered = _post(
        client, dealership, contract,
        {"plate": "ZH 123456", "canton": "ZH", "moveFrom": [{"plateId": holder["plateId"], "version": holder["version"]}]},
        user=user,
    )
    assert answered.status_code == 200, answered.text
    assert _plate_message(db_session, contract).payload["moveFrom"] == [
        {"plateId": holder["plateId"], "version": holder["version"]}
    ]


@pytest.mark.usefixtures("app_sessions_on_the_test_engine")
def test_api_a_plate_needs_its_canton(client, db_session, engine):
    dealership, contract, _item = _invoiceable_contract(db_session, engine)

    assert _post(client, dealership, contract, {"plate": "123456"}).status_code == 422
    assert _post(client, dealership, contract, {"canton": "ZH"}).status_code == 422


@pytest.mark.usefixtures("app_sessions_on_the_test_engine")
def test_api_a_request_without_a_body_still_hands_over_without_a_plate(client, db_session, engine):
    """The body is optional: the endpoint's earlier contract keeps working."""

    dealership, contract, _item = _invoiceable_contract(db_session, engine)

    response = _post(client, dealership, contract)
    assert response.status_code == 200, response.text
    assert _invoice_message(db_session, contract).payload["plate"] is None
