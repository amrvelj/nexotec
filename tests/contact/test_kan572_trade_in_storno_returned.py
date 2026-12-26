"""KAN-572 (Anto, 2026-11-07, option C): a trade-in's purchase is cancelled
(«Einkauf stornieren», KAN-146). The contact's history changes only when the
storno says the car went back to that contact (`returnedToContact`): then
the owner and keeper rows the purchase closed (KAN-189) are reopened. Without
it, the history stays as the purchase wrote it — the contact did hand the
car over; only the dealer's booking was reversed.

Postgres lane: the real purchase, storno and both contact consumers, driven
through `consume_once` as the worker does.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.contact.consumers import handle_stock_item_booking_storno_message
from app.contact.consumers import handle_stock_item_storno_message as handle_trade_in_storno_message
from app.contact.models.vehicle_party import VehiclePartyRole
from app.contact.schemas.contact import ContactVehicleCreate
from app.contact.services.vehicle_party import allocate_vehicle_party, create_contact_vehicle, delete_contact_vehicle
from app.contact.services.vehicle_party_reads import list_contact_vehicles
from app.core.audit_model import AuditEvent
from app.core.consumer import consume_once
from app.core.errors import UnprocessableEntityError
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import StockItemCondition
from app.inventory.schemas.purchase import PurchaseStornoRequest, RecordPurchaseRequest
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.purchase import record_purchase, storno_purchase
from app.inventory.services.stock_item import create_stock_item
from tests.cross_context.test_kan189_trade_in_without_register import (
    _TRADE_IN_VIN,
    _bought_trade_in,
    _contact_consumes,
    _parties,
    contract_group_id,
)
from tests.sales.test_sales_lifecycle_reservation import _contact, _dealership
from tests.stock_support import supplier_contact

# KAN-1329: every test here signs a Kaufvertrag (`_bought_trade_in`); see the fixture.
pytestmark = pytest.mark.usefixtures("contract_fixed_texts")

_STORNO_ACTOR = uuid.uuid4()
# KAN-189: the 2026-10-20 purchase closes the rows at the start of that day in Switzerland.
_FIRST_PURCHASE_END = dt.datetime(2026, 10, 19, 22, 0, tzinfo=dt.UTC)


def _messages(db_session, event_type, aggregate_id) -> list[OutboxMessage]:
    return list(
        db_session.scalars(
            select(OutboxMessage)
            .where(OutboxMessage.event_type == event_type, OutboxMessage.aggregate_id == aggregate_id)
            .order_by(OutboxMessage.id)
        ).all()
    )


def _storno(db_session, item, *, returned: bool) -> OutboxMessage:
    db_session.refresh(item)
    storno_purchase(
        db_session, item=item,
        data=PurchaseStornoRequest(reason="Kunde hat das Fahrzeug zurückgenommen", returned_to_contact=returned),
        actor_id=_STORNO_ACTOR,
    )
    return _messages(db_session, "inventory.stock_item.storno", item.id)[-1]


def _contact_consumes_storno(db_session, message) -> bool:
    """The booking record first (KAN-632), then the trade-in step, as the
    worker delivers it; returns whether the trade-in step ran."""

    consume_once(
        db_session, message=message, consumer_name="contact.stock_item_bookings_on_storno",
        handler=handle_stock_item_booking_storno_message,
    )
    return consume_once(
        db_session, message=message, consumer_name="contact.trade_in_storno", handler=handle_trade_in_storno_message,
    )


def _buy_again(db_session, item, purchase_date: dt.date) -> OutboxMessage:
    db_session.refresh(item)
    record_purchase(
        db_session, item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(db_session, tenant_id=item.tenant_id, name="Privat"), odometer_km=42_000, key_count=2, supplier_is_vat_registered=False, purchase_price=Decimal("8800.00"),
            purchase_date=purchase_date, vin=_TRADE_IN_VIN,
        ),
        actor_id=uuid.uuid4(),
    )
    return _messages(db_session, "inventory.stock_item.purchased", item.id)[-1]


def test_the_storno_event_and_audit_say_whether_the_car_went_back(db_session, engine):
    contract, item, _purchased = _bought_trade_in(db_session, engine)

    message = _storno(db_session, item, returned=True)

    assert message.payload["returnedToContact"] is True
    assert message.payload["purchaseDate"] == "2026-10-20"  # the purchase the storno cancelled
    assert message.payload["originContractId"] == str(contract.id)
    assert message.payload["originRole"] == "trade_in"
    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == item.id, AuditEvent.action == "purchase_storno")
    ).one()
    assert audit.after["returnedToContact"] is True


def test_returned_to_contact_reopens_the_contact_as_owner_and_keeper(db_session, engine):
    contract, item, purchased = _bought_trade_in(db_session, engine)
    _contact_consumes(db_session, purchased)
    assert {p.effective_to for p in _parties(db_session)} == {_FIRST_PURCHASE_END}

    assert _contact_consumes_storno(db_session, _storno(db_session, item, returned=True)) is True

    parties = _parties(db_session)
    assert [(p.role, p.contact_id) for p in parties] == [
        (VehiclePartyRole.KEEPER, contract.contact_id),
        (VehiclePartyRole.OWNER, contract.contact_id),
    ]  # the same two rows, reopened — no second pair
    assert {p.effective_to for p in parties} == {None}
    assert {p.vehicle_id for p in list_contact_vehicles(db_session, contact_id=contract.contact_id)} == {item.vehicle_id}
    audits = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.entity_id == contract.contact_id, AuditEvent.action == "vehicle_party_update"
        )
    ).all()
    assert {a.reason for a in audits} == {"trade_in_returned_to_customer"} and len(audits) == 2
    assert {a.actor_id for a in audits} == {_STORNO_ACTOR}
    linked = db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == "contact.vehicle_party.linked")
    ).all()
    assert len(linked) == 4  # two from the purchase, two from the reopen


def test_a_storno_that_does_not_say_so_leaves_the_history(db_session, engine):
    _contract, item, purchased = _bought_trade_in(db_session, engine)
    _contact_consumes(db_session, purchased)

    assert _contact_consumes_storno(db_session, _storno(db_session, item, returned=False)) is True

    assert {p.effective_to for p in _parties(db_session)} == {_FIRST_PURCHASE_END}


def test_purchase_storno_purchase_closes_the_reopened_rows_at_the_second_purchase(db_session, engine):
    """The ticket's exit criterion: purchase → storno (returned) → purchase."""

    contract, item, purchased = _bought_trade_in(db_session, engine)
    _contact_consumes(db_session, purchased)
    _contact_consumes_storno(db_session, _storno(db_session, item, returned=True))

    _contact_consumes(db_session, _buy_again(db_session, item, dt.date(2026, 11, 2)))

    parties = _parties(db_session)
    assert [p.contact_id for p in parties] == [contract.contact_id] * 2  # still the same two rows
    # Closed at the start of 2 November in Switzerland (winter time: 23:00 UTC the day before).
    assert {p.effective_to for p in parties} == {dt.datetime(2026, 11, 1, 23, 0, tzinfo=dt.UTC)}
    assert list_contact_vehicles(db_session, contact_id=contract.contact_id) == []


def test_a_storno_delivered_before_its_purchase_leaves_no_handover(db_session, engine):
    """Delivery is unordered after a failed delivery: the storno may reach the
    contact context first (nothing to reopen yet), then the purchase. That
    purchase no longer stands in Stock, so it records no handover."""

    _contract, item, purchased = _bought_trade_in(db_session, engine)
    storno = _storno(db_session, item, returned=True)

    assert _contact_consumes_storno(db_session, storno) is True
    assert _contact_consumes(db_session, purchased) is True

    assert _parties(db_session) == []


def test_a_late_first_purchase_never_rewrites_the_one_that_stands(db_session, engine):
    """Bought, stornoed, bought again — and the first purchase event arrives
    last. Only the purchase that stands is recorded."""

    contract, item, first = _bought_trade_in(db_session, engine)
    _contact_consumes_storno(db_session, _storno(db_session, item, returned=False))
    second = _buy_again(db_session, item, dt.date(2026, 11, 2))

    _contact_consumes(db_session, second)
    _contact_consumes(db_session, first)

    assert {p.effective_to for p in _parties(db_session)} == {dt.datetime(2026, 11, 1, 23, 0, tzinfo=dt.UTC)}
    assert {p.contact_id for p in _parties(db_session)} == {contract.contact_id}


def test_a_late_returned_storno_after_the_car_was_bought_again_reopens_nobody(db_session, engine):
    """Review finding (2026-11-07): purchase consumed → storno (returned)
    whose delivery fails → the car is bought again → the storno is
    redelivered. Stock holds the car as bought, so the contact is not
    reopened as its holder; the second purchase's history stands."""

    contract, item, purchased = _bought_trade_in(db_session, engine)
    _contact_consumes(db_session, purchased)
    storno = _storno(db_session, item, returned=True)
    second = _buy_again(db_session, item, dt.date(2026, 11, 2))
    _contact_consumes(db_session, second)

    assert _contact_consumes_storno(db_session, storno) is True

    assert list_contact_vehicles(db_session, contact_id=contract.contact_id) == []
    assert all(p.effective_to is not None for p in _parties(db_session))
    assert db_session.scalars(
        select(AuditEvent).where(AuditEvent.reason == "trade_in_returned_to_customer")
    ).all() == []


def test_a_stale_returned_storno_replayed_after_a_rebooking_that_was_stornoed_too_reopens_nobody(db_session, engine):
    """Review finding (2026-11-07, second round): P1 → S1 (returned, its
    delivery fails or is dead-lettered) → P2 → S2 (not returned) → S1
    replayed. The car is not bought now, but S1 is stale — P2 overtook it —
    so the contact must not become its current holder."""

    contract, item, purchased = _bought_trade_in(db_session, engine)
    _contact_consumes(db_session, purchased)
    stale = _storno(db_session, item, returned=True)
    _contact_consumes(db_session, _buy_again(db_session, item, dt.date(2026, 11, 2)))
    _contact_consumes_storno(db_session, _storno(db_session, item, returned=False))

    assert _contact_consumes_storno(db_session, stale) is True

    assert list_contact_vehicles(db_session, contact_id=contract.contact_id) == []
    assert all(p.effective_to is not None for p in _parties(db_session))


def test_the_reopen_closes_a_holder_allocated_since(db_session, engine):
    """No path bypasses the close rule (KAN-148): a contact allocated as owner
    after the purchase stops holding the car when it goes back."""

    contract, item, purchased = _bought_trade_in(db_session, engine)
    _contact_consumes(db_session, purchased)
    group_id = contract_group_id(db_session, contract)
    someone_else = allocate_vehicle_party(
        db_session, vehicle_id=item.vehicle_id, contact_id=_contact(db_session, group_id).id,
        role=VehiclePartyRole.OWNER, group_id=group_id, actor_id=uuid.uuid4(), acting_dealership_id=None,
    )

    _contact_consumes_storno(db_session, _storno(db_session, item, returned=True))

    db_session.refresh(someone_else)
    assert someone_else.effective_to is not None
    owners_now = [
        p for p in _parties(db_session) if p.role == VehiclePartyRole.OWNER and p.effective_to is None
    ]
    assert [p.contact_id for p in owners_now] == [contract.contact_id]


def test_a_late_returned_storno_never_closes_a_holder_allocated_after_it(db_session, engine):
    """Review finding (2026-11-07, third round): P1 consumed → S1 (returned)
    whose delivery is late → another contact is allocated as owner after the
    storno → S1 delivered. The newer owner stays; the old storno overwrites
    nothing for that role."""

    contract, item, purchased = _bought_trade_in(db_session, engine)
    _contact_consumes(db_session, purchased)
    storno = _storno(db_session, item, returned=True)
    group_id = contract_group_id(db_session, contract)
    newer = allocate_vehicle_party(
        db_session, vehicle_id=item.vehicle_id, contact_id=_contact(db_session, group_id).id,
        role=VehiclePartyRole.OWNER, group_id=group_id, actor_id=uuid.uuid4(), acting_dealership_id=None,
    )

    assert _contact_consumes_storno(db_session, storno) is True

    db_session.refresh(newer)
    assert newer.effective_to is None
    owners_now = [p for p in _parties(db_session) if p.role == VehiclePartyRole.OWNER and p.effective_to is None]
    assert [p.id for p in owners_now] == [newer.id]
    # The keeper role had no newer holder: the trade-in contact is its keeper again.
    keepers_now = [p for p in _parties(db_session) if p.role == VehiclePartyRole.KEEPER and p.effective_to is None]
    assert [p.contact_id for p in keepers_now] == [contract.contact_id]


def _owners_now(db_session):
    return [p for p in _parties(db_session) if p.role == VehiclePartyRole.OWNER and p.effective_to is None]


def _keepers_now(db_session):
    return [p for p in _parties(db_session) if p.role == VehiclePartyRole.KEEPER and p.effective_to is None]


def test_a_backdated_allocation_made_after_the_storno_still_counts_as_newer(db_session, engine):
    """The allocation is recorded after the storno although its start is
    backdated before it: recorded later is what makes it the newer fact."""

    contract, item, purchased = _bought_trade_in(db_session, engine)
    _contact_consumes(db_session, purchased)
    storno = _storno(db_session, item, returned=True)
    group_id = contract_group_id(db_session, contract)
    backdated = allocate_vehicle_party(
        db_session, vehicle_id=item.vehicle_id, contact_id=_contact(db_session, group_id).id,
        role=VehiclePartyRole.OWNER, group_id=group_id, actor_id=uuid.uuid4(), acting_dealership_id=None,
        effective_from=storno.occurred_at - dt.timedelta(days=3),
    )

    _contact_consumes_storno(db_session, storno)

    assert [p.id for p in _owners_now(db_session)] == [backdated.id]


def test_a_holder_linked_and_disconnected_after_the_storno_keeps_the_role_untouched(db_session, engine):
    """A contact linked as owner after the storno and disconnected again is a
    newer fact too, though no longer open: in order, that allocation would
    have closed the reopened row, so the late storno leaves the owner role
    alone (and still reopens the keeper)."""

    contract, item, purchased = _bought_trade_in(db_session, engine)
    _contact_consumes(db_session, purchased)
    storno = _storno(db_session, item, returned=True)
    group_id = contract_group_id(db_session, contract)
    linked = allocate_vehicle_party(
        db_session, vehicle_id=item.vehicle_id, contact_id=_contact(db_session, group_id).id,
        role=VehiclePartyRole.OWNER, group_id=group_id, actor_id=uuid.uuid4(), acting_dealership_id=None,
    )
    delete_contact_vehicle(db_session, party=linked, actor_id=uuid.uuid4(), acting_dealership_id=None, group_id=group_id)

    _contact_consumes_storno(db_session, storno)

    assert _owners_now(db_session) == []
    assert [p.contact_id for p in _keepers_now(db_session)] == [contract.contact_id]


def test_a_future_holder_recorded_before_the_storno_is_never_ended_before_it_begins(db_session, engine):
    """An owner recorded before the storno to start in 30 days: closing it now
    would end it before it began, so the owner role is left as it is."""

    contract, item, purchased = _bought_trade_in(db_session, engine)
    _contact_consumes(db_session, purchased)
    group_id = contract_group_id(db_session, contract)
    future = allocate_vehicle_party(
        db_session, vehicle_id=item.vehicle_id, contact_id=_contact(db_session, group_id).id,
        role=VehiclePartyRole.OWNER, group_id=group_id, actor_id=uuid.uuid4(), acting_dealership_id=None,
        effective_from=dt.datetime.now(dt.UTC) + dt.timedelta(days=30),
    )

    _contact_consumes_storno(db_session, _storno(db_session, item, returned=True))

    db_session.refresh(future)
    assert future.effective_to is None
    assert contract.contact_id not in {p.contact_id for p in _owners_now(db_session)}
    assert [p.contact_id for p in _keepers_now(db_session)] == [contract.contact_id]


def test_a_history_row_recorded_after_the_storno_does_not_stop_the_reopen(db_session, engine):
    """Review finding (2026-11-07, fifth round): a row recorded after the
    storno that was already history when it was written (2015–2018, another
    contact) closes nobody (KAN-370), so it overwrites nothing: in order the
    reopen stands, and late it stands too."""

    contract, item, purchased = _bought_trade_in(db_session, engine)
    _contact_consumes(db_session, purchased)
    storno = _storno(db_session, item, returned=True)
    group_id = contract_group_id(db_session, contract)
    create_contact_vehicle(
        db_session, contact=_contact(db_session, group_id), actor_id=uuid.uuid4(), acting_dealership_id=None,
        data=ContactVehicleCreate(
            vehicle_id=item.vehicle_id, role=VehiclePartyRole.OWNER,
            effective_from=dt.datetime(2015, 1, 1, tzinfo=dt.UTC), effective_to=dt.datetime(2018, 1, 1, tzinfo=dt.UTC),
        ),
    )

    _contact_consumes_storno(db_session, storno)

    assert [p.contact_id for p in _owners_now(db_session)] == [contract.contact_id]
    assert [p.contact_id for p in _keepers_now(db_session)] == [contract.contact_id]


def test_a_redelivered_storno_reopens_once(db_session, engine):
    _contract, item, purchased = _bought_trade_in(db_session, engine)
    _contact_consumes(db_session, purchased)
    storno = _storno(db_session, item, returned=True)

    assert _contact_consumes_storno(db_session, storno) is True
    assert _contact_consumes_storno(db_session, storno) is False
    # Even past the harness, the handler itself reopens once: the contact holds the car now.
    handle_trade_in_storno_message(db_session, storno)
    db_session.commit()

    assert len(_parties(db_session)) == 2
    assert len(db_session.scalars(
        select(AuditEvent).where(AuditEvent.action == "vehicle_party_update")
    ).all()) == 2


def test_only_a_trade_in_can_go_back_to_a_contact(db_session):
    dealership = _dealership(db_session)
    item = create_stock_item(
        db_session, tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="Seat Ibiza", condition=StockItemCondition.USED), actor_id=uuid.uuid4(),
    )
    record_purchase(
        db_session, item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(db_session, tenant_id=item.tenant_id, name="AMAG", business=True), odometer_km=42_000, key_count=2, supplier_is_vat_registered=True, purchase_price=Decimal("12000.00"),
            purchase_date=dt.date(2026, 10, 1), vin="WVWZZZ6JZ8W572011",
        ),
        actor_id=uuid.uuid4(),
    )

    with pytest.raises(UnprocessableEntityError) as refused:
        _storno(db_session, item, returned=True)

    assert refused.value.details["reason"] == "storno_return_not_trade_in"
    db_session.rollback()
    db_session.refresh(item)
    assert item.purchase_price is not None  # nothing was reversed
    assert _messages(db_session, "inventory.stock_item.storno", item.id) == []
