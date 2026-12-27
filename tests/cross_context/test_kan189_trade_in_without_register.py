"""KAN-189 (Anto, 2026-10-31 option B, 2026-11-01 option A; ADR-070 and
FR-S-08 amended): neither a VIN-only valuation nor an offer's VIN trade-in
creates a vehicle-mdm record. The car enters the register when it is bought
(ADR-103). What keeps working without the record:

- FR-S-08's "an existing valid valuation is offered before a new one" — the
  trade-in finds the valuation by its VIN (`list_valid_valuations_for_vin`);
- the trade-in container reads complete;
- confirmation still makes the trade-in a pipeline item, with its valuation
  pointer (ADR-074), and still writes no vehicle-mdm record.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import func, select

from app.contact.consumers import handle_stock_item_booking_purchased_message, purchase_moment
from app.contact.consumers import handle_stock_item_purchased_message as handle_trade_in_purchased_message
from app.contact.models.contact import Contact, ContactLifecycleStatus
from app.contact.models.vehicle_party import VehicleParty, VehiclePartyRole
from app.contact.services.vehicle_party import allocate_vehicle_party
from app.contact.services.vehicle_party_reads import list_contact_vehicles
from app.core.consumer import consume_once
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import LifecycleStatus, StockItem, StockItemCondition
from app.inventory.schemas.purchase import RecordPurchaseRequest
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.purchase import record_purchase
from app.inventory.services.stock_item import create_stock_item
from app.platform.organisation.models.dealership import Dealership
from app.sales.services.contract import confirm_contract, create_contract
from app.sales.services.offer import create_offer
from app.sales.services.priced_deal import compute_containers
from app.sales.services.trade_in import set_trade_in
from app.valuation.models.valuation import Valuation, ValuationSource
from app.valuation.schemas.valuation import ValuationCreate
from app.valuation.services.valuation import create_valuation, list_valid_valuations_for_vin
from app.vehicle.models.vehicle_mdm import VehicleMdm
from tests.cross_context.test_configurator_hosts import _dealership as _configurator_dealership
from tests.cross_context.test_configurator_hosts import (
    _message,
    _record_configuration,
    _session_factory,
    _stock_consumes_the_confirmation,
)
from tests.sales.test_sales_contract_edit import _edit
from tests.sales.test_sales_lifecycle_reservation import _contact, _dealership, _with_buyer
from tests.stock_support import supplier_contact


def _vehicle_mdm_rows(db_session) -> int:
    return db_session.scalar(select(func.count()).select_from(VehicleMdm))


def test_a_vin_only_valuation_is_found_by_its_vin_normalised(db_session):
    tenant_id = uuid.uuid4()
    valuation = create_valuation(
        db_session, tenant_id=tenant_id, group_id=uuid.uuid4(),
        data=ValuationCreate(vehicle_make="VW", vehicle_model="Golf", vin="WVWZZZ1KZAW189001", source=ValuationSource.MANUAL, final_offer=Decimal(9000)),
        actor_id=uuid.uuid4(),
    )

    assert [v.id for v in list_valid_valuations_for_vin(db_session, tenant_id=tenant_id, vin="wvwzzz1kzaw 189001")] == [
        valuation.id
    ]
    # Tenant-private (ADR-029): another Betrieb never finds it.
    assert list_valid_valuations_for_vin(db_session, tenant_id=uuid.uuid4(), vin="WVWZZZ1KZAW189001") == []


def test_a_row_stored_before_the_create_normalised_its_vin_is_found_too(db_session):
    tenant_id = uuid.uuid4()
    valuation = create_valuation(
        db_session, tenant_id=tenant_id, group_id=uuid.uuid4(),
        data=ValuationCreate(vehicle_make="VW", vehicle_model="Golf", vin="WVWZZZ1KZAW189002", source=ValuationSource.MANUAL, final_offer=Decimal(9000)),
        actor_id=uuid.uuid4(),
    )
    db_session.execute(
        Valuation.__table__.update().where(Valuation.id == valuation.id).values(vehicle_vin="wvwzzz1kzaw189002")
    )
    db_session.commit()

    assert [v.id for v in list_valid_valuations_for_vin(db_session, tenant_id=tenant_id, vin="WVWZZZ1KZAW189002")] == [
        valuation.id
    ]


def test_a_draft_or_expired_valuation_is_not_offered_by_vin(db_session):
    tenant_id = uuid.uuid4()
    create_valuation(
        db_session, tenant_id=tenant_id, group_id=uuid.uuid4(),
        data=ValuationCreate(vehicle_make="VW", vehicle_model="Golf",
            vin="WVWZZZ1KZAW189003", source=ValuationSource.MANUAL, final_offer=Decimal(9000), is_draft=True
        ),
        actor_id=uuid.uuid4(),
    )

    assert list_valid_valuations_for_vin(db_session, tenant_id=tenant_id, vin="WVWZZZ1KZAW189003") == []


def test_the_vin_only_valuation_is_auto_attached_and_the_container_reads_complete(db_session):
    tenant_id = uuid.uuid4()
    valuation = create_valuation(
        db_session, tenant_id=tenant_id, group_id=uuid.uuid4(),
        data=ValuationCreate(vehicle_make="VW", vehicle_model="Golf", vin="WVWZZZ1KZAW189004", source=ValuationSource.MANUAL, final_offer=Decimal(11000)),
        actor_id=uuid.uuid4(),
    )
    offer = create_offer(db_session, tenant_id=tenant_id, actor_id=uuid.uuid4())

    updated = set_trade_in(
        db_session, deal=offer, group_id=uuid.uuid4(), vin="WVWZZZ1KZAW189004", plate=None, canton=None,
        vehicle_label="Seat Leon", contact_id=None, actor_id=uuid.uuid4(),
    )

    assert updated.trade_in_vehicle_id is None
    assert updated.trade_in_valuation_id == valuation.id
    assert updated.trade_in_value == Decimal(11000)
    trade_in_container = next(c for c in compute_containers(updated) if c.id == "trade_in")
    assert trade_in_container.status == "complete"
    assert _vehicle_mdm_rows(db_session) == 0


def test_a_vin_trade_in_that_finds_a_configured_valuation_holds_its_configuration_for_the_purge(db_session):
    """KAN-189 meets KAN-270: the VIN lookup's auto-attach goes through the
    same `_attach` as a picked valuation, so the offer takes the valuation's
    configuration AND publishes the fact vehicle's purge counts as taken."""

    dealership = _configurator_dealership(db_session)
    vin = "WVWZZZ1KZAW189270"
    config = _record_configuration(db_session, dealership.id, vin=vin)
    valuation = create_valuation(
        db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, actor_id=uuid.uuid4(),
        data=ValuationCreate(configuration_id=config.id, source=ValuationSource.MANUAL, final_offer=Decimal(9000)),
    )
    assert valuation.vehicle_vin == vin
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    updated = set_trade_in(
        db_session, deal=offer, group_id=dealership.dealer_group_id, vin=vin, plate=None, canton=None,
        vehicle_label="Subaru Justy", contact_id=None, actor_id=uuid.uuid4(),
    )

    assert updated.trade_in_vehicle_id is None
    assert updated.trade_in_valuation_id == valuation.id
    assert updated.trade_in_configuration_id == config.id
    attached = _message(db_session, "sales.offer.configuration_attached", offer.id)
    assert attached.payload["slot"] == "trade_in"
    assert attached.payload["configurationId"] == str(config.id)
    assert _vehicle_mdm_rows(db_session) == 0


def test_confirmation_makes_a_vin_only_trade_in_a_pipeline_item_with_its_valuation(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = create_valuation(
        db_session, tenant_id=dealership.id, group_id=group_id,
        data=ValuationCreate(vehicle_make="VW", vehicle_model="Golf", vin="WVWZZZ1KZAW189005", source=ValuationSource.MANUAL, final_offer=Decimal(7000)),
        actor_id=uuid.uuid4(),
    )
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = _with_buyer(db_session, offer, group_id)
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=uuid.uuid4())
    contract = _edit(
        db_session, contract, vehicle_source="manual", vehicle_label="Volkswagen Käfer",
        manual_vehicle_condition="used", manual_base_price=Decimal("18000.00"),
    )
    contract = set_trade_in(
        db_session, deal=contract, group_id=group_id, vin="WVWZZZ1KZAW189005", plate=None, canton=None,
        vehicle_label="Seat Leon", contact_id=None, actor_id=uuid.uuid4(),
    )
    assert (contract.trade_in_vehicle_id, contract.trade_in_valuation_id) == (None, valuation.id)

    contract = confirm_contract(
        db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(),
        session_factory=_session_factory(engine),
    )

    payload = _message(db_session, "sales.contract.confirmed", contract.id).payload
    assert payload["tradeIn"] == {
        "vehicleLabel": "Seat Leon", "condition": "used", "valuationId": str(valuation.id),
        "vin": "WVWZZZ1KZAW189005",  # KAN-536 (additive): the VIN the contract holds
    }

    _stock_consumes_the_confirmation(db_session, contract)
    trade_in_item = db_session.scalars(
        select(StockItem).where(StockItem.pipeline_ref == f"contract:{contract.id}:trade_in")
    ).one()
    assert trade_in_item.lifecycle_status == LifecycleStatus.PIPELINE
    assert trade_in_item.valuation_ref_id == valuation.id
    assert trade_in_item.vehicle_id is None
    assert _vehicle_mdm_rows(db_session) == 0


# --- KAN-189 option A (Anto, 2026-11-02): the purchase records the former owner ---

_TRADE_IN_VIN = "WVWZZZ1KZAW189010"


def _bought_trade_in(db_session, engine, *, purchase_date=dt.date(2026, 10, 20)):
    """A contract whose VIN trade-in Stock turned into a pipeline item, then
    bought: returns (contract, item, purchased message)."""

    dealership = _dealership(db_session)
    group_id = dealership.dealer_group_id
    offer = _with_buyer(db_session, create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4()), group_id)
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=uuid.uuid4())
    contract = _edit(
        db_session, contract, vehicle_source="manual", vehicle_label="Volkswagen Käfer",
        manual_vehicle_condition="used", manual_base_price=Decimal("18000.00"),
    )
    contract = set_trade_in(
        db_session, deal=contract, group_id=group_id, vin=_TRADE_IN_VIN, plate=None, canton=None,
        vehicle_label="Seat Leon", contact_id=None, actor_id=uuid.uuid4(),
    )
    contract = confirm_contract(
        db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(),
        session_factory=_session_factory(engine),
    )
    # Signed weeks before the car comes in, as in a dealer's week — on the
    # contract and in its confirmation event, which Stock keeps the
    # signature from for the purchase event (KAN-632).
    contract.signed_at = _SIGNED_AT
    confirmed = _message(db_session, "sales.contract.confirmed", contract.id)
    confirmed.payload = {**confirmed.payload, "signedAt": _SIGNED_AT.isoformat()}
    db_session.commit()
    _stock_consumes_the_confirmation(db_session, contract)
    item = db_session.scalars(
        select(StockItem).where(StockItem.pipeline_ref == f"contract:{contract.id}:trade_in")
    ).one()
    assert _parties(db_session) == []  # nothing links the car before it is bought
    record_purchase(
        db_session, item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(db_session, tenant_id=item.tenant_id, name="Privat"), odometer_km=42_000, key_count=2, supplier_is_vat_registered=False, purchase_price=Decimal("9000.00"),
            purchase_date=purchase_date, vin=_TRADE_IN_VIN,
        ),
        actor_id=_BUYER_ACTOR,
    )
    return contract, item, _message(db_session, "inventory.stock_item.purchased", item.id)


_BUYER_ACTOR = uuid.uuid4()
_SIGNED_AT = dt.datetime(2026, 10, 1, 9, 0, tzinfo=dt.UTC)


def _parties(db_session) -> list[VehicleParty]:
    return list(db_session.scalars(select(VehicleParty).order_by(VehicleParty.role)).all())


def _contact_consumes(db_session, message) -> bool:
    """As the worker delivers the event to the contact context: its booking
    record first (KAN-632), then the trade-in step; returns whether the
    trade-in step ran."""

    consume_once(
        db_session, message=message, consumer_name="contact.stock_item_bookings_on_purchased",
        handler=handle_stock_item_booking_purchased_message,
    )
    return consume_once(
        db_session, message=message, consumer_name="contact.trade_in_purchased",
        handler=handle_trade_in_purchased_message,
    )


def test_the_purchased_event_names_the_vehicle_the_contract_and_the_date(db_session, engine):
    contract, item, message = _bought_trade_in(db_session, engine)

    assert message.payload == {
        "stockItemId": str(item.id),  # ADR-253 (KAN-926)
        "stockNumber": item.stock_number,
        "vehicleId": str(item.vehicle_id),
        "purchaseDate": "2026-10-20",
        "purchasedBy": str(_BUYER_ACTOR),
        # KAN-1643: the km it was bought with, and that this booking gave the car its record.
        "odometerKm": 42_000,
        "promoted": True,
        "originContractId": str(contract.id),
        "originRole": "trade_in",
        # KAN-632: who traded the car in and when, as the confirmation named them.
        "tradeInContactId": str(contract.contact_id),
        "tradeInSignedAt": _SIGNED_AT.isoformat(),
    }


def test_buying_the_trade_in_records_its_contact_as_closed_former_owner_and_keeper(db_session, engine):
    contract, item, message = _bought_trade_in(db_session, engine)
    vehicle = db_session.scalars(select(VehicleMdm)).one()
    assert vehicle.vin == _TRADE_IN_VIN and item.vehicle_id == vehicle.id  # the purchase created the record

    assert _contact_consumes(db_session, message) is True

    parties = _parties(db_session)
    assert [(p.role, p.contact_id, p.vehicle_id) for p in parties] == [
        (VehiclePartyRole.KEEPER, contract.contact_id, vehicle.id),
        (VehiclePartyRole.OWNER, contract.contact_id, vehicle.id),
    ]
    # Closed at the start of the purchase date in Switzerland; held since the contract was signed.
    ended = dt.datetime(2026, 10, 19, 22, 0, tzinfo=dt.UTC)
    assert {p.effective_to for p in parties} == {ended}
    assert {p.effective_from for p in parties} == {_SIGNED_AT}
    assert all(p.vehicle_vin == _TRADE_IN_VIN for p in parties)  # rule 2's label written with the row

    # The contact's Vehicles tab (history included) now shows the car; the current view does not.
    assert {p.vehicle_id for p in list_contact_vehicles(db_session, contact_id=contract.contact_id, include_closed=True)} == {vehicle.id}
    assert list_contact_vehicles(db_session, contact_id=contract.contact_id) == []
    linked = db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == "contact.vehicle_party.linked")
    ).all()
    assert len(linked) == 2


def test_a_purchase_dated_before_the_signature_closes_at_the_booking(db_session, engine):
    _contract, _item, message = _bought_trade_in(db_session, engine, purchase_date=dt.date(2020, 1, 1))

    _contact_consumes(db_session, message)

    parties = _parties(db_session)
    assert {p.effective_to for p in parties} == {message.occurred_at}
    assert all(p.effective_from < p.effective_to for p in parties)


def test_a_redelivered_purchase_links_once(db_session, engine):
    _contract, _item, message = _bought_trade_in(db_session, engine)

    assert _contact_consumes(db_session, message) is True
    assert _contact_consumes(db_session, message) is False
    # Even past the harness, the handler itself writes the history once.
    handle_trade_in_purchased_message(db_session, message)
    db_session.commit()

    assert len(_parties(db_session)) == 2


def test_a_contact_merged_since_the_contract_gets_it_on_the_survivor(db_session, engine):
    contract, _item, message = _bought_trade_in(db_session, engine)
    survivor = _contact(db_session, contract_group_id(db_session, contract))
    duplicate = db_session.get(Contact, contract.contact_id)
    duplicate.lifecycle_status = ContactLifecycleStatus.MERGED
    duplicate.duplicate_of_contact_id = survivor.id
    db_session.commit()

    _contact_consumes(db_session, message)

    assert {p.contact_id for p in _parties(db_session)} == {survivor.id}


def test_an_open_link_the_contact_already_had_is_closed_at_the_purchase(db_session, engine):
    contract, item, message = _bought_trade_in(db_session, engine)
    group_id = contract_group_id(db_session, contract)
    earlier = allocate_vehicle_party(
        db_session, vehicle_id=item.vehicle_id, contact_id=contract.contact_id, role=VehiclePartyRole.OWNER,
        group_id=group_id, actor_id=uuid.uuid4(), acting_dealership_id=None, effective_from=dt.datetime(2019, 5, 1, tzinfo=dt.UTC),
    )

    _contact_consumes(db_session, message)

    owners = [p for p in _parties(db_session) if p.role == VehiclePartyRole.OWNER]
    assert [p.id for p in owners] == [earlier.id]  # no second row beside it
    assert owners[0].effective_to == dt.datetime(2026, 10, 19, 22, 0, tzinfo=dt.UTC)


def test_another_holder_in_the_group_is_left_alone(db_session, engine):
    """Anto's ruling 4 A (2026-11-03): another contact still linked to the car
    as owner, keeper or driver stays as is — the history row closes nobody
    (KAN-148, KAN-370). The rejected allocate_vehicle_party design would have
    closed this owner and keeper."""

    contract, item, message = _bought_trade_in(db_session, engine)
    group_id = contract_group_id(db_session, contract)
    someone_else = _contact(db_session, group_id).id
    others = [
        allocate_vehicle_party(
            db_session, vehicle_id=item.vehicle_id, contact_id=someone_else, role=role,
            group_id=group_id, actor_id=uuid.uuid4(), acting_dealership_id=None,
        )
        for role in (VehiclePartyRole.OWNER, VehiclePartyRole.KEEPER, VehiclePartyRole.DRIVER)
    ]

    _contact_consumes(db_session, message)

    for other in others:
        db_session.refresh(other)
        assert other.effective_to is None, other.role


def test_a_purchase_that_is_not_a_trade_in_links_nobody(db_session, engine):
    dealership = _dealership(db_session)
    item = create_stock_item(
        db_session, tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="Seat Ibiza", condition=StockItemCondition.USED), actor_id=uuid.uuid4(),
    )
    record_purchase(
        db_session, item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(db_session, tenant_id=item.tenant_id, name="AMAG", business=True), odometer_km=42_000, key_count=2, supplier_is_vat_registered=True, purchase_price=Decimal("12000.00"),
            purchase_date=dt.date(2026, 10, 1), vin="WVWZZZ6JZ8W189011",
        ),
        actor_id=uuid.uuid4(),
    )
    message = _message(db_session, "inventory.stock_item.purchased", item.id)
    assert "originRole" not in message.payload

    assert _contact_consumes(db_session, message) is True
    assert _parties(db_session) == []


def test_purchase_moment_uses_the_swiss_day():
    known = dt.datetime(2026, 3, 1, 9, 0, tzinfo=dt.UTC)
    booked = dt.datetime(2026, 7, 2, 9, 0, tzinfo=dt.UTC)
    # Summer time: the Swiss day starts at 22:00 UTC the evening before.
    assert purchase_moment("2026-07-01", booked_at=booked, known_since=known) == dt.datetime(
        2026, 6, 30, 22, 0, tzinfo=dt.UTC
    )
    assert purchase_moment(None, booked_at=booked, known_since=known) == booked
    assert purchase_moment("2026-03-01", booked_at=booked, known_since=known) == booked
    # A purchase dated after the booking ends at the booking (never a holder still to come).
    assert purchase_moment("2026-07-03", booked_at=booked, known_since=known) == booked


def contract_group_id(db_session, contract) -> uuid.UUID:
    return db_session.get(Dealership, contract.tenant_id).dealer_group_id


def test_a_purchase_dated_in_the_future_ends_at_the_booking_never_later(db_session, engine):
    """Review finding (2026-11-03): a future purchase date used to leave the
    contact a CURRENT owner and keeper beside whoever holds the car — a
    KAN-148 bypass. The history ends at the booking at the latest."""

    future = dt.datetime.now(dt.UTC).date() + dt.timedelta(days=30)
    contract, _item, message = _bought_trade_in(db_session, engine, purchase_date=future)

    _contact_consumes(db_session, message)

    parties = _parties(db_session)
    assert {p.effective_to for p in parties} == {message.occurred_at}
    assert list_contact_vehicles(db_session, contact_id=contract.contact_id) == []  # no current holder


def test_an_earlier_row_with_the_same_start_does_not_fail_the_consumer(db_session, engine):
    """uq_vehicle_party_scope spans (vehicle, contact, role, effective_from):
    a row of this contact already starting at the signature, ended before
    the purchase, stands for the period instead of failing every delivery."""

    contract, item, message = _bought_trade_in(db_session, engine)
    for role in (VehiclePartyRole.OWNER, VehiclePartyRole.KEEPER):
        db_session.add(
            VehicleParty(
                vehicle_id=item.vehicle_id, contact_id=contract.contact_id, role=role,
                effective_from=_SIGNED_AT, effective_to=_SIGNED_AT + dt.timedelta(days=1),
            )
        )
    db_session.commit()

    assert _contact_consumes(db_session, message) is True
    assert len(_parties(db_session)) == 2  # the two earlier rows, nothing added beside them
