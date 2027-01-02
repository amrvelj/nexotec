"""KAN-124 (rule 6, .claude/rules/events.md): every registered consumer is
idempotent on redelivery, proven through the transport.

Delivery is at-least-once: the outbox worker may hand the same message to
the transport again (a crash between the consumer's commit and the
message's `published` mark, a retried poll). `consume_once` is what stops a
second application — but only for a consumer that actually goes through it.
This test takes the consumer list from `app/worker.py::register_handlers`
itself, builds a real message for each from the code that produces it in
production, delivers it twice through `InProcessTransport`, and asserts the
handler ran once, its effect happened once, and one `processed_event` row
exists.

A consumer registered in `register_handlers` with no entry in `_FIXTURES`
fails `test_every_registered_consumer_has_a_redelivery_fixture` — so a new
consumer cannot ship without this test covering it (proven by
`test_an_unfixtured_consumer_is_reported`).
"""

import datetime as dt
import uuid
from collections.abc import Callable
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.contact.models.stock_item_booking import StockItemBooking
from app.contact.models.vehicle_party import VehicleParty, VehiclePartyRole
from app.core.consumer import Handler
from app.core.outbox_model import OutboxMessage
from app.core.outbox_transport import InProcessTransport
from app.core.processed_event_model import ProcessedEvent
from app.inventory.models.sales_contract import InventorySalesContract, ProjectedContractStatus
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.models.stock_item_publishing import MarketplaceChannel
from app.inventory.schemas.purchase import PurchaseStornoRequest, RecordPurchaseRequest
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.invoicing_gate import apply_finance_invoice_issued
from app.inventory.services.pipeline import promote_to_vehicle_mdm
from app.inventory.services.publishing import publish, unpublish
from app.inventory.services.purchase import record_purchase, storno_purchase
from app.inventory.services.stock_item import create_stock_item
from app.sales.models.contract import SalesContract
from app.sales.models.offer import SalesOffer
from app.sales.models.stock_item_purchase import SalesStockItemPurchase
from app.sales.services.contract import cancel_contract, request_invoice
from app.sales.services.contract_reopen import reopen_contract
from app.sales.services.invoice_handover import HandoverPlate
from app.sales.services.stock_item_purchase import record_stock_item_purchased
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.models.stock_holding import VehicleStockHolding
from app.worker import register_handlers
from tests.cross_context.test_kan189_trade_in_without_register import _bought_trade_in, _contact_consumes
from tests.inventory.test_inventory_invoicing_gate import _make_dealership
from tests.inventory.test_inventory_marketplace_transmission import (
    FakeMarketplaceAdapter,
    _make_connection,
    _make_provider,
    _make_ready_item,
    _register_fake,
)
from tests.inventory.test_kan928_contract_reopen_in_stock import _pending_manual_contract
from tests.sales.test_sales_manual_configuration_link import (
    _confirmed_manual_contract,
    _dealership,
    _deliver_added,
    _message,
    _session_factory,
    _stock_buys_it,
    _stock_creates_the_pipeline_item,
)
from tests.sales_contract_projection_support import state_named_car
from tests.stock_support import supplier_contact


class _RecordingTransport(InProcessTransport):
    """Captures what register_handlers registers, delivering nothing."""

    def __init__(self) -> None:
        super().__init__(session_factory=None)  # type: ignore[arg-type]
        self.registrations: dict[str, tuple[str, Handler]] = {}

    def register(self, event_type: str, *, consumer_name: str, handler: Handler) -> None:
        super().register(event_type, consumer_name=consumer_name, handler=handler)
        self.registrations[consumer_name] = (event_type, handler)


def _registered() -> dict[str, tuple[str, Handler]]:
    transport = _RecordingTransport()
    register_handlers(transport)
    assert set(transport.registrations) == transport.registered_consumer_names()
    return transport.registrations


# --- one fixture per consumer --------------------------------------------------------
#
# Each builds the message its consumer receives in production — the real
# outbox row its producer wrote — and returns it with a measure of the
# consumer's effect. The measure must move by exactly one on the first
# delivery and not at all on the second.

Measure = Callable[[Session], int]
Fixture = Callable[[Session, object, pytest.MonkeyPatch], tuple[OutboxMessage, Measure]]


def _contract_confirmed(db_session, engine, monkeypatch):
    """A confirmed manual configuration: Stock builds its pipeline item."""

    contract = _confirmed_manual_contract(db_session, engine, _dealership(db_session))
    message = _message(db_session, "sales.contract.confirmed", contract.id)

    def pipeline_items(db: Session) -> int:
        return db.scalar(
            select(func.count())
            .select_from(StockItem)
            .where(StockItem.pipeline_ref == f"contract:{contract.id}:manual")
        )

    return message, pipeline_items


def _contract_cancelled(db_session, engine, monkeypatch):
    """A cancelled manual configuration: Stock releases the pipeline item it
    reserved for the contract, emitting inventory.stock_item.released."""

    contract = _confirmed_manual_contract(db_session, engine, _dealership(db_session))
    item = _stock_creates_the_pipeline_item(db_session, contract)
    db_session.commit()
    cancel_contract(
        db_session, contract=contract, reason="Kunde tritt zurück", actor_id=uuid.uuid4(),
        session_factory=_session_factory(engine),
    )
    message = _message(db_session, "sales.contract.cancelled", contract.id)

    def releases(db: Session) -> int:
        return db.scalar(
            select(func.count())
            .select_from(OutboxMessage)
            .where(OutboxMessage.event_type == "inventory.stock_item.released", OutboxMessage.aggregate_id == item.id)
        )

    return message, releases


def _contract_projection(event_type: str, status: ProjectedContractStatus):
    """KAN-630 — Stock's projection of Sales' contracts takes each of the
    four contract facts from the real producer, once: the measure counts the
    contract's projection row holding what that fact proves (its status; for
    the invoice request, the request and its car too)."""

    def fixture(db_session, engine, monkeypatch):
        dealership = _dealership(db_session)
        if event_type == "sales.contract.reopened":
            # KAN-928: a contract cancelled before signing, then reopened.
            pending, group_id = _pending_manual_contract(db_session, dealership)
            cancelled = cancel_contract(
                db_session, contract=pending, reason="Später", actor_id=uuid.uuid4(),
                session_factory=_session_factory(engine),
            )
            contract = reopen_contract(
                db_session, contract=cancelled, version_seen=cancelled.version, group_id=group_id,
                actor_id=uuid.uuid4(), session_factory=_session_factory(engine),
            )
        else:
            contract = _confirmed_manual_contract(db_session, engine, dealership)
        if event_type == "sales.contract.invoice_requested":
            item = _stock_creates_the_pipeline_item(db_session, contract)
            _deliver_added(db_session, item)
            _stock_buys_it(db_session, item)
            db_session.refresh(contract)
            request_invoice(
                db_session, contract=contract, actor_id=uuid.uuid4(), group_id=dealership.dealer_group_id,
                session_factory=_session_factory(engine),
            )
        elif event_type == "sales.contract.cancelled":
            cancel_contract(
                db_session, contract=contract, reason="Kunde tritt zurück", actor_id=uuid.uuid4(),
                session_factory=_session_factory(engine),
            )
        message = _message(db_session, event_type, contract.id)

        def projected(db: Session) -> int:
            stmt = select(func.count()).select_from(InventorySalesContract).where(
                InventorySalesContract.contract_id == contract.id, InventorySalesContract.status == status
            )
            if event_type == "sales.contract.invoice_requested":
                stmt = stmt.where(
                    InventorySalesContract.invoice_requested_at.is_not(None),
                    InventorySalesContract.stock_item_id.is_not(None),
                )
            return db.scalar(stmt)

        return message, projected

    return fixture


def _contract_projection_vehicle_changed(db_session, engine, monkeypatch):
    """KAN-1587 — a pending contract's car: Stock's projection names it once."""

    contract, _ = _pending_manual_contract(db_session, _dealership(db_session))
    car = uuid.uuid4()
    message = state_named_car(
        db_session, tenant_id=contract.tenant_id, contract_id=contract.id, stock_item_id=car,
        contract_number=contract.contract_number,
    )

    def named(db: Session) -> int:
        return db.scalar(
            select(func.count()).select_from(InventorySalesContract).where(
                InventorySalesContract.contract_id == contract.id,
                InventorySalesContract.named_stock_item_known,
                InventorySalesContract.named_stock_item_id == car,
            )
        )

    return message, named


def _stock_item_added(db_session, engine, monkeypatch):
    """Stock's pipeline item for a manual configuration: Sales links the
    contract to it, bumping the contract's version once."""

    contract = _confirmed_manual_contract(db_session, engine, _dealership(db_session))
    item = _stock_creates_the_pipeline_item(db_session, contract)
    db_session.commit()
    message = _message(db_session, "inventory.stock_item.added", item.id)
    version_before = contract.version

    def link_bumps(db: Session) -> int:
        return db.get(SalesContract, contract.id).version - version_before

    return message, link_bumps


def _stock_item_reassigned(db_session, engine, monkeypatch):
    """KAN-513: a second contract on the same offer reuses the free pipeline
    car; Sales links it to that contract, bumping its version once."""

    from tests.inventory.test_kan513_one_configuration_one_stock_item import (
        _confirm,
        _first_contract_cancelled,
        _messages,
    )

    _, _, group_id, offer, car = _first_contract_cancelled(db_session, engine)
    second = _confirm(db_session, engine, offer, group_id)
    db_session.commit()
    (message,) = _messages(db_session, "inventory.stock_item.reassigned", car.id)
    version_before = second.version

    def link_bumps(db: Session) -> int:
        return db.get(SalesContract, second.id).version - version_before

    return message, link_bumps


def _stock_item_purchased(db_session, engine, monkeypatch):
    """Stock books the purchase: Sales keeps its replica of the fact."""

    contract = _confirmed_manual_contract(db_session, engine, _dealership(db_session))
    item = _stock_creates_the_pipeline_item(db_session, contract)
    promote_to_vehicle_mdm(db_session, item=item, vin="WVGZZZE2ZNP000004")
    record_purchase(
        db_session, item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(db_session, tenant_id=item.tenant_id, name="AMAG Import AG", business=True), odometer_km=42_000, key_count=2, supplier_is_vat_registered=True,
            purchase_price=Decimal("44000.00"), purchase_date=dt.date(2026, 10, 1),
        ),
        actor_id=uuid.uuid4(),
    )
    db_session.commit()
    message = _message(db_session, "inventory.stock_item.purchased", item.id)

    def replicas(db: Session) -> int:
        return db.scalar(
            select(func.count()).select_from(SalesStockItemPurchase).where(SalesStockItemPurchase.stock_item_id == item.id)
        )

    return message, replicas


def _stock_item_storno(db_session, engine, monkeypatch):
    """KAN-146 — Stock stornos a purchase Sales holds: Sales deletes its
    replica once (the measure counts the replica rows that are gone)."""

    contract = _confirmed_manual_contract(db_session, engine, _dealership(db_session))
    item = _stock_creates_the_pipeline_item(db_session, contract)
    promote_to_vehicle_mdm(db_session, item=item, vin="WVGZZZE2ZNP000012")
    record_purchase(
        db_session, item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(db_session, tenant_id=item.tenant_id, name="AMAG Import AG", business=True), odometer_km=42_000, key_count=2, supplier_is_vat_registered=True,
            purchase_price=Decimal("44000.00"), purchase_date=dt.date(2026, 10, 1),
        ),
        actor_id=uuid.uuid4(),
    )
    purchased = _message(db_session, "inventory.stock_item.purchased", item.id)
    record_stock_item_purchased(
        db_session, tenant_id=item.tenant_id, stock_item_id=item.id, event_id=purchased.id,
        stock_item_label=item.stock_number, recorded_at=purchased.occurred_at,
    )
    db_session.commit()
    storno_purchase(db_session, item=item, data=PurchaseStornoRequest(reason="Lieferung storniert"), actor_id=None)
    message = _message(db_session, "inventory.stock_item.storno", item.id)

    def removed_replicas(db: Session) -> int:
        return 1 - db.scalar(
            select(func.count()).select_from(SalesStockItemPurchase).where(SalesStockItemPurchase.stock_item_id == item.id)
        )

    return message, removed_replicas


def _stock_item_cost_changed(db_session, engine, monkeypatch):
    """KAN-1067 — a Nebenkosten on a bought car: the signed contract's margin
    moves once (one `margin_refreshed` audit row)."""

    from app.core.audit_model import AuditEvent
    from app.inventory.models.stock_item_ledger import LedgerCategory
    from app.inventory.services.ledger import record_cost

    contract = _confirmed_manual_contract(db_session, engine, _dealership(db_session))
    item = _stock_creates_the_pipeline_item(db_session, contract)
    contract.stock_item_id = item.id
    promote_to_vehicle_mdm(db_session, item=item, vin="WVGZZZE2ZNP000029")
    record_purchase(
        db_session, item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(db_session, tenant_id=item.tenant_id, name="Hans Muster"),
            odometer_km=42_000,
            key_count=2,
            supplier_is_vat_registered=False, purchase_price=Decimal("44000.00"), purchase_date=dt.date(2026, 10, 1),
        ),
        actor_id=uuid.uuid4(),
    )
    record_cost(
        db_session, item=item, category=LedgerCategory.LANDED_COST, amount=Decimal("350.00"),
        occurred_at=dt.datetime.now(dt.UTC), source_ref="kan1067-redelivery", actor_id=uuid.uuid4(),
    )
    message = _message(db_session, "inventory.stock_item.cost_changed", item.id)

    def refreshes(db: Session) -> int:
        return db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.entity_id == contract.id, AuditEvent.action == "margin_refreshed")
        )

    return message, refreshes


def _stock_item_commercial_changed(db_session, engine, monkeypatch):
    """KAN-553 — Stock reprices a car an open offer is priced on: Sales flags
    the offer once (one `vehicle_changed_in_stock` audit row)."""

    from app.core.audit_model import AuditEvent
    from tests.sales.test_sales_lifecycle_reservation import _dealership as _plain_dealership
    from tests.sales.test_sales_offer_refinements import _offer_with_vehicle
    from tests.sales.test_sales_offer_refinements import _stock_item as _priced_stock_item
    from tests.sales.test_sales_vehicle_changed_in_stock import _events, _reprice

    dealership = _plain_dealership(db_session)
    item = _priced_stock_item(db_session, dealership.id)
    offer = _offer_with_vehicle(db_session, dealership.id, item)
    _reprice(db_session, item, "36000.00")
    message = _events(db_session, item.id)[-1]

    def flags(db: Session) -> int:
        return db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.entity_id == offer.id, AuditEvent.action == "vehicle_changed_in_stock")
        )

    return message, flags


def _trade_in_purchased(db_session, engine, monkeypatch):
    """KAN-189 — Stock books a trade-in's purchase: the contact context
    records the contract's contact as former owner and keeper, once."""

    _contract, _item, message = _bought_trade_in(db_session, engine)
    db_session.commit()

    def parties(db: Session) -> int:  # the owner row; its keeper twin is written with it
        return db.scalar(
            select(func.count()).select_from(VehicleParty).where(VehicleParty.role == VehiclePartyRole.OWNER)
        )

    return message, parties


def _trade_in_storno(db_session, engine, monkeypatch):
    """KAN-572 — a bought trade-in's purchase is stornoed and the car went
    back to its contact: the contact context reopens that contact as
    owner and keeper, once."""

    _contract, item, purchased = _bought_trade_in(db_session, engine)
    _contact_consumes(db_session, purchased)
    db_session.refresh(item)
    storno_purchase(
        db_session, item=item,
        data=PurchaseStornoRequest(reason="Kunde behält das Fahrzeug", returned_to_contact=True), actor_id=None,
    )
    message = _message(db_session, "inventory.stock_item.storno", item.id)

    def reopened(db: Session) -> int:  # the owner row; its keeper twin is reopened with it
        return db.scalar(
            select(func.count()).select_from(VehicleParty).where(
                VehicleParty.role == VehiclePartyRole.OWNER, VehicleParty.effective_to.is_(None)
            )
        )

    return message, reopened


def _booking_rows(message: OutboxMessage) -> Measure:
    def rows(db: Session) -> int:
        return db.scalar(
            select(func.count()).select_from(StockItemBooking).where(StockItemBooking.event_id == message.id)
        )

    return rows


def _booking_on_purchased(db_session, engine, monkeypatch):
    """KAN-632 — Stock books a purchase: the contact context records the
    booking once (one contact_stock_item_booking row for the event)."""

    _contract, _item, message = _bought_trade_in(db_session, engine)
    db_session.commit()
    return message, _booking_rows(message)


def _booking_on_storno(db_session, engine, monkeypatch):
    """KAN-632 — Stock stornos the purchase: the storno's booking row, once."""

    _contract, item, purchased = _bought_trade_in(db_session, engine)
    _contact_consumes(db_session, purchased)
    db_session.refresh(item)
    storno_purchase(
        db_session, item=item, data=PurchaseStornoRequest(reason="Lieferung storniert"), actor_id=None,
    )
    message = _message(db_session, "inventory.stock_item.storno", item.id)
    return message, _booking_rows(message)


def _contact_merged(db_session, engine, monkeypatch):
    """KAN-185 — a contact merge: Sales moves the duplicate's offer to the
    survivor once (the measure counts the offers on the survivor)."""

    from tests.sales.test_sales_contact_merged_consumer import _contact, _merge, _offer

    tenant_id, group_id = uuid.uuid4(), uuid.uuid4()
    survivor = _contact(db_session, group_id, tenant_id, "Survivor")
    duplicate = _contact(db_session, group_id, tenant_id, "Duplicate")
    _offer(db_session, tenant_id, group_id, duplicate.id)
    message = _merge(db_session, duplicate_id=duplicate.id, survivor_id=survivor.id, group_id=group_id)

    def offers_on_survivor(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(SalesOffer).where(SalesOffer.contact_id == survivor.id))

    return message, offers_on_survivor


def _stock_suppliers_on_contact_merged(db_session, engine, monkeypatch):
    """KAN-465 — a contact merge: Stock moves the item whose supplier is the
    duplicate to the survivor once (the measure counts items on the survivor)."""

    from app.inventory.schemas.stock_item import StockItemCreate
    from app.inventory.services.stock_item import create_stock_item
    from tests.sales.test_sales_contact_merged_consumer import _contact, _merge

    tenant_id, group_id = uuid.uuid4(), uuid.uuid4()
    survivor = _contact(db_session, group_id, tenant_id, "Survivor")
    duplicate = _contact(db_session, group_id, tenant_id, "Duplicate")
    item = create_stock_item(
        db_session, tenant_id=tenant_id, data=StockItemCreate(vehicle_label="VW Golf", condition="used"), actor_id=None
    )
    item.supplier_contact_id, item.supplier_label = duplicate.id, "Duplicate Keller"
    db_session.commit()
    message = _merge(db_session, duplicate_id=duplicate.id, survivor_id=survivor.id, group_id=group_id)

    def items_on_survivor(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(StockItem).where(StockItem.supplier_contact_id == survivor.id))

    return message, items_on_survivor


def _parts_suppliers_on_contact_merged(db_session, engine, monkeypatch):
    """KAN-963 (ADR-267) — a contact merge: Parts moves the supplier row naming the duplicate
    to the survivor once (the measure is how often a row on the survivor was written after
    its creation — its version above the first: the move is one write, a second delivery
    would be another)."""

    from app.core.base import utcnow
    from app.parts.models.supplier import Supplier
    from tests.sales.test_sales_contact_merged_consumer import _contact, _merge

    tenant_id, group_id = uuid.uuid4(), uuid.uuid4()
    survivor = _contact(db_session, group_id, tenant_id, "Survivor")
    duplicate = _contact(db_session, group_id, tenant_id, "Duplicate")
    db_session.add(
        Supplier(
            tenant_id=tenant_id,
            contact_id=duplicate.id,
            contact_label="Duplicate Keller",
            contact_label_refreshed_at=utcnow(),
            account_number="104482",
        )
    )
    db_session.commit()
    message = _merge(db_session, duplicate_id=duplicate.id, survivor_id=survivor.id, group_id=group_id)

    def rows_on_survivor(db: Session) -> int:
        writes = func.coalesce(func.sum(Supplier.version - 1), 0)
        return db.scalar(select(writes).where(Supplier.contact_id == survivor.id))

    return message, rows_on_survivor


def _workshop_orders_on_contact_merged(db_session, engine, monkeypatch):
    """KAN-837 — a contact merge: Aftersales moves the order naming the
    duplicate to the survivor once (the measure counts orders on the survivor)."""

    from app.aftersales.models.service_order import ServiceOrder
    from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
    from tests.aftersales.service_order_support import insert_order
    from tests.sales.test_sales_contact_merged_consumer import _contact, _merge

    tenant_id, group_id = uuid.uuid4(), uuid.uuid4()
    survivor = _contact(db_session, group_id, tenant_id, "Survivor")
    duplicate = _contact(db_session, group_id, tenant_id, "Duplicate")
    car = create_vehicle_mdm(db_session, vin="WVWZZZ1KZAW837001", catalogue_variant_id=None)
    insert_order(db_session, tenant_id=tenant_id, contact_id=duplicate.id, vehicle_id=car.id)
    message = _merge(db_session, duplicate_id=duplicate.id, survivor_id=survivor.id, group_id=group_id)

    def orders_on_survivor(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(ServiceOrder).where(ServiceOrder.contact_id == survivor.id))

    return message, orders_on_survivor


def _valuations_on_contact_merged(db_session, engine, monkeypatch):
    """KAN-945 — a contact merge: valuation moves the valuation naming the
    duplicate to the survivor once (the measure counts its audit rows, which
    a second move would double)."""

    from decimal import Decimal

    from app.core.audit_model import AuditEvent
    from app.valuation.models.valuation import ValuationSource
    from app.valuation.schemas.valuation import ValuationCreate
    from app.valuation.services.valuation import create_valuation
    from tests.sales.test_sales_contact_merged_consumer import _contact, _merge

    tenant_id, group_id = uuid.uuid4(), uuid.uuid4()
    survivor = _contact(db_session, group_id, tenant_id, "Survivor")
    duplicate = _contact(db_session, group_id, tenant_id, "Duplicate")
    valuation = create_valuation(
        db_session, tenant_id=tenant_id, group_id=group_id,
        data=ValuationCreate(
            vin="WVWZZZ1KZAW945001", vehicle_make="VW", vehicle_model="Golf", contact_id=duplicate.id,
            source=ValuationSource.MANUAL, final_offer=Decimal("9000.00"),
        ),
        actor_id=uuid.uuid4(),
    )
    message = _merge(db_session, duplicate_id=duplicate.id, survivor_id=survivor.id, group_id=group_id)

    def moves_recorded(db: Session) -> int:
        return db.scalar(
            select(func.count()).select_from(AuditEvent).where(
                AuditEvent.entity_id == valuation.id, AuditEvent.action == "valuation_contact_merged"
            )
        )

    return message, moves_recorded


def _workshop_orders_on_vehicle_merged(db_session, engine, monkeypatch):
    """KAN-837 — a vehicle merge, from the real producer: the order naming the
    duplicate record moves onto the survivor, once."""

    from app.aftersales.models.service_order import ServiceOrder
    from app.vehicle.services.merge import MERGED_EVENT, merge_vehicles
    from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
    from tests.aftersales.service_order_support import insert_order

    survivor = create_vehicle_mdm(db_session, vin="WVWZZZ1KZAW837002", catalogue_variant_id=None)
    duplicate = create_vehicle_mdm(db_session, vin="WVWZZZ1KZAW837003", catalogue_variant_id=None)
    insert_order(db_session, tenant_id=uuid.uuid4(), contact_id=uuid.uuid4(), vehicle_id=duplicate.id)
    merge_vehicles(db_session, survivor_id=survivor.id, duplicate_id=duplicate.id, actor_id=uuid.uuid4())
    message = _message(db_session, MERGED_EVENT, duplicate.id)

    def on_survivor(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(ServiceOrder).where(ServiceOrder.vehicle_id == survivor.id))

    return message, on_survivor


def _workshop_cars_on_plate_fact(ended: bool):
    """KAN-942 — a plate recorded on, or ended for, a workshop order's car, from the real producer: the
    order takes the car's name by its plate, once."""

    def produce(db_session, engine, monkeypatch):
        import datetime as dt_

        from app.aftersales.models.service_order import ServiceOrder
        from app.vehicle.services.plate import PLATE_ENDED_EVENT, PLATE_RECORDED_EVENT, end_plate, swiss_today
        from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
        from tests.aftersales.service_order_support import insert_order
        from tests.cross_context.test_configurator_hosts import _dealership as _hosts_dealership
        from tests.plate_support import seed_plate

        dealership = _hosts_dealership(db_session)
        vin = "WVWZZZ1KZAW942001"
        car = create_vehicle_mdm(db_session, vin=vin, catalogue_variant_id=None)
        db_session.commit()
        insert_order(db_session, tenant_id=dealership.id, contact_id=uuid.uuid4(), vehicle_id=car.id)
        plate = seed_plate(
            db_session, vehicle_id=car.id, group_id=dealership.dealer_group_id, plate="ZH 942001"
        )
        name = f"ZH 942001 · {vin}"
        if ended:
            end_plate(
                db_session, row=plate, expected_version=plate.version, actor_id=None, tenant_id=dealership.id,
                valid_to=swiss_today() - dt_.timedelta(days=1),
            )
            db_session.commit()
            name = vin
        message = _message(db_session, PLATE_ENDED_EVENT if ended else PLATE_RECORDED_EVENT, plate.id)

        def named(db: Session) -> int:
            return db.scalar(
                select(func.count()).select_from(ServiceOrder)
                .where(ServiceOrder.vehicle_id == car.id, ServiceOrder.vehicle_label == name)
            )

        return message, named

    return produce


def _odometer_from_service_visit(db_session, engine, monkeypatch):
    """KAN-813 — «Fahrzeug ist da», from the real producer: vehicle records the
    mileage as a reading with the source «service visit», once."""

    from app.aftersales.models.service_order import ServiceOrder
    from app.aftersales.services import stays
    from app.vehicle.models.vehicle_history import VehicleOdometerReading
    from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
    from tests.aftersales.service_order_support import insert_order

    car = create_vehicle_mdm(db_session, vin="WVWZZZ1KZAW813001", catalogue_variant_id=None)
    db_session.commit()
    order_id = insert_order(db_session, tenant_id=uuid.uuid4(), contact_id=uuid.uuid4(), vehicle_id=car.id)
    order = db_session.get(ServiceOrder, order_id)
    stay = stays.receive_car(
        db_session, tenant_id=order.tenant_id, order_id=order.id, expected_version=order.version,
        actor_id=uuid.uuid4(), data=stays.ArrivalInput(mileage=42_000),
    )
    message = _message(db_session, stays.ARRIVED_EVENT, stay.id)

    def readings(db: Session) -> int:
        return db.scalar(
            select(func.count()).select_from(VehicleOdometerReading).where(VehicleOdometerReading.vehicle_id == car.id)
        )

    return message, readings


def _odometer_from_service_departure(db_session, engine, monkeypatch):
    """KAN-817 — «Fahrzeug übergeben», from the real producer: vehicle records the mileage read
    at the handover as a reading with the source «service visit», once."""

    from sqlalchemy import update as sql_update

    from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
    from app.aftersales.models.service_stay import TakerKind
    from app.aftersales.services import departure, stays
    from app.vehicle.models.vehicle_history import VehicleOdometerReading
    from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
    from tests.aftersales.service_order_support import insert_order

    car = create_vehicle_mdm(db_session, vin="WVWZZZ1KZAW817001", catalogue_variant_id=None)
    db_session.commit()
    order_id = insert_order(db_session, tenant_id=uuid.uuid4(), contact_id=uuid.uuid4(), vehicle_id=car.id)
    order = db_session.get(ServiceOrder, order_id)
    stays.receive_car(
        db_session, tenant_id=order.tenant_id, order_id=order.id, expected_version=order.version,
        actor_id=uuid.uuid4(), data=stays.ArrivalInput(mileage=42_000),
    )
    db_session.execute(sql_update(ServiceOrder).where(ServiceOrder.id == order_id)
                       .values(state=ServiceOrderState.READY_FOR_BILLING))
    db_session.commit()
    # The fixture's contact is no row of the contact register; its credit block is not the point here.
    monkeypatch.setattr(departure, "credit_blocked", lambda db, *, group_id, held: False)
    order = db_session.get(ServiceOrder, order_id)
    db_session.refresh(order)
    stay = departure.hand_over(
        db_session, tenant_id=order.tenant_id, group_id=uuid.uuid4(), order_id=order.id,
        expected_version=order.version, actor_id=uuid.uuid4(),
        data=departure.HandoverInput(taken_by=TakerKind.OTHER, taken_by_name="Anna Muster", key_handed_over=True,
                                     mileage=42_150),
    )
    message = _message(db_session, departure.DEPARTED_EVENT, stay.id)

    def readings(db: Session) -> int:
        return db.scalar(
            select(func.count()).select_from(VehicleOdometerReading).where(
                VehicleOdometerReading.vehicle_id == car.id, VehicleOdometerReading.value == 42_150
            )
        )

    return message, readings


def _labour_rate_agreements_on_contact_merged(db_session, engine, monkeypatch):
    """KAN-831 — a contact merge: platform moves the duplicate's labour-rate
    agreement to the survivor once (the measure counts the agreements on the survivor)."""

    from app.platform.organisation.models.labour_rate import LabourRateAgreement
    from tests.cross_context.test_kan831_labour_rate_agreement_contact_merge import _agreement
    from tests.platform.test_kan806_labour_rates import RATES_ENTERED_KEY, _category, _set
    from tests.sales.test_sales_contact_merged_consumer import _contact, _merge

    dealership = _make_dealership(db_session)
    _set(db_session, dealership.id, RATES_ENTERED_KEY, "net")
    group_id = dealership.dealer_group_id
    survivor = _contact(db_session, group_id, dealership.id, "Survivor")
    duplicate = _contact(db_session, group_id, dealership.id, "Duplicate")
    row = _agreement(db_session, dealership.id, _category(db_session, dealership.id), duplicate)
    message = _merge(db_session, duplicate_id=duplicate.id, survivor_id=survivor.id, group_id=group_id)

    assert row.contact_id == duplicate.id

    def agreements_on_survivor(db: Session) -> int:
        return db.scalar(
            select(func.count()).select_from(LabourRateAgreement).where(LabourRateAgreement.contact_id == survivor.id)
        )

    return message, agreements_on_survivor


def _invoice_requested_with_plate(db_session, engine, monkeypatch):
    """KAN-523 — a hand-off from before KAN-1379 carried the plate itself: vehicle-mdm records it on
    the sold car, once. By hand: nothing publishes one any more."""

    from tests.vehicle.test_kan1379_sale_plate import _car

    car, contract_id = _car(db_session), uuid.uuid4()
    message = OutboxMessage(
        event_type="sales.contract.invoice_requested", tenant_id=uuid.uuid4(), producer="sales",
        aggregate_type="sales_contract", aggregate_id=contract_id, occurred_at=dt.datetime.now(dt.UTC),
        correlation_id=uuid.uuid4(),
        payload={
            "contractId": str(contract_id), "contractNumber": "V-000001", "vehicleId": str(car), "vin": None,
            "groupId": str(uuid.uuid4()), "plate": "ZH 123456", "canton": "ZH", "moveFrom": [],
            "deliveryDate": None, "requestedOn": "2026-12-20", "requestedBy": None,
        },
    )
    db_session.add(message)
    db_session.commit()
    return message, _plates_on(car)


def _plates_on(vehicle_id: uuid.UUID):
    def plates(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(VehiclePlate).where(VehiclePlate.vehicle_id == vehicle_id))

    return plates


def _contract_states_its_plate(db_session, engine, monkeypatch):
    """KAN-1379 — a contract states the plate its car carries, here at «Rechnung anfordern», from the
    real producer: on the car once, whatever number of times the statement arrives."""

    dealership = _dealership(db_session)
    contract = _confirmed_manual_contract(db_session, engine, dealership)
    item = _stock_creates_the_pipeline_item(db_session, contract)
    _deliver_added(db_session, item)
    _stock_buys_it(db_session, item)
    db_session.refresh(contract)
    request_invoice(
        db_session, contract=contract, actor_id=uuid.uuid4(), group_id=dealership.dealer_group_id,
        plate=HandoverPlate(plate="ZH 137901", canton="ZH"), session_factory=_session_factory(engine),
    )
    return _message(db_session, "sales.contract.plate_recorded", contract.id), _plates_on(item.vehicle_id)


def _vehicle_summary_changed(db_session, engine, monkeypatch):
    """KAN-186 — a VIN correction on vehicle-mdm, from the real producer: the
    contact's party row naming the car takes the corrected VIN, once."""

    from app.contact.models.vehicle_party import VehicleParty, VehiclePartyRole
    from app.contact.services.vehicle_party import allocate_vehicle_party
    from app.vehicle.schemas.vehicle_mdm import VehicleMdmUpdate
    from app.vehicle.services.vehicle_mdm import SUMMARY_CHANGED_EVENT, create_vehicle_mdm, update_vehicle_mdm
    from tests.sales.test_sales_lifecycle_reservation import _contact

    group_id = uuid.uuid4()
    vehicle = create_vehicle_mdm(db_session, vin="WVWZZZ1KZAW000186", catalogue_variant_id=None)
    allocate_vehicle_party(
        db_session, vehicle_id=vehicle.id, contact_id=_contact(db_session, group_id).id,
        role=VehiclePartyRole.OWNER, group_id=group_id, actor_id=uuid.uuid4(), acting_dealership_id=None,
    )
    corrected = "WVWZZZ1KZAW000187"
    update_vehicle_mdm(db_session, vehicle=vehicle, data=VehicleMdmUpdate(vin=corrected), actor_id=None, tenant_id=None)
    message = _message(db_session, SUMMARY_CHANGED_EVENT, vehicle.id)

    def relabelled(db: Session) -> int:
        return db.scalar(
            select(func.count())
            .select_from(VehicleParty)
            .where(VehicleParty.vehicle_id == vehicle.id, VehicleParty.vehicle_vin == corrected)
        )

    return message, relabelled


def _vehicle_merged(db_session, engine, monkeypatch):
    """KAN-634 — a vehicle merge (FR-V-12), from the real producer: the
    duplicate's party row moves onto the survivor, once."""

    from app.contact.models.vehicle_party import VehicleParty, VehiclePartyRole
    from app.contact.services.vehicle_party import allocate_vehicle_party
    from app.vehicle.services.merge import MERGED_EVENT, merge_vehicles
    from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
    from tests.sales.test_sales_lifecycle_reservation import _contact

    group_id = uuid.uuid4()
    survivor = create_vehicle_mdm(db_session, vin="WVWZZZ1KZAW000634", catalogue_variant_id=None)
    duplicate = create_vehicle_mdm(db_session, vin="WVWZZZ1KZAW000635", catalogue_variant_id=None)
    allocate_vehicle_party(
        db_session, vehicle_id=duplicate.id, contact_id=_contact(db_session, group_id).id,
        role=VehiclePartyRole.OWNER, group_id=group_id, actor_id=uuid.uuid4(), acting_dealership_id=None,
    )
    merge_vehicles(db_session, survivor_id=survivor.id, duplicate_id=duplicate.id, actor_id=uuid.uuid4())
    message = _message(db_session, MERGED_EVENT, duplicate.id)

    def on_survivor(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(VehicleParty).where(VehicleParty.vehicle_id == survivor.id))

    return message, on_survivor


def _stock_items_on_vehicle_merged(db_session, engine, monkeypatch):
    """KAN-524 — Stock's items follow a vehicle merge (FR-V-12), from the real
    producer: the duplicate's stock car moves onto the survivor, once."""

    from app.inventory.models.stock_item import StockItem
    from app.vehicle.services.merge import MERGED_EVENT, merge_vehicles
    from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
    from tests.inventory.test_inventory_invoicing_gate import _make_dealership
    from tests.vehicle.test_vehicle_stock_holding import _bought

    item = _bought(db_session, _make_dealership(db_session).id, vin="WVWZZZ1KZAW524001")
    survivor = create_vehicle_mdm(db_session, vin="WVWZZZ1KZAW524002", catalogue_variant_id=None)
    db_session.commit()
    merge_vehicles(db_session, survivor_id=survivor.id, duplicate_id=item.vehicle_id, actor_id=uuid.uuid4())
    message = _message(db_session, MERGED_EVENT, item.vehicle_id)

    def on_survivor(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(StockItem).where(StockItem.vehicle_id == survivor.id))

    return message, on_survivor


def _published_item(db_session, monkeypatch):
    tenant_id = uuid.uuid4()
    _make_connection(db_session, _make_provider(db_session), tenant_id=tenant_id)
    item = _make_ready_item(db_session, tenant_id, vin="1HGCM82633A004352")
    publish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, actor_id=uuid.uuid4())
    db_session.commit()
    adapter = FakeMarketplaceAdapter()
    _register_fake(monkeypatch, adapter)
    return item, adapter


def _stock_item_published(db_session, engine, monkeypatch):
    """A publish: the full feed goes to the marketplace — an external call."""

    item, adapter = _published_item(db_session, monkeypatch)
    return _message(db_session, "inventory.stock_item.published", item.id), lambda db: len(adapter.transmitted)


def _stock_item_unpublished(db_session, engine, monkeypatch):
    """An unpublish: the feed without the item goes to the marketplace."""

    item, adapter = _published_item(db_session, monkeypatch)
    unpublish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, confirm=True, actor_id=uuid.uuid4())
    db_session.commit()
    return _message(db_session, "inventory.stock_item.unpublished", item.id), lambda db: len(adapter.transmitted)


def _delivered_published_item(db_session, monkeypatch):
    """KAN-957: a published car whose publish feed has gone out."""

    from app.inventory.services.marketplace_transmission import assemble_and_transmit

    item, adapter = _published_item(db_session, monkeypatch)
    assemble_and_transmit(db_session, tenant_id=item.tenant_id, channel=MarketplaceChannel.AUTOSCOUT24)
    adapter.transmitted.clear()
    return item, adapter


def _feed_due_changes(db) -> int:
    """KAN-1032 (ADR-307): the feed consumers record the feed as due; the
    window's pass sends it. Applied once, the due row counts one change."""

    from app.inventory.models.marketplace_feed_due import MarketplaceFeedDue

    return db.scalar(select(func.coalesce(func.sum(MarketplaceFeedDue.changes), 0)))


def _stock_item_listing_changed(db_session, engine, monkeypatch):
    """KAN-957: a published car's listing text changed — its feed is due again."""

    from app.inventory.schemas.publishing import ListingTextUpdate
    from app.inventory.services.publishing import update_listing_text

    item, _ = _delivered_published_item(db_session, monkeypatch)
    update_listing_text(
        db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24,
        data=ListingTextUpdate(zusatztitel="Neu"), actor_id=uuid.uuid4(),
    )
    message = _message(db_session, "inventory.stock_item.listing_changed", item.id)
    return message, _feed_due_changes


def _configuration_updated(db_session, engine, monkeypatch):
    """KAN-1310: a stock car's configuration got another colour — the car takes it, and says so once."""

    from app.vehicle.schemas.configuration import ConfigurationUpdate
    from app.vehicle.services.configuration import get_configuration_or_404, update_configuration
    from tests.configuration_test_support import listing_configuration_id

    dealership = _dealership(db_session)
    configuration_id = listing_configuration_id(db_session, dealership.id)
    item = create_stock_item(
        db_session, tenant_id=dealership.id, actor_id=None,
        data=StockItemCreate(vehicle_label="Car", condition=StockItemCondition.USED, configuration_id=configuration_id),
    )
    update_configuration(
        db_session, actor_id=uuid.uuid4(), data=ConfigurationUpdate(exterior_colour="Tornadorot"),
        configuration=get_configuration_or_404(db_session, tenant_id=dealership.id, configuration_id=configuration_id),
    )
    message = _message(db_session, "configuration.updated", configuration_id)
    return message, lambda db: db.scalar(
        select(func.count())
        .select_from(OutboxMessage)
        .where(
            OutboxMessage.event_type == "inventory.stock_item.commercial_changed", OutboxMessage.aggregate_id == item.id
        )
    )


def _stock_item_deleted(db_session, engine, monkeypatch):
    """KAN-926 — Stock deletes a pipeline car an offer is priced on: Sales marks the offer once."""

    from app.core.audit_model import AuditEvent
    from tests.cross_context.test_kan926_car_removed_from_stock import _delete_in_stock, _pipeline_car
    from tests.sales.test_sales_lifecycle_reservation import _dealership as _plain_dealership
    from tests.sales.test_sales_offer_refinements import _offer_with_vehicle

    dealership = _plain_dealership(db_session)
    item = _pipeline_car(db_session, dealership.id)
    offer = _offer_with_vehicle(db_session, dealership.id, item)
    message = _delete_in_stock(db_session, item)
    return message, lambda db: db.scalar(
        select(func.count())
        .select_from(AuditEvent)
        .where(AuditEvent.entity_id == offer.id, AuditEvent.action == "vehicle_removed_from_stock")
    )


def _stock_item_commercial_changed_for_feed(db_session, engine, monkeypatch):
    """KAN-957: a published car's price changed — its feed is due again."""

    from app.inventory.schemas.stock_item import StockItemUpdate
    from app.inventory.services.stock_item import update_stock_item

    item, _ = _delivered_published_item(db_session, monkeypatch)
    update_stock_item(
        db_session, item=item, data=StockItemUpdate(effective_price=Decimal("18500.00")), actor_id=uuid.uuid4()
    )
    message = db_session.scalars(
        select(OutboxMessage)
        .where(
            OutboxMessage.event_type == "inventory.stock_item.commercial_changed",
            OutboxMessage.aggregate_id == item.id,
        )
        .order_by(OutboxMessage.occurred_at.desc(), OutboxMessage.id.desc())
    ).first()
    return message, _feed_due_changes


def _website_listing_changed(db_session, engine, monkeypatch):
    """KAN-225: a car listed on the Betrieb's website — the public stock
    projection gains its row."""

    from app.inventory.services.website_listing import list_on_website
    from app.reporting.models.public_stock_listing import PublicStockListing
    from tests.website_listing_support import ready_item, website_ready_dealership

    item = ready_item(db_session, website_ready_dealership(db_session))
    list_on_website(db_session, item=item, actor_id=uuid.uuid4())
    message = _message(db_session, "inventory.stock_item.website_listing_changed", item.id)
    return message, lambda db: db.scalar(
        select(func.count()).select_from(PublicStockListing).where(PublicStockListing.is_listed.is_(True))
    )


def _push_user(db_session, monkeypatch):
    """KAN-216: a user with one live Web Push subscription and a recording
    sender in place of the (unbuilt) VAPID adapter."""

    from app.platform.identity.models.auth_session import AuthSession
    from app.platform.identity.models.user import User, UserRole, UserStatus
    from app.platform.identity.services import push_subscriptions
    from app.platform.reference.services import web_push
    from app.platform.reference.services.web_push import PushOutcome

    dealership = _dealership(db_session)
    user = User(
        tenant_id=dealership.id, first_name="Ada", last_name="Push", email=f"push-{uuid.uuid4().hex[:8]}@example.ch",
        role=UserRole.SALES, access_roles=[], is_dealer_manager=False, status=UserStatus.ACTIVE,
        auth_identity_id=str(uuid.uuid4()),
    )
    db_session.add(user)
    db_session.flush()
    now = dt.datetime.now(dt.UTC)
    session = AuthSession(
        user_id=user.id, dealership_id=dealership.id, amr=["pwd"], idle_expires_at=now + dt.timedelta(hours=1),
        absolute_expires_at=now + dt.timedelta(hours=2),
    )
    db_session.add(session)
    db_session.flush()
    push_subscriptions.register(
        db_session, user_id=user.id, session_id=session.id, endpoint="https://push.example.test/redelivery",
        p256dh="BPeerKey", auth="authsecret",
    )
    db_session.commit()
    sent: list = []

    class _Recording:
        def public_key(self):
            return "BTestKey"

        def send(self, target, message):
            sent.append(message)
            return PushOutcome.DELIVERED

    monkeypatch.setattr(web_push, "_sender", _Recording())
    return user, sent


def _notification_delivered(db_session, engine, monkeypatch):
    """A delivered security notification: its title and link are pushed."""

    from app.platform.identity.services import notifications
    from app.platform.identity.services.notification_catalogue import NotificationEventCode

    user, sent = _push_user(db_session, monkeypatch)
    notification_id = notifications.notify(
        db_session, NotificationEventCode.ACCOUNT_LOCKED, user_id=user.id, dealership_id=user.tenant_id,
        subject=notifications.NotificationSubject(type="user", id=user.id, link="/account/security"),
    )
    db_session.commit()
    return _message(db_session, notifications.DELIVERED_EVENT, notification_id), lambda db: len(sent)


def _digest_released(db_session, engine, monkeypatch):
    """The day's digest, released by the producer itself: one pointer to the
    inbox is pushed."""

    from app.platform.identity.models.notification import Notification
    from app.platform.identity.services import notifications

    user, sent = _push_user(db_session, monkeypatch)
    db_session.add(
        Notification(
            user_id=user.id, dealership_id=user.tenant_id, event_code="security.account_locked", subject_type="user",
            subject_id=user.id, link="/account/security", params={}, delivered_at=None,
        )
    )
    db_session.flush()
    notifications.release_digests(db_session)
    db_session.commit()
    return _message(db_session, notifications.DIGEST_RELEASED_EVENT, user.id), lambda db: len(sent)


def _connected_account_revoked(db_session, engine, monkeypatch):
    """KAN-412 — a revoked connected account, from the real producer: the
    provider's registered revoker ends the grant there once, and the end is
    recorded once (the reference dropped, an audit row)."""

    from app.core.audit_model import AuditEvent
    from app.platform.identity.models.connected_account import (
        ConnectedAccountProvider,
        ConnectedAccountStatus,
        UserConnectedAccount,
    )
    from app.platform.identity.models.user import User, UserRole, UserStatus
    from app.platform.identity.services import connected_account

    dealership = _dealership(db_session)
    user = User(
        tenant_id=dealership.id, first_name="Ada", last_name="Grant", email=f"grant-{uuid.uuid4().hex[:8]}@example.ch",
        role=UserRole.SALES, access_roles=[], is_dealer_manager=False, status=UserStatus.ACTIVE,
        auth_identity_id=str(uuid.uuid4()),
    )
    db_session.add(user)
    db_session.flush()
    account = UserConnectedAccount(
        user_id=user.id, provider=ConnectedAccountProvider.MICROSOFT_365, external_account_id=str(uuid.uuid4()),
        scopes=["Mail.Send"], secret_ref=f"infisical://connected-accounts/{uuid.uuid4()}",
        status=ConnectedAccountStatus.ACTIVE, linked_at=dt.datetime.now(dt.UTC),
    )
    db_session.add(account)
    db_session.flush()
    connected_account.revoke(db_session, account=account, user=user, actor_id=user.id, reason=connected_account.REASON_USER)
    db_session.commit()
    ended: list = []
    monkeypatch.setitem(connected_account._REVOKERS, ConnectedAccountProvider.MICROSOFT_365, ended.append)

    def ends_recorded(db: Session) -> int:
        return db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.entity_id == user.id, AuditEvent.action == "connected_account_provider_ended")
        )

    return _message(db_session, connected_account.REVOKED_EVENT, account.id), ends_recorded


def _connection_expiry_approaching(db_session, engine, monkeypatch):
    """KAN-222 — integration's fact from the real producer (the daily expiry
    check at T-7): platform raises the manager's `administration`
    notification once."""

    from app.integration.models.connection import IntegrationConnection
    from app.integration.models.provider import IntegrationProvider
    from app.integration.schemas.connection import ConnectionCreate
    from app.integration.services import connections as connection_service
    from app.integration.services import notifications as expiry_service
    from app.platform.identity.models.notification import Notification
    from app.platform.identity.models.user import User, UserRole, UserStatus

    dealership = _dealership(db_session)
    manager = User(
        tenant_id=dealership.id, first_name="Ada", last_name="Manager", email=f"mgr-{uuid.uuid4().hex[:8]}@example.ch",
        role=UserRole.SALES, access_roles=[], is_dealer_manager=True, status=UserStatus.ACTIVE,
        auth_identity_id=str(uuid.uuid4()),
    )
    provider = IntegrationProvider(
        provider_code="auto_i_dat_mock", category="vehicle_data", display_name="Demo", auth_type="none",
        required_secret_slots=[], capability_codes=["ident_basis"],
    )
    db_session.add_all([manager, provider])
    db_session.commit()
    connection = connection_service.create_connection(
        db_session, tenant_id=dealership.id,
        data=ConnectionCreate(provider_id=provider.id, display_name="Demo", environment="sandbox"),
        actor_id=None,
    )
    today = dt.date(2026, 11, 14)
    row = db_session.get(IntegrationConnection, connection.id)
    row.expires_at = dt.datetime.combine(today + dt.timedelta(days=7), dt.time(12), tzinfo=dt.UTC)
    db_session.commit()
    assert len(expiry_service.check_and_send_expiry_warnings(db_session, today=today)) == 1

    def raised(db: Session) -> int:
        return db.scalar(
            select(func.count()).select_from(Notification).where(Notification.subject_id == connection.id)
        )

    return _message(db_session, expiry_service.EXPIRY_APPROACHING_EVENT, connection.id), raised


def _stock_ageing_threshold_crossed(db_session, engine, monkeypatch):
    """KAN-926 — Stock's fact from the real producer (the nightly check, a car that has stood
    30 days): platform tells the manager once."""

    from app.platform.identity.models.notification import Notification
    from tests.integration.test_integration_expiry_administration_notification import _user
    from tests.platform.test_kan926_stock_ageing_notification import _betrieb, _fact

    dealership = _betrieb(db_session)
    manager = _user(db_session, dealership.id, manager=True)
    message = _fact(db_session, dealership.id)

    def told(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == manager.id))

    return message, told


def _workshop_job_stopped(db_session, engine, monkeypatch):
    """KAN-861 — Aftersales' stopped-job fact from the real producer, naming one
    clocked technician: platform tells them once."""

    from app.platform.identity.models.notification import Notification
    from tests.workshop_job_stopped_support import make_stopped_fact, technician

    dealership = _dealership(db_session)
    tom = technician(db_session, dealership.id)
    message = make_stopped_fact(db_session, dealership.id, [tom.id])

    def told(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == tom.id))

    return message, told


def _workshop_position_done(db_session, engine, monkeypatch):
    """KAN-814 part 2a — Aftersales' position-done fact from the real producer, naming
    the technician who marked it and one colleague whose clock it ended: platform tells
    the colleague once, never the one who marked it."""

    from app.platform.identity.models.notification import Notification
    from tests.workshop_job_stopped_support import make_position_done_fact, technician

    dealership = _dealership(db_session)
    marco = technician(db_session, dealership.id, name="Marco")
    lea = technician(db_session, dealership.id, name="Lea")
    message = make_position_done_fact(db_session, dealership.id, done_by=marco.id, people=[marco.id, lea.id])

    def told(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == lea.id))

    return message, told


def _workshop_clock_added(db_session, engine, monkeypatch):
    """KAN-1005 (ruling 211) — Aftersales' clock-added fact, the desk having added worked time
    for Lea: platform tells Lea once."""

    from app.platform.identity.models.notification import Notification
    from tests.workshop_job_stopped_support import make_clock_added_fact, technician

    dealership = _dealership(db_session)
    lea = technician(db_session, dealership.id, name="Lea")
    message = make_clock_added_fact(db_session, dealership.id, person=lea.id, recorded_by=uuid.uuid4())

    def told(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == lea.id))

    return message, told

def _workshop_clock_corrected(db_session, engine, monkeypatch):
    """KAN-814 part 3b — Aftersales' clock-corrected fact from the real producer, the desk
    having corrected Lea's clock: platform tells Lea once."""

    from app.platform.identity.models.notification import Notification
    from tests.workshop_job_stopped_support import make_clock_corrected_fact, technician

    dealership = _dealership(db_session)
    lea = technician(db_session, dealership.id, name="Lea")
    message = make_clock_corrected_fact(db_session, dealership.id, person=lea.id, corrected_by=uuid.uuid4())

    def told(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == lea.id))

    return message, told


def _workshop_quality_check_failed(db_session, engine, monkeypatch):
    """KAN-815 — Aftersales' failed-check fact from the real producer, Lea having clocked on
    the order: platform tells Lea once."""

    from app.platform.identity.models.notification import Notification
    from tests.workshop_job_stopped_support import make_quality_check_failed_fact, technician

    dealership = _dealership(db_session)
    lea = technician(db_session, dealership.id, name="Lea")
    message = make_quality_check_failed_fact(db_session, dealership.id, people=[lea.id], checked_by=uuid.uuid4())

    def told(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == lea.id))

    return message, told


def _bookings_released(db_session, engine, monkeypatch):
    """KAN-866 — Aftersales' release-decided fact from the real producer, for an
    order whose advisor did not make the change: platform tells the advisor once."""

    from app.platform.identity.models.notification import Notification
    from tests.bookings_released_support import make_released_fact
    from tests.workshop_job_stopped_support import technician

    dealership = _dealership(db_session)
    advisor = technician(db_session, dealership.id, name="Sandra")
    message = make_released_fact(db_session, dealership.id, advisor_id=advisor.id, decided_by=uuid.uuid4())

    def told(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == advisor.id))

    return message, told


def _offboarded_betrieb(db_session, monkeypatch):
    """KAN-218 — an offboarded Betrieb with one delivered AutoScout24 listing
    and its connection, and the real producer's `platform.dealership.offboarded` row."""

    from app.inventory.services import marketplace_transmission
    from app.platform.administration.services import offboarding

    dealership = _dealership(db_session)
    connection = _make_connection(db_session, _make_provider(db_session), tenant_id=dealership.id)
    item = _make_ready_item(db_session, dealership.id, vin="1HGCM82633A004218")
    publish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, actor_id=uuid.uuid4())
    adapter = FakeMarketplaceAdapter()
    _register_fake(monkeypatch, adapter)
    marketplace_transmission.assemble_and_transmit(
        db_session, tenant_id=dealership.id, channel=MarketplaceChannel.AUTOSCOUT24
    )
    offboarding.publish_offboarded(db_session, dealership=dealership, offboarded_at=offboarding.utcnow())
    db_session.commit()
    return _message(db_session, offboarding.OFFBOARDED_EVENT_TYPE, dealership.id), adapter, connection


def _listings_withdrawn_on_offboarded(db_session, engine, monkeypatch):
    """Stock withdraws the live listing: one empty feed to the marketplace."""

    message, adapter, _connection = _offboarded_betrieb(db_session, monkeypatch)
    return message, lambda db: len(adapter.transmitted)


def _disable_audits(connection_id: uuid.UUID) -> Measure:
    from app.core.audit_model import AuditEvent

    def disabled(db: Session) -> int:
        return db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.entity_id == connection_id, AuditEvent.action == "disable")
        )

    return disabled


def _connections_disabled_on_offboarded(db_session, engine, monkeypatch):
    """Integration disables a connection Stock does not publish through (the
    demo vehicle-data provider's): one `disable` audit row."""

    from app.integration.models.provider import IntegrationProvider
    from app.integration.schemas.connection import ConnectionCreate
    from app.integration.services import connections as connection_service

    message, _adapter, _marketplace = _offboarded_betrieb(db_session, monkeypatch)
    provider = IntegrationProvider(
        provider_code="auto_i_dat_mock", category="vehicle_data", display_name="Demo", auth_type="none",
        required_secret_slots=[], capability_codes=["ident_basis"],
    )
    db_session.add(provider)
    db_session.commit()
    connection = connection_service.create_connection(
        db_session, tenant_id=message.tenant_id,
        data=ConnectionCreate(provider_id=provider.id, display_name="Demo", environment="sandbox"),
        actor_id=uuid.uuid4(),
    )
    return message, _disable_audits(connection.id)


def _marketplace_connections_disabled_on_withdrawn(db_session, engine, monkeypatch):
    """KAN-218 — Stock's withdrawn fact from the real producer (its consumer of
    the offboarded fact): Integration disables the marketplace connection,
    one `disable` audit row."""

    from app.inventory.consumers import handle_dealership_offboarded_message

    offboarded, _adapter, connection = _offboarded_betrieb(db_session, monkeypatch)
    handle_dealership_offboarded_message(db_session, offboarded)
    db_session.commit()
    return _message(db_session, "inventory.dealership_listings.withdrawn", offboarded.tenant_id), _disable_audits(
        connection.id
    )


def _configuration_taken(event_type: str, take) -> Fixture:
    """KAN-270 — a host takes a configuration, from the real producer:
    vehicle stamps it taken, once (`first_taken_at`, never moved)."""

    def fixture(db_session, engine, monkeypatch):
        from app.vehicle.models.configuration import VehicleConfiguration
        from tests.cross_context.test_configurator_hosts import _dealership as _hosts_dealership

        configuration_id, aggregate_id = take(db_session, _hosts_dealership(db_session))

        def stamped(db: Session) -> int:
            return db.scalar(
                select(func.count())
                .select_from(VehicleConfiguration)
                .where(VehicleConfiguration.id == configuration_id, VehicleConfiguration.first_taken_at.is_not(None))
            )

        return _message(db_session, event_type, aggregate_id), stamped

    return fixture


def _offer_takes(db_session, dealership):
    from app.sales.schemas.offer import OfferUpdate
    from app.sales.services.offer import create_offer, update_offer
    from tests.cross_context.test_configurator_hosts import _build_configuration

    config = _build_configuration(db_session, dealership.id)
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    update_offer(db_session, offer=offer, group_id=uuid.uuid4(), data=OfferUpdate(configuration_id=config.id), actor_id=None)
    return config.id, offer.id


def _contract_takes(db_session, dealership):
    from app.sales.schemas.contract import ContractUpdate
    from app.sales.services.contract import update_contract
    from tests.cross_context.test_configurator_hosts import _build_configuration
    from tests.sales.test_sales_contract_edit import _contact_born_contract

    config = _build_configuration(db_session, dealership.id)
    contract = _contact_born_contract(db_session, dealership.id, uuid.uuid4())
    update_contract(
        db_session, contract=contract, group_id=uuid.uuid4(), data=ContractUpdate(configuration_id=config.id), actor_id=None
    )
    return config.id, contract.id


def _stock_item_added_takes(db_session, dealership):
    from tests.cross_context.test_configurator_hosts import _record_configuration
    from tests.vehicle.test_vehicle_configuration_retention import _pipeline_item

    config = _record_configuration(db_session, dealership.id)
    return config.id, _pipeline_item(db_session, dealership.id, config.id).id


def _stock_item_attach_takes(db_session, dealership):
    from app.inventory.services.stock_item import attach_configuration
    from tests.cross_context.test_configurator_hosts import _record_configuration
    from tests.vehicle.test_vehicle_configuration_retention import _pipeline_item

    config = _record_configuration(db_session, dealership.id)
    item = _pipeline_item(db_session, dealership.id, None)
    attach_configuration(db_session, item=item, configuration_id=config.id, actor_id=uuid.uuid4())
    return config.id, item.id


def _valuation_takes(db_session, dealership):
    from tests.cross_context.test_configurator_hosts import _record_configuration
    from tests.vehicle.test_vehicle_configuration_retention import _valuation

    config = _record_configuration(db_session, dealership.id)
    return config.id, _valuation(db_session, dealership.id, config.id).id


def _service_order_takes(db_session, dealership, *, plate_answer=None):
    """KAN-862 — a workshop order for a car before its VIN, through the real `create_order`."""

    from app.aftersales.services.service_order import create_order
    from app.contact.models.contact import Contact, ContactLifecycleStatus
    from app.platform.organisation.models.dealership import Location
    from tests.aftersales.service_order_support import make_car_before_vin

    location = Location(tenant_id=dealership.id, name="Werkstatt")
    contact = Contact(
        group_id=dealership.dealer_group_id, contact_number=f"K-{uuid.uuid4().hex[:10]}", contact_type="business",
        company_name="Muster AG", language="de", lifecycle_status=ContactLifecycleStatus.ACTIVE,
    )
    db_session.add_all([location, contact])
    db_session.commit()
    actor_id = uuid.uuid4()
    configuration_id = make_car_before_vin(
        db_session, SimpleNamespace(id=dealership.id, user_id=actor_id), plate="ZH 862 270"
    )
    order = create_order(
        db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, actor_id=actor_id,
        location_id=location.id, contact_id=contact.id, invoice_recipient_contact_id=None, driver_contact_id=None,
        vehicle_id=None, vehicle_configuration_id=configuration_id, plate_answer=plate_answer,
    )
    return configuration_id, order.id


def _vin_entered(db_session, *, arrive: bool):
    """KAN-862 PR-3 — a workshop order for a car before its VIN (the real `create_order`), its car
    received when asked, then its VIN entered through the real producer `enter_vin`."""

    from app.aftersales.models.service_order import ServiceOrder
    from app.aftersales.services import stays, vin_arrival
    from tests.cross_context.test_configurator_hosts import _dealership as _hosts_dealership

    dealership = _hosts_dealership(db_session)
    configuration_id, order_id = _service_order_takes(db_session, dealership)
    order = db_session.get(ServiceOrder, order_id)
    stay = None
    if arrive:
        stay = stays.receive_car(
            db_session, tenant_id=order.tenant_id, order_id=order.id, expected_version=order.version,
            actor_id=uuid.uuid4(), data=stays.ArrivalInput(mileage=61_200),
        )
        db_session.refresh(order)
    order = vin_arrival.enter_vin(
        db_session, tenant_id=order.tenant_id, group_id=dealership.dealer_group_id, order_id=order.id,
        expected_version=order.version,
        vin="WVWZZZ1KZAW862301", actor_id=uuid.uuid4(),
    )
    return configuration_id, order, stay


def _order_plate_answered(db_session, engine, monkeypatch):
    """KAN-942 — «Neuer Auftrag» took in a new car on another car's plate: that car loses it, once."""

    from app.aftersales.services.service_order import PLATE_ANSWERED_EVENT
    from app.core.audit_model import AuditEvent
    from app.vehicle.services.plate import PlateVersionRef
    from app.vehicle.services.workshop_plate import PlateAnswer
    from tests.aftersales.service_order_support import make_vehicle
    from tests.cross_context.test_configurator_hosts import _dealership as _hosts_dealership
    from tests.plate_support import seed_plate

    dealership = _hosts_dealership(db_session)
    held = seed_plate(
        db_session, vehicle_id=make_vehicle(db_session), group_id=dealership.dealer_group_id, plate="ZH 862270"
    )
    plate_id = held.id
    _, order_id = _service_order_takes(
        db_session, dealership, plate_answer=PlateAnswer(move_from=[PlateVersionRef(plate_id, held.version)])
    )

    def ended(db: Session) -> int:
        return db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.entity_id == plate_id, AuditEvent.action == "plate_ended")
        )

    return _message(db_session, PLATE_ANSWERED_EVENT, order_id), ended


def _odometer_on_vin_entered(db_session, engine, monkeypatch):
    """KAN-862 PR-3 — the VIN arrives for a car received before it: vehicle records the arrival's
    mileage on the record, once."""

    from app.aftersales.services import vin_arrival
    from app.vehicle.models.vehicle_history import VehicleOdometerReading

    _, order, stay = _vin_entered(db_session, arrive=True)

    def readings(db: Session) -> int:
        return db.scalar(
            select(func.count()).select_from(VehicleOdometerReading)
            .where(VehicleOdometerReading.vehicle_id == order.vehicle_id)
        )

    return _message(db_session, vin_arrival.STAY_VEHICLE_IDENTIFIED_EVENT, stay.id), readings


def _order_bookings_on_vehicle_identified(db_session, engine, monkeypatch):
    """KAN-862 PR-3 (ADR-242 T3) — the VIN arrives: planning moves the order's booking that carried
    the configuration as its car to the record, once."""

    import datetime as dt_

    from app.aftersales.models.service_order import ServiceOrder
    from app.aftersales.services import vin_arrival
    from app.planning.models.booking import Booking, BookingKind, BookingStatus

    def booked(configuration_id: uuid.UUID, order: ServiceOrder) -> None:
        now = dt_.datetime.now(dt_.UTC)
        db_session.add(Booking(
            tenant_id=order.tenant_id, kind=BookingKind.DROP_OFF, status=BookingStatus.BOOKED,
            starts_at=now + dt_.timedelta(days=2), ends_at=now + dt_.timedelta(days=2, minutes=30),
            reference_type="aftersales.order", reference_id=order.id, reference_label=order.order_number,
            reference_label_refreshed_at=now, vehicle_id=configuration_id, vehicle_label=order.vehicle_label,
            vehicle_label_refreshed_at=now,
        ))
        db_session.commit()

    from tests.cross_context.test_configurator_hosts import _dealership as _hosts_dealership

    dealership = _hosts_dealership(db_session)
    configuration_id, order_id = _service_order_takes(db_session, dealership)
    order = db_session.get(ServiceOrder, order_id)
    booked(configuration_id, order)
    order = vin_arrival.enter_vin(
        db_session, tenant_id=order.tenant_id, group_id=dealership.dealer_group_id, order_id=order.id,
        expected_version=order.version,
        vin="WVWZZZ1KZAW862302", actor_id=uuid.uuid4(),
    )

    def on_record(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(Booking).where(Booking.vehicle_id == order.vehicle_id))

    return _message(db_session, vin_arrival.VEHICLE_IDENTIFIED_EVENT, order.id), on_record


def _planner_bookings_on_vehicle_merged(db_session, engine, monkeypatch):
    """KAN-939 — a vehicle merge: planning moves the booking carrying the merged record to the
    survivor, once."""

    import datetime as dt_

    from app.planning.models.booking import Booking, BookingKind, BookingStatus
    from app.vehicle.services.merge import MERGED_EVENT, merge_vehicles
    from app.vehicle.services.vehicle_mdm import create_vehicle_mdm

    survivor = create_vehicle_mdm(db_session, vin="WVWZZZ1KZAW939001", catalogue_variant_id=None)
    duplicate = create_vehicle_mdm(db_session, vin="WVWZZZ1KZAW939002", catalogue_variant_id=None)
    now = dt_.datetime.now(dt_.UTC)
    db_session.add(Booking(
        tenant_id=uuid.uuid4(), kind=BookingKind.DROP_OFF, status=BookingStatus.BOOKED,
        starts_at=now + dt_.timedelta(days=2), ends_at=now + dt_.timedelta(days=2, minutes=30),
        reference_type="aftersales.order", reference_id=uuid.uuid4(), reference_label="SA-939",
        reference_label_refreshed_at=now, vehicle_id=duplicate.id, vehicle_label="VW Golf",
        vehicle_label_refreshed_at=now,
    ))
    db_session.commit()
    merge_vehicles(db_session, survivor_id=survivor.id, duplicate_id=duplicate.id, actor_id=uuid.uuid4())
    message = _message(db_session, MERGED_EVENT, duplicate.id)

    def on_survivor(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(Booking).where(Booking.vehicle_id == survivor.id))

    return message, on_survivor


def _stock_holding_item(db_session) -> StockItem:
    """KAN-667 — a car bought into stock through the production path (the
    booking promotes it: `vin_assigned`)."""

    dealership = _make_dealership(db_session)
    item = create_stock_item(
        db_session,
        tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="VW Golf", condition=StockItemCondition.USED, vin="WVWZZZ1KZAW667101"),
        actor_id=uuid.uuid4(),
    )
    item = _bought(db_session, item, odometer_km=42_000)
    db_session.commit()
    return item


def _bought(db_session, item: StockItem, *, odometer_km: int) -> StockItem:
    return record_purchase(
        db_session, item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(db_session, tenant_id=item.tenant_id, name="Hans Muster"), odometer_km=odometer_km, key_count=2, supplier_is_vat_registered=False,
            purchase_price=Decimal("20000.00"), purchase_date=dt.date(2026, 11, 1),
        ),
        actor_id=uuid.uuid4(),
    )


def _stock_holding_rows(item_id: uuid.UUID, column) -> Measure:
    def rows(db: Session) -> int:
        return db.scalar(
            select(func.count())
            .select_from(VehicleStockHolding)
            .where(VehicleStockHolding.stock_item_id == item_id, column.is_not(None))
        )

    return rows


def _stock_holding_on_vin_assigned(db_session, engine, monkeypatch):
    """KAN-667 — promotion gives the stock item its record: Vehicle's
    projection holds it once (one row naming the record)."""

    item = _stock_holding_item(db_session)
    message = _message(db_session, "inventory.pipeline_vehicle.vin_assigned", item.id)
    return message, _stock_holding_rows(item.id, VehicleStockHolding.vehicle_id)


def _record_on_stock_purchase(db_session, engine, monkeypatch):
    """KAN-949 — the bought car's record takes its mileage once (and its
    configuration's link and variant, set-if-empty)."""

    from app.vehicle.models.vehicle_history import VehicleOdometerReading

    item = _stock_holding_item(db_session)
    item.odometer_km = 48500
    db_session.commit()
    message = _message(db_session, "inventory.pipeline_vehicle.vin_assigned", item.id)
    message.payload = {**message.payload, "odometerKm": 48500}
    db_session.commit()
    vehicle_id = item.vehicle_id

    def readings(db: Session) -> int:
        return db.scalar(
            select(func.count()).select_from(VehicleOdometerReading).where(VehicleOdometerReading.vehicle_id == vehicle_id)
        )

    return message, readings


def _odometer_on_stock_purchase(db_session, engine, monkeypatch):
    """KAN-1643 — a stornoed car booked again with another km: the record takes that km once."""

    from app.vehicle.models.vehicle_history import VehicleOdometerReading

    item = _stock_holding_item(db_session)
    item = storno_purchase(
        db_session, item=item, data=PurchaseStornoRequest(reason="Falscher Kilometerstand"), actor_id=uuid.uuid4()
    )
    item = _bought(db_session, item, odometer_km=42_900)
    db_session.commit()
    message = db_session.scalars(
        select(OutboxMessage)
        .where(OutboxMessage.event_type == "inventory.stock_item.purchased", OutboxMessage.aggregate_id == item.id)
        .order_by(OutboxMessage.id.desc())
    ).first()
    vehicle_id = item.vehicle_id

    def readings(db: Session) -> int:
        return db.scalar(
            select(func.count()).select_from(VehicleOdometerReading).where(VehicleOdometerReading.vehicle_id == vehicle_id)
        )

    return message, readings


def _stock_holding_on_sold(db_session, engine, monkeypatch):
    """KAN-667 — the car is sold (Finance's invoice): the projection records
    once that it left stock."""

    item = _stock_holding_item(db_session)
    apply_finance_invoice_issued(db_session, tenant_id=item.tenant_id, stock_item_id=item.id, invoice_ref="INV-667")
    message = _message(db_session, "inventory.stock_item.sold", item.id)
    return message, _stock_holding_rows(item.id, VehicleStockHolding.left_stock_at)


def _business_profile_site(db_session, monkeypatch):
    """KAN-226 PR-3: a Betrieb's location bound to Google Business Profile
    (the fake Google of `tests/gbp_fakes.py`, Nexotec's client connection)."""

    from app.integration.models.connection import ConnectionEnvironment, ConnectionScope, IntegrationConnection
    from app.integration.models.google_business_profile import (
        GBP_PROVIDER_CODE,
        GbpBindingStatus,
        GbpLocationBinding,
    )
    from app.integration.models.provider import IntegrationProvider
    from app.integration.services import resilience
    from app.platform.organisation.models.dealership import Location
    from tests import gbp_fakes

    resilience._CIRCUITS.clear()
    fake, secrets_store = gbp_fakes.install(monkeypatch)
    provider = IntegrationProvider(
        provider_code=GBP_PROVIDER_CODE, category="marketplace", display_name="Google Business Profile",
        auth_type="oauth2", required_secret_slots=["client_secret"], required_config_keys=["clientId"],
        capability_codes=["business_profile"], supports_sandbox=False,
    )
    db_session.add(provider)
    db_session.flush()
    connection = IntegrationConnection(
        provider_id=provider.id, scope=ConnectionScope.PLATFORM, tenant_id=None, display_name="Nexotec GBP",
        environment=ConnectionEnvironment.PRODUCTION, config={"clientId": gbp_fakes.CLIENT_ID}, enabled=True,
    )
    dealership = _make_dealership(db_session)
    location = Location(
        tenant_id=dealership.id, name="Zürich", address_street="Beispielstrasse", address_house_number="1",
        address_postal_code="8001", address_locality="Zürich", phone="+41440000000", location_types=[],
    )
    db_session.add_all([connection, location])
    db_session.flush()
    binding = GbpLocationBinding(
        tenant_id=dealership.id, location_id=location.id, location_label="Zürich",
        location_label_refreshed_at=dt.datetime.now(dt.UTC), status=GbpBindingStatus.ACTIVE,
        google_account_name=gbp_fakes.ACCOUNT_1, google_location_name=gbp_fakes.LOCATION_1,
        connected_at=dt.datetime.now(dt.UTC),
    )
    db_session.add(binding)
    db_session.commit()
    secrets_store.values[(connection.id, "client_secret")] = gbp_fakes.CLIENT_SECRET
    fake.refresh_tokens.add("1//invented-refresh-redelivery")
    secrets_store.values[(binding.id, "refresh_token")] = "1//invented-refresh-redelivery"
    return fake, location, binding


def _business_profile_patches(fake):
    return lambda db: len(fake.patches())


def _business_profile_push_on(event_type: str):
    """KAN-226 PR-3 — a location fact pushes the location to its Google
    location once: one PATCH."""

    def fixture(db_session, engine, monkeypatch):
        from app.platform.organisation.services import location_facts

        fake, location, _binding = _business_profile_site(db_session, monkeypatch)
        if event_type == location_facts.LOCATION_UPDATED_EVENT:
            location_facts.publish_location_changes(db_session, location=location, changed_fields=["phone"])
        else:
            location_facts.publish_schedule_changed(db_session, location=location, changed=location_facts.CLOSURES)
        db_session.commit()
        return _message(db_session, event_type, location.id), _business_profile_patches(fake)

    return fixture


def _business_profile_activated(db_session, engine, monkeypatch):
    """KAN-226 PR-3 — the binding goes live: the location pushed once."""

    from app.integration.services import gbp_link

    fake, _location, binding = _business_profile_site(db_session, monkeypatch)
    gbp_link._publish_activated(db_session, binding)
    db_session.commit()
    return _message(db_session, gbp_link.BINDING_ACTIVATED_EVENT, binding.id), _business_profile_patches(fake)


def _business_profile_photo_jobs(db: Session) -> int:
    from app.integration.models.google_business_profile import GbpPhotoJob

    return db.scalar(select(func.count()).select_from(GbpPhotoJob)) or 0


def _business_profile_photos_on(event_type: str):
    """KAN-784 — a fact about a bound location queues one photo pass for its
    binding (one job row); the worker reads no image."""

    def fixture(db_session, engine, monkeypatch):
        from app.core.outbox import OutboxEvent
        from app.core.outbox import publish as publish_event
        from app.integration.services import gbp_link
        from app.platform.organisation.services import location_facts

        _fake, location, binding = _business_profile_site(db_session, monkeypatch)
        if event_type == location_facts.LOCATION_UPDATED_EVENT:
            location_facts.publish_location_changes(db_session, location=location, changed_fields=["phone"])
            aggregate_id = location.id
        elif event_type == gbp_link.BINDING_ACTIVATED_EVENT:
            gbp_link._publish_activated(db_session, binding)
            aggregate_id = binding.id
        else:
            aggregate_id = uuid.uuid4()
            publish_event(
                db_session,
                OutboxEvent(
                    event_type=event_type,
                    tenant_id=location.tenant_id,
                    producer="platform",
                    aggregate_type="publishing_profile",
                    aggregate_id=aggregate_id,
                    payload={
                        "dealershipId": str(location.tenant_id),
                        "profileId": str(aggregate_id),
                        "version": 2,
                        "locationId": str(location.id),
                        "changedFields": ["imagery"],
                    },
                ),
            )
        db_session.commit()
        return _message(db_session, event_type, aggregate_id), _business_profile_photo_jobs

    return fixture


def _business_profile_push_on_dealership_updated(db_session, engine, monkeypatch):
    """KAN-785 — the Betrieb's website changed: its bound location pushed once."""

    from app.platform.organisation.models.dealership import Dealership
    from app.platform.organisation.services import dealership_facts

    fake, location, _binding = _business_profile_site(db_session, monkeypatch)
    dealership = db_session.get(Dealership, location.tenant_id)
    dealership.website = "www.garage-redelivery.example"
    dealership_facts.publish_dealership_changes(db_session, dealership=dealership, changed_fields=["website"])
    db_session.commit()
    return _message(db_session, dealership_facts.DEALERSHIP_UPDATED_EVENT, dealership.id), _business_profile_patches(
        fake
    )


def _starting_sets_on_module_granted(db_session, engine, monkeypatch):
    """KAN-808 PR-1d (ADR-222) — a Betrieb granted Aftersales: its planner
    starting sets copied once, the marker row written once."""

    from app.core.permissions import ModuleCode
    from app.planning.models.starting_set import StartingSet
    from app.platform.organisation.models.module_entitlement import ModuleEntitlement
    from app.platform.organisation.services import entitlement, entitlement_facts

    dealership = _dealership(db_session)
    entitlement.set_entitlements(
        db_session, dealership=dealership, modules={ModuleCode.AFTERSALES}, actor_id=uuid.uuid4()
    )
    row = db_session.scalars(select(ModuleEntitlement).where(ModuleEntitlement.dealership_id == dealership.id)).one()

    def markers(db: Session) -> int:
        return db.scalar(
            select(func.count()).select_from(StartingSet).where(StartingSet.tenant_id == dealership.id)
        )

    return _message(db_session, entitlement_facts.MODULE_ENTITLEMENT_GRANTED_EVENT, row.id), markers


def _starting_units_on_module_granted(db_session, engine, monkeypatch):
    """KAN-963 (rulings 196, 213 and 219; checks 201 and 209) — a Betrieb granted Aftersales:
    Nexotec's five units and seven article groups copied once into Parts' lists. The measure
    counts complete copies — the fewer of the two sets' marker rows, both written in the copy's
    transaction; that nothing is copied twice is `tests/parts/test_kan963_starting_units.py` and
    `test_kan963_starting_article_groups.py`."""

    from app.core.permissions import ModuleCode
    from app.parts.models.starting_set import StartingSet
    from app.platform.organisation.models.module_entitlement import ModuleEntitlement
    from app.platform.organisation.services import entitlement, entitlement_facts

    dealership = _dealership(db_session)
    entitlement.set_entitlements(
        db_session, dealership=dealership, modules={ModuleCode.AFTERSALES}, actor_id=uuid.uuid4()
    )
    row = db_session.scalars(select(ModuleEntitlement).where(ModuleEntitlement.dealership_id == dealership.id)).one()

    def markers(db: Session) -> int:
        counts = {
            set_code: count
            for set_code, count in db.execute(
                select(StartingSet.set_code, func.count())
                .where(StartingSet.tenant_id == dealership.id)
                .group_by(StartingSet.set_code)
            ).all()
        }
        return min(counts.get("units", 0), counts.get("article_groups", 0))

    return _message(db_session, entitlement_facts.MODULE_ENTITLEMENT_GRANTED_EVENT, row.id), markers


def _order_booking_fact(event_type: str, status: str, version: int) -> Fixture:
    """KAN-812 (criterion 6) — a planning booking fact of an order's work, from
    planning's own producer (`booking_facts.publish_booking_fact`): Aftersales'
    projection holds the booking at that version once (the measure counts rows
    at the fact's version)."""

    def fixture(db_session, engine, monkeypatch):
        from app.aftersales.models.order_planning import ServiceOrderBooking
        from app.core.base import utcnow
        from app.planning.public import (
            BookedResource,
            BookingKind,
            BookingRecord,
            BookingStatus,
            LabelledId,
            Reference,
            ResourceKind,
        )
        from app.planning.services.booking_facts import publish_booking_fact
        from tests.aftersales.service_order_support import insert_order

        tenant_id = uuid.uuid4()
        order_id = insert_order(db_session, tenant_id=tenant_id, contact_id=uuid.uuid4(), vehicle_id=uuid.uuid4())
        booking_id = uuid.uuid4()
        starts = utcnow().replace(microsecond=0) + dt.timedelta(days=1)
        record = BookingRecord(
            id=booking_id, dealership_id=tenant_id, kind=BookingKind.WORK, status=BookingStatus(status),
            starts_at=starts, ends_at=starts + dt.timedelta(hours=2),
            resources=(BookedResource(resource_id=uuid.uuid4(), kind=ResourceKind.WORKPLACE, label="Bühne 1"),),
            reference=Reference(type="aftersales.order", id=order_id, label="W-1"),
            job=LabelledId(id=uuid.uuid4(), label="Service"), vehicle=LabelledId(id=uuid.uuid4(), label="VW Golf"),
            note=None, replan=None, overruled_warnings=(),
            released_at=utcnow() if status == "released" else None, version=version,
        )
        publish_booking_fact(db_session, event_type=event_type, record=record)
        db_session.commit()
        message = _message(db_session, event_type, booking_id)

        def at_version(db: Session) -> int:
            return db.scalar(
                select(func.count()).select_from(ServiceOrderBooking).where(
                    ServiceOrderBooking.booking_id == booking_id, ServiceOrderBooking.booking_version == version
                )
            )

        return message, at_version

    return fixture


def _sample_names_on_dealership_updated(db_session, engine, monkeypatch):
    """KAN-841 — the Betrieb's correspondence language changed: its untouched
    planner samples renamed once (one `starting_set_renamed` audit row)."""

    from app.core.audit_model import AuditEvent
    from app.core.i18n import SwissLanguage
    from app.planning.services.starting_sets import copy_starting_sets
    from app.platform.organisation.services import dealership_facts

    dealership = _dealership(db_session)
    copy_starting_sets(db_session, dealership_id=dealership.id, source_event_id=None)
    dealership.default_correspondence_language = SwissLanguage.FR
    dealership.version += 1
    dealership_facts.publish_dealership_changes(
        db_session, dealership=dealership, changed_fields=["default_correspondence_language"]
    )
    db_session.commit()

    def renames(db: Session) -> int:
        return db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.tenant_id == dealership.id,
                AuditEvent.entity_type == "planning_starting_set",
                AuditEvent.action == "starting_set_renamed",
            )
        )

    return _message(db_session, dealership_facts.DEALERSHIP_UPDATED_EVENT, dealership.id), renames


def _person_hours_on_pattern_changed(db_session, engine, monkeypatch):
    """KAN-1872 (ADR-522) — a person's working pattern entered: the planner holds one copy of it."""

    from app.planning.models.person_hours import PersonHours
    from app.worktime.services.pattern_facts import PATTERN_CHANGED_EVENT, publish_pattern_changed
    from tests.worktime_support import add_pattern, add_person

    dealership = _dealership(db_session)
    person = add_person(db_session, dealership.id, uuid.uuid4())
    add_pattern(db_session, person)
    publish_pattern_changed(db_session, person)
    db_session.commit()

    def copies(db: Session) -> int:
        return db.scalar(
            select(func.count()).select_from(PersonHours).where(
                PersonHours.tenant_id == dealership.id, PersonHours.user_id == person.user_id
            )
        )

    return _message(db_session, PATTERN_CHANGED_EVENT, person.id), copies


def _breaks_on_break_changed(db_session, engine, monkeypatch):
    """KAN-1874 (ADR-522) — a fixed break entered: the planner holds one copy of it."""

    from app.planning.models.fixed_break import FixedBreak
    from app.worktime.services.break_facts import BREAK_CHANGED_EVENT, publish_break_changed
    from tests.worktime_support import add_break

    dealership = _dealership(db_session)
    row = add_break(db_session, dealership.id)
    publish_break_changed(db_session, row)
    db_session.commit()

    def copies(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(FixedBreak).where(FixedBreak.break_id == row.id))

    return _message(db_session, BREAK_CHANGED_EVENT, row.id), copies


def _absence_copied(event_type: str) -> Fixture:
    """KAN-1874 (ADR-522) — an absence's fact: the planner holds one copy of it."""

    def fixture(db_session, engine, monkeypatch):
        from app.planning.models.person_absence import PersonAbsence

        message, _ = _absence_told(event_type)(db_session, engine, monkeypatch)
        absence_id = message.aggregate_id

        def copies(db: Session) -> int:
            return db.scalar(
                select(func.count()).select_from(PersonAbsence).where(PersonAbsence.absence_id == absence_id)
            )

        return message, copies

    return fixture


def _absence_told(event_type: str) -> Fixture:
    """KAN-1873: an absence's fact from its real producer, Sandra being the only manager: she is told of
    Marco's request, he of what she did, each once."""

    def fixture(db_session, engine, monkeypatch):
        from app.platform.identity.models.notification import Notification
        from app.worktime.models.absence import AbsenceOccasion
        from app.worktime.services.absence_facts import publish_absence
        from tests.workshop_job_stopped_support import technician
        from tests.worktime_support import absence, category

        dealership = _dealership(db_session)
        sandra = technician(db_session, dealership.id, name="Sandra")
        sandra.is_dealer_manager = True
        marco = technician(db_session, dealership.id, name="Marco")
        asked = event_type == "worktime.absence.requested"
        occasion, actor, told = {
            "worktime.absence.requested": (AbsenceOccasion.REQUESTED, marco, sandra),
            "worktime.absence.approved": (AbsenceOccasion.ENTERED, sandra, marco),
            "worktime.absence.changed": (AbsenceOccasion.CHANGED, sandra, marco),
            "worktime.absence.cancelled": (AbsenceOccasion.CANCELLED, sandra, marco),
        }[event_type]
        kind = category(dealership.id, needs_approval=asked)
        db_session.add(kind)
        db_session.flush()
        row = absence(kind, marco.id, dt.date(2027, 5, 6))
        db_session.add(row)
        db_session.flush()
        publish_absence(db_session, row, kind, occasion, actor_id=actor.id, actor_name="Wer es tat")
        db_session.commit()

        def notices(db: Session) -> int:
            return db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == told.id))

        return _message(db_session, event_type, row.id), notices

    return fixture


def _worktime_corrected(db_session, engine, monkeypatch):
    """KAN-1876: Sandra corrected Marco's working time, stated by the real producer: he is told once."""

    from app.platform.identity.models.notification import Notification
    from app.worktime.services.day_facts import DAY_CORRECTED_EVENT, DayCorrection, publish_day_corrected
    from tests.workshop_job_stopped_support import technician
    from tests.worktime_support import add_person, presence

    dealership = _dealership(db_session)
    marco = technician(db_session, dealership.id, name="Marco")
    came = dt.datetime(2027, 1, 4, 6, 28, tzinfo=dt.UTC)
    row = presence(add_person(db_session, dealership.id, marco.id, "Marco"), came, came + dt.timedelta(hours=4))
    db_session.add(row)
    db_session.flush()
    publish_day_corrected(
        db_session, row, DayCorrection.TIMES, user_id=marco.id, corrected_by=uuid.uuid4(), corrected_by_name="Sandra"
    )
    db_session.commit()

    def notices(db: Session) -> int:
        return db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == marco.id))

    return _message(db_session, DAY_CORRECTED_EVENT, row.id), notices


def _absence_category_names_on_dealership_updated(db_session, engine, monkeypatch):
    """KAN-1873 (KAN-841's rule) — the Betrieb's correspondence language changed: its absence
    categories that are still samples renamed once (one `starting_set_renamed` audit row)."""

    from app.core.audit_model import AuditEvent
    from app.core.i18n import SwissLanguage
    from app.platform.organisation.services import dealership_facts
    from app.worktime.services.starting_set import ensure_starting_set

    dealership = _dealership(db_session)
    ensure_starting_set(db_session, dealership_id=dealership.id)
    dealership.default_correspondence_language = SwissLanguage.FR
    dealership.version += 1
    dealership_facts.publish_dealership_changes(
        db_session, dealership=dealership, changed_fields=["default_correspondence_language"]
    )
    db_session.commit()

    def renames(db: Session) -> int:
        return db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.tenant_id == dealership.id,
                AuditEvent.entity_type == "worktime_starting_set",
                AuditEvent.action == "starting_set_renamed",
            )
        )

    return _message(db_session, dealership_facts.DEALERSHIP_UPDATED_EVENT, dealership.id), renames


def _unit_sample_names_on_dealership_updated(db_session, engine, monkeypatch):
    """KAN-963 (ruling 174; KAN-841's rule) — the Betrieb's correspondence language changed:
    its units that are still samples renamed once (one `starting_set_renamed` audit row of
    Parts' own starting set)."""

    from app.core.audit_model import AuditEvent
    from app.core.i18n import SwissLanguage
    from app.parts.services.starting_units import copy_starting_units
    from app.platform.organisation.services import dealership_facts

    dealership = _dealership(db_session)
    copy_starting_units(db_session, dealership_id=dealership.id, source_event_id=None)
    dealership.default_correspondence_language = SwissLanguage.FR
    dealership.version += 1
    dealership_facts.publish_dealership_changes(
        db_session, dealership=dealership, changed_fields=["default_correspondence_language"]
    )
    db_session.commit()

    def renames(db: Session) -> int:
        return db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.tenant_id == dealership.id,
                AuditEvent.entity_type == "parts_starting_set",
                AuditEvent.action == "starting_set_renamed",
            )
        )

    return _message(db_session, dealership_facts.DEALERSHIP_UPDATED_EVENT, dealership.id), renames


def _group_vehicle(event_type: str) -> Fixture:
    """KAN-1339 — a fact naming a car a dealer group has dealt with, from its real producer: the car
    is in the group's list once."""

    def fixture(db_session, engine, monkeypatch):
        from sqlalchemy import delete

        from app.vehicle.models.group_vehicle import GroupVehicle
        from tests.group_vehicle_facts import PRODUCERS

        garage = _make_dealership(db_session)
        fact = PRODUCERS[event_type](db_session, garage)
        db_session.execute(delete(GroupVehicle))  # what Vehicle's own writes of the setup noted
        db_session.commit()
        message = db_session.scalars(
            select(OutboxMessage).where(
                OutboxMessage.event_type == event_type,
                OutboxMessage.payload["vehicleId"].as_string() == str(fact.vehicle_id),
            )
        ).one()

        def known(db: Session) -> int:
            return db.scalar(
                select(func.count())
                .select_from(GroupVehicle)
                .where(GroupVehicle.vehicle_id == fact.vehicle_id, GroupVehicle.group_id == garage.dealer_group_id)
            )

        return message, known

    return fixture


_FIXTURES: dict[str, Fixture] = {
    "integration.business_profile_push_on_dealership_updated": _business_profile_push_on_dealership_updated,
    "integration.business_profile_push_on_location_updated": _business_profile_push_on("platform.location.updated"),
    "integration.business_profile_push_on_schedule_changed": _business_profile_push_on(
        "platform.location.schedule_changed"
    ),
    "integration.business_profile_push_on_binding_activated": _business_profile_activated,
    "integration.business_profile_photos_on_profile_updated": _business_profile_photos_on(
        "platform.publishing_profile.updated"
    ),
    "integration.business_profile_photos_on_location_updated": _business_profile_photos_on(
        "platform.location.updated"
    ),
    "integration.business_profile_photos_on_binding_activated": _business_profile_photos_on(
        "integration.gbp_location_binding.activated"
    ),
    "platform.connected_account_provider_revocation": _connected_account_revoked,
    "platform.administration_notification_on_connection_expiry": _connection_expiry_approaching,
    "platform.administration_notification_on_stock_ageing": _stock_ageing_threshold_crossed,
    "platform.assignment_notification_on_workshop_job_stopped": _workshop_job_stopped,
    "platform.assignment_notification_on_workshop_position_done": _workshop_position_done,
    "platform.assignment_notification_on_workshop_clock_corrected": _workshop_clock_corrected,
    "platform.assignment_notification_on_workshop_clock_added": _workshop_clock_added,
    "platform.assignment_notification_on_quality_check_failed": _workshop_quality_check_failed,
    "platform.assignment_notification_on_bookings_released": _bookings_released,
    "platform.absence_notification_on_requested": _absence_told("worktime.absence.requested"),
    "platform.absence_notification_on_approved": _absence_told("worktime.absence.approved"),
    "platform.absence_notification_on_changed": _absence_told("worktime.absence.changed"),
    "platform.absence_notification_on_cancelled": _absence_told("worktime.absence.cancelled"),
    "platform.assignment_notification_on_worktime_corrected": _worktime_corrected,
    "inventory.listings_withdrawn_on_offboarded": _listings_withdrawn_on_offboarded,
    "integration.connections_disabled_on_offboarded": _connections_disabled_on_offboarded,
    "integration.marketplace_connections_disabled_on_withdrawn": _marketplace_connections_disabled_on_withdrawn,
    "inventory.sales_contract_confirmed": _contract_confirmed,
    "inventory.sales_contract_cancelled": _contract_cancelled,
    "inventory.sales_contract_projection_on_created": _contract_projection(
        "sales.contract.created", ProjectedContractStatus.PENDING
    ),
    "inventory.sales_contract_projection_on_vehicle_changed": _contract_projection_vehicle_changed,
    "inventory.sales_contract_projection_on_confirmed": _contract_projection(
        "sales.contract.confirmed", ProjectedContractStatus.CONFIRMED
    ),
    "inventory.sales_contract_projection_on_invoice_requested": _contract_projection(
        "sales.contract.invoice_requested", ProjectedContractStatus.CONFIRMED
    ),
    "inventory.sales_contract_projection_on_cancelled": _contract_projection(
        "sales.contract.cancelled", ProjectedContractStatus.CANCELLED
    ),
    "inventory.sales_contract_projection_on_reopened": _contract_projection(
        "sales.contract.reopened", ProjectedContractStatus.PENDING
    ),
    "sales.stock_item_added": _stock_item_added,
    "sales.stock_item_purchased": _stock_item_purchased,
    "sales.stock_item_storno": _stock_item_storno,
    "sales.stock_item_cost_changed": _stock_item_cost_changed,
    "sales.stock_item_commercial_changed": _stock_item_commercial_changed,
    "sales.stock_item_deleted": _stock_item_deleted,
    "contact.stock_item_bookings_on_purchased": _booking_on_purchased,
    "contact.stock_item_bookings_on_storno": _booking_on_storno,
    "contact.trade_in_purchased": _trade_in_purchased,
    "contact.trade_in_storno": _trade_in_storno,
    "sales.contact_merged": _contact_merged,
    "inventory.contact_merged": _stock_suppliers_on_contact_merged,
    "aftersales.contact_merged": _workshop_orders_on_contact_merged,
    "parts.contact_merged": _parts_suppliers_on_contact_merged,
    "valuation.contact_merged": _valuations_on_contact_merged,
    "aftersales.vehicle_merged": _workshop_orders_on_vehicle_merged,
    "aftersales.car_names_on_plate_recorded": _workshop_cars_on_plate_fact(ended=False),
    "aftersales.car_names_on_plate_ended": _workshop_cars_on_plate_fact(ended=True),
    "aftersales.order_bookings_on_booked": _order_booking_fact("planning.booking.booked", "booked", 1),
    "aftersales.order_bookings_on_moved": _order_booking_fact("planning.booking.moved", "booked", 2),
    "aftersales.order_bookings_on_released": _order_booking_fact("planning.booking.released", "released", 3),
    "aftersales.order_bookings_on_marked_for_replanning": _order_booking_fact(
        "planning.booking.marked_for_replanning", "booked", 2
    ),
    "vehicle.odometer_from_service_visit": _odometer_from_service_visit,
    "vehicle.odometer_from_service_departure": _odometer_from_service_departure,
    "platform.labour_rate_agreements_on_contact_merged": _labour_rate_agreements_on_contact_merged,
    "sales.stock_item_reassigned": _stock_item_reassigned,
    "inventory.marketplace_transmission_on_publish": _stock_item_published,
    "reporting.public_stock_listing": _website_listing_changed,
    "inventory.marketplace_transmission_on_unpublish": _stock_item_unpublished,
    "inventory.marketplace_transmission_on_listing_changed": _stock_item_listing_changed,
    "inventory.marketplace_transmission_on_commercial_changed": _stock_item_commercial_changed_for_feed,
    "platform.web_push_on_notification": _notification_delivered,
    "platform.web_push_on_digest": _digest_released,
    "vehicle.plate_on_invoice_requested": _invoice_requested_with_plate,
    "vehicle.plate_on_contract_plate_recorded": _contract_states_its_plate,
    "contact.vehicle_party_labels_on_summary_changed": _vehicle_summary_changed,
    "contact.vehicle_parties_on_vehicle_merged": _vehicle_merged,
    "inventory.stock_items_on_vehicle_merged": _stock_items_on_vehicle_merged,
    "inventory.configuration_on_updated": _configuration_updated,
    "vehicle.configuration_taken_by_offer": _configuration_taken("sales.offer.configuration_attached", _offer_takes),
    "vehicle.configuration_taken_by_contract": _configuration_taken(
        "sales.contract.configuration_attached", _contract_takes
    ),
    "vehicle.configuration_taken_by_added_stock_item": _configuration_taken(
        "inventory.stock_item.added", _stock_item_added_takes
    ),
    "vehicle.configuration_taken_by_stock_item": _configuration_taken(
        "inventory.stock_item.configuration_attached", _stock_item_attach_takes
    ),
    "vehicle.configuration_taken_by_valuation": _configuration_taken("valuation.created", _valuation_takes),
    "vehicle.plate_on_order_answered": _order_plate_answered,
    "vehicle.odometer_on_vin_entered": _odometer_on_vin_entered,
    "planning.order_bookings_on_vehicle_identified": _order_bookings_on_vehicle_identified,
    "planning.bookings_on_vehicle_merged": _planner_bookings_on_vehicle_merged,
    "vehicle.configuration_taken_by_service_order": _configuration_taken(
        "aftersales.service_order.configuration_attached", _service_order_takes
    ),
    "vehicle.stock_holding_on_vin_assigned": _stock_holding_on_vin_assigned,
    "vehicle.stock_holding_on_sold": _stock_holding_on_sold,
    "vehicle.group_vehicle_on_vin_assigned": _group_vehicle("inventory.pipeline_vehicle.vin_assigned"),
    "vehicle.group_vehicle_on_service_order_created": _group_vehicle("aftersales.service_order.created"),
    "vehicle.group_vehicle_on_service_order_vehicle_identified": _group_vehicle(
        "aftersales.service_order.vehicle_identified"
    ),
    "vehicle.group_vehicle_on_valuation_created": _group_vehicle("valuation.created"),
    "vehicle.group_vehicle_on_offer_trade_in": _group_vehicle("sales.offer.trade_in_vehicle_linked"),
    "vehicle.group_vehicle_on_contract_trade_in": _group_vehicle("sales.contract.trade_in_vehicle_linked"),
    "vehicle.group_vehicle_on_vehicle_party_linked": _group_vehicle("contact.vehicle_party.linked"),
    "vehicle.record_on_stock_purchase": _record_on_stock_purchase,
    "vehicle.odometer_on_stock_purchase": _odometer_on_stock_purchase,
    "planning.starting_sets_on_module_granted": _starting_sets_on_module_granted,
    "parts.starting_units_on_module_granted": _starting_units_on_module_granted,
    "parts.unit_sample_names_on_dealership_updated": _unit_sample_names_on_dealership_updated,
    "planning.person_hours_on_pattern_changed": _person_hours_on_pattern_changed,
    "planning.breaks_on_break_changed": _breaks_on_break_changed,
    "planning.absences_on_absence_requested": _absence_copied("worktime.absence.requested"),
    "planning.absences_on_absence_approved": _absence_copied("worktime.absence.approved"),
    "planning.absences_on_absence_changed": _absence_copied("worktime.absence.changed"),
    "planning.absences_on_absence_cancelled": _absence_copied("worktime.absence.cancelled"),
    "planning.sample_names_on_dealership_updated": _sample_names_on_dealership_updated,
    "worktime.sample_names_on_dealership_updated": _absence_category_names_on_dealership_updated,
}


def _consumers_without_fixture(registered: dict[str, tuple[str, Handler]]) -> set[str]:
    return set(registered) - set(_FIXTURES)


def test_every_registered_consumer_has_a_redelivery_fixture():
    assert _consumers_without_fixture(_registered()) == set(), (
        "a consumer registered in app/worker.py has no redelivery fixture here (rule 6, KAN-124)"
    )
    assert set(_FIXTURES) <= set(_registered()), "a fixture names a consumer that is no longer registered"


def test_an_unfixtured_consumer_is_reported():
    transport = _RecordingTransport()
    register_handlers(transport)
    transport.register("probe.thing.happened", consumer_name="probe.unfixtured", handler=lambda db, message: None)

    assert _consumers_without_fixture(transport.registrations) == {"probe.unfixtured"}


@pytest.mark.parametrize("consumer_name", sorted(_registered()))
def test_a_redelivered_message_is_applied_once(consumer_name, db_session, engine, monkeypatch):
    if consumer_name not in _FIXTURES:
        pytest.fail(f"{consumer_name} has no redelivery fixture (rule 6, KAN-124)")
    event_type, handler = _registered()[consumer_name]

    message, measure = _FIXTURES[consumer_name](db_session, engine, monkeypatch)
    assert message.event_type == event_type
    db_session.commit()
    before = measure(db_session)

    calls: list[uuid.UUID] = []

    def counting(db: Session, msg: OutboxMessage) -> None:
        calls.append(msg.id)
        handler(db, msg)

    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    transport = InProcessTransport(factory)
    transport.register(event_type, consumer_name=consumer_name, handler=counting)

    transport.deliver(message)
    db_session.expire_all()
    assert measure(db_session) - before == 1, "the first delivery did not apply the consumer's effect"

    transport.deliver(message)
    db_session.expire_all()

    assert calls == [message.id], "the handler ran again on redelivery"
    assert measure(db_session) - before == 1, "the redelivery applied the effect a second time"
    rows = db_session.scalar(
        select(func.count())
        .select_from(ProcessedEvent)
        .where(ProcessedEvent.event_id == message.id, ProcessedEvent.consumer_name == consumer_name)
    )
    assert rows == 1
