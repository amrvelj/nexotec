"""WP-7 PR-2: pipeline vehicles + promotion (ADR-045).

sales.contract.confirmed doesn't exist anywhere in app.sales yet (see
app/inventory/services/pipeline.py's own docstring) — every event here is
a directly-constructed synthetic OutboxMessage, proving the mechanism
exactly as tests/contact/test_contact_outbox_idempotency.py does for
contact.created.
"""

import threading
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.audit import list_audit_events
from app.core.base import utcnow
from app.core.consumer import consume_once
from app.core.errors import ConflictError
from app.core.outbox_model import OutboxMessage, OutboxStatus
from app.core.outbox_transport import InProcessTransport
from app.core.outbox_worker import poll_once
from app.core.processed_event_model import ProcessedEvent
from app.core.uuid7 import uuid7
from app.inventory.consumers import handle_sales_contract_cancelled_message, handle_sales_contract_confirmed_message
from app.inventory.models.cancelled_contract import InventoryCancelledContract
from app.inventory.models.stock_item import LifecycleStatus, ReservationState, StockItem, StockItemCondition
from app.inventory.models.stock_item_ledger import LedgerCategory
from app.inventory.models.stock_item_publishing import MarketplaceChannel, PublishingState, StockItemPublishing
from app.inventory.models.website_listing import StockItemWebsiteListing
from app.inventory.schemas.purchase import PurchaseDraftWrite
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.ledger import record_cost
from app.inventory.services.pipeline import handle_sales_contract_confirmed, promote_to_vehicle_mdm
from app.inventory.services.purchase_draft import save_draft
from app.inventory.services.reservation import reserve_and_flush
from app.inventory.services.reservation_backfill import backfill_manual_configuration_reservations
from app.inventory.services.stock_item import create_stock_item
from app.inventory.services.stock_item_deletion import check_deletion, delete_and_flush
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.race_support import LOCK_WAIT_SECONDS, wait_until_a_backend_waits_on_a_lock
from tests.stock_support import create_in_stock_item

_CONSUMER_NAME = "inventory.sales_contract_confirmed"


def _make_message(db_session, *, tenant_id: uuid.UUID, payload: dict) -> OutboxMessage:
    message = OutboxMessage(
        id=uuid7(),
        event_type="sales.contract.confirmed",
        event_version=1,
        occurred_at=utcnow(),
        tenant_id=tenant_id,
        producer="sales",
        aggregate_type="contract",
        aggregate_id=uuid7(),
        correlation_id=uuid7(),
        causation_id=None,
        payload=payload,
        status=OutboxStatus.PENDING,
        attempts=0,
        next_attempt_at=utcnow(),
    )
    db_session.add(message)
    db_session.flush()
    return message


def test_manual_configuration_creates_a_pipeline_item(db_session):
    tenant_id = uuid.uuid4()
    contract_id = uuid.uuid4()
    handle_sales_contract_confirmed(
        db_session,
        tenant_id=tenant_id,
        payload={
            "contractId": str(contract_id),
            "vehicleSource": "manual",
            "manualConfiguration": {"vehicleLabel": "Škoda Octavia Combi", "condition": "new"},
        },
    )
    db_session.commit()

    item = db_session.scalar(select(StockItem).where(StockItem.tenant_id == tenant_id))
    assert item is not None
    assert item.lifecycle_status == LifecycleStatus.PIPELINE
    assert item.vehicle_id is None
    assert item.pipeline_ref == f"contract:{contract_id}:manual"


def test_trade_in_creates_a_separate_pipeline_item_alongside_manual_configuration(db_session):
    tenant_id = uuid.uuid4()
    contract_id = uuid.uuid4()
    handle_sales_contract_confirmed(
        db_session,
        tenant_id=tenant_id,
        payload={
            "contractId": str(contract_id),
            "vehicleSource": "manual",
            "manualConfiguration": {"vehicleLabel": "Škoda Octavia Combi", "condition": "new"},
            "tradeIn": {"vehicleLabel": "Volkswagen Golf", "condition": "used"},
        },
    )
    db_session.commit()

    items = list(db_session.scalars(select(StockItem).where(StockItem.tenant_id == tenant_id)).all())
    assert len(items) == 2
    refs = {i.pipeline_ref for i in items}
    assert refs == {f"contract:{contract_id}:manual", f"contract:{contract_id}:trade_in"}


def test_a_different_message_id_with_the_same_contract_does_not_double_create(db_session, engine):
    """The real defense: not the SAME message redelivered (ProcessedEvent
    already covers that, proven below) but a genuinely duplicate emission
    under a different eventId — caught by the (tenant_id, pipeline_ref)
    unique index.
    """

    tenant_id = uuid.uuid4()
    contract_id = uuid.uuid4()
    payload = {
        "contractId": str(contract_id),
        "vehicleSource": "manual",
        "manualConfiguration": {"vehicleLabel": "Škoda Octavia Combi", "condition": "new"},
    }
    handle_sales_contract_confirmed(db_session, tenant_id=tenant_id, payload=payload)
    db_session.commit()
    handle_sales_contract_confirmed(db_session, tenant_id=tenant_id, payload=payload)
    db_session.commit()

    items = list(db_session.scalars(select(StockItem).where(StockItem.tenant_id == tenant_id)).all())
    assert len(items) == 1


def test_consumer_is_not_reprocessed_on_message_redelivery(db_session, engine):
    tenant_id = uuid.uuid4()
    contract_id = uuid.uuid4()
    message = _make_message(
        db_session,
        tenant_id=tenant_id,
        payload={
            "contractId": str(contract_id),
            "vehicleSource": "manual",
            "manualConfiguration": {"vehicleLabel": "Škoda Octavia Combi", "condition": "new"},
        },
    )
    db_session.commit()
    message_id = message.id

    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    transport = InProcessTransport(session_factory)
    calls: list[uuid.UUID] = []

    def counting_handler(db, msg):
        calls.append(msg.id)
        handle_sales_contract_confirmed_message(db, msg)

    transport.register("sales.contract.confirmed", consumer_name=_CONSUMER_NAME, handler=counting_handler)

    result = poll_once(db_session, transport)
    assert result.published == 1
    assert calls == [message_id]
    assert db_session.get(ProcessedEvent, (message_id, _CONSUMER_NAME)) is not None

    db_session.expire_all()
    redelivered = db_session.get(OutboxMessage, message_id)
    transport.deliver(redelivered)

    assert calls == [message_id], "handler ran a second time on redelivery — idempotency is broken"
    items = list(db_session.scalars(select(StockItem).where(StockItem.tenant_id == tenant_id)).all())
    assert len(items) == 1, "a second stock item was created on redelivery"


def test_promote_to_vehicle_mdm_sets_in_stock_and_denormalized_vin(db_session):
    tenant_id = uuid.uuid4()
    item = create_stock_item(
        db_session,
        tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="Škoda Octavia Combi", condition=StockItemCondition.NEW),
        actor_id=uuid.uuid4(),
    )
    assert item.lifecycle_status == LifecycleStatus.PIPELINE

    promoted = promote_to_vehicle_mdm(db_session, item=item, vin="1HGCM82633A004352")
    assert promoted.lifecycle_status == LifecycleStatus.IN_STOCK
    assert promoted.vin == "1HGCM82633A004352"
    assert promoted.vehicle_id is not None
    assert promoted.in_stock_at is not None

    message = db_session.scalar(
        select(OutboxMessage).where(
            OutboxMessage.event_type == "inventory.pipeline_vehicle.vin_assigned",
            OutboxMessage.aggregate_id == item.id,
        )
    )
    assert message is not None


def test_promote_to_vehicle_mdm_is_idempotent_and_does_not_emit_twice(db_session):
    tenant_id = uuid.uuid4()
    item = create_stock_item(
        db_session,
        tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="Škoda Octavia Combi", condition=StockItemCondition.NEW),
        actor_id=uuid.uuid4(),
    )
    promote_to_vehicle_mdm(db_session, item=item, vin="1HGCM82633A004352")
    promote_to_vehicle_mdm(db_session, item=item, vin="1HGCM82633A004352")  # e.g. a retried admin action

    messages = list(
        db_session.scalars(
            select(OutboxMessage).where(
                OutboxMessage.event_type == "inventory.pipeline_vehicle.vin_assigned",
                OutboxMessage.aggregate_id == item.id,
            )
        )
    )
    assert len(messages) == 1


def test_promote_requires_pipeline_lifecycle(db_session):
    tenant_id = uuid.uuid4()
    item = create_in_stock_item(
        db_session,
        tenant_id=tenant_id,
        data=StockItemCreate(
            vehicle_label="Škoda Octavia Combi",
            condition=StockItemCondition.USED,
            vin="1HGCM82633A004352",
        ),
        actor_id=uuid.uuid4(),
    )
    assert item.lifecycle_status == LifecycleStatus.IN_STOCK
    with pytest.raises(ConflictError):
        promote_to_vehicle_mdm(db_session, item=item, vin="WVWUWDJ62012T0KD3")


# --- KAN-144: the pipeline item names the contract that created it ---------


def _added_payload(db_session, item_id):
    return db_session.scalar(
        select(OutboxMessage.payload).where(
            OutboxMessage.event_type == "inventory.stock_item.added", OutboxMessage.aggregate_id == item_id
        )
    )


def test_a_contract_created_pipeline_item_names_its_origin_on_the_added_event(db_session):
    """Additive fields on inventory.stock_item.added (Anto, 2026-10-04): Sales
    is told which contract a pipeline item came from, so it can learn the
    item's purchase."""

    tenant_id = uuid.uuid4()
    contract_id = uuid.uuid4()
    handle_sales_contract_confirmed(
        db_session,
        tenant_id=tenant_id,
        payload={
            "contractId": str(contract_id),
            "vehicleSource": "manual",
            "manualConfiguration": {"vehicleLabel": "Škoda Octavia Combi", "condition": "new"},
            "tradeIn": {"vehicleLabel": "VW Golf", "condition": "used"},
        },
    )
    db_session.commit()

    items = {i.pipeline_ref: i for i in db_session.scalars(select(StockItem).where(StockItem.tenant_id == tenant_id))}
    manual = _added_payload(db_session, items[f"contract:{contract_id}:manual"].id)
    trade_in = _added_payload(db_session, items[f"contract:{contract_id}:trade_in"].id)
    assert manual["originContractId"] == str(contract_id)
    assert manual["originRole"] == "manual_configuration"
    assert manual["stockNumber"] and manual["vehicleLabel"] == "Škoda Octavia Combi"
    assert trade_in["originContractId"] == str(contract_id)
    assert trade_in["originRole"] == "trade_in"


def test_a_stock_item_added_directly_carries_no_origin(db_session):
    item = create_stock_item(
        db_session, tenant_id=uuid.uuid4(),
        data=StockItemCreate(vehicle_label="Seat Leon", condition=StockItemCondition.USED, vin="1HGCM82633A004352"),
        actor_id=uuid.uuid4(),
    )
    assert set(_added_payload(db_session, item.id)) == {"stockItemId", "stockNumber", "vehicleLabel"}  # ADR-253


# --- KAN-1694: a cancelled contract's trade-in car (FR-I-02b; Anto, 11.12.2026, KAN-929 question 4) ---

_CANCELLED_CONSUMER = "inventory.sales_contract_cancelled"
_DELETED = "inventory.stock_item.deleted"
_KEPT = "inventory.stock_item.origin_contract_cancelled"
_NUMBER = "V-001694"


class _Contract:
    """One contract with a trade-in, by the facts Sales publishes of it, each delivered as the worker does."""

    def __init__(self, db):
        self.db, self.tenant_id, self.id = db, uuid.uuid4(), uuid.uuid4()

    def states(self, fact: str, *, life: int = 0, manual: bool = False) -> OutboxMessage:
        """Sales commits the fact; Stock has not consumed it yet."""

        payload: dict = {"contractId": str(self.id), "contractNumber": _NUMBER, "reopenCount": life}
        if fact == "confirmed":
            payload["vehicleSource"] = "manual" if manual else "existing"
            if manual:
                payload["manualConfiguration"] = {"vehicleLabel": "Škoda Octavia Combi", "condition": "new"}
            payload["tradeIn"] = {"vehicleLabel": "VW Golf", "condition": "used", "vin": "WVWZZZ1KZAW001694"}
        message = OutboxMessage(
            id=uuid7(), event_type=f"sales.contract.{fact}", event_version=1, occurred_at=utcnow(),
            tenant_id=self.tenant_id, producer="sales", aggregate_type="sales_contract", aggregate_id=self.id,
            correlation_id=uuid7(), causation_id=None, payload=payload, status=OutboxStatus.PENDING, attempts=0,
            next_attempt_at=utcnow(),
        )
        self.db.add(message)
        self.db.commit()
        return message

    def deliver(self, message: OutboxMessage) -> bool:
        confirmed = message.event_type == "sales.contract.confirmed"
        return consume_once(
            self.db, message=message, consumer_name=_CONSUMER_NAME if confirmed else _CANCELLED_CONSUMER,
            handler=handle_sales_contract_confirmed_message if confirmed else handle_sales_contract_cancelled_message,
        )

    def car(self, role: str = "trade_in") -> StockItem | None:
        self.db.expire_all()
        return self.db.scalar(select(StockItem).where(StockItem.pipeline_ref == f"contract:{self.id}:{role}"))

    def facts(self, event_type: str) -> list[dict]:
        return list(
            self.db.scalars(
                select(OutboxMessage.payload).where(
                    OutboxMessage.event_type == event_type, OutboxMessage.tenant_id == self.tenant_id
                )
            )
        )

    def audited(self) -> list[tuple]:
        car = self.car()
        rows = list_audit_events(self.db, entity_type="stock_item", entity_id=car.id, tenant_id=self.tenant_id)
        return [(row.action, row.actor_id, row.reason, row.after) for row in rows]


@pytest.fixture()
def contract(db_session):
    return _Contract(db_session)


def _facts_of(contract: _Contract) -> dict[str, int]:
    return dict(
        contract.db.execute(
            select(OutboxMessage.event_type, func.count())
            .where(OutboxMessage.tenant_id == contract.tenant_id, OutboxMessage.event_type.like("inventory.%"))
            .group_by(OutboxMessage.event_type)
        ).all()
    )


def test_a_cancelled_contracts_trade_in_car_is_deleted_and_the_log_says_the_cancellation_did_it(contract):
    contract.deliver(contract.states("confirmed"))
    car = contract.car()
    assert (car.lifecycle_status, car.deleted_at) == (LifecycleStatus.PIPELINE, None)

    contract.deliver(contract.states("cancelled"))

    car = contract.car()
    assert car.deleted_at is not None
    assert (car.deleted_by, car.deleted_by_label) == (None, None)
    [(action, actor, reason, _)] = contract.audited()
    assert (action, actor, reason) == ("deleted", None, f"sales.contract.cancelled {_NUMBER}")
    [fact] = contract.facts(_DELETED)
    assert (fact["stockItemId"], fact["deletedBy"]) == (str(car.id), None)
    assert contract.facts(_KEPT) == []


def test_the_deletion_and_the_cancellation_record_are_one_transaction(contract):
    contract.deliver(contract.states("confirmed"))
    message = contract.states("cancelled")

    handle_sales_contract_cancelled_message(contract.db, message)
    contract.db.rollback()

    assert contract.car().deleted_at is None
    assert contract.db.scalar(select(func.count()).select_from(InventoryCancelledContract)) == 0
    assert contract.facts(_DELETED) == []


def test_the_car_the_contract_ordered_is_released_and_stays(contract):
    """Only the trade-in's car goes: the manual configuration's keeps K-12's rule."""

    contract.deliver(contract.states("confirmed", manual=True))
    contract.deliver(contract.states("cancelled"))

    ordered = contract.car("manual")
    assert (ordered.deleted_at, ordered.reservation_state) == (None, ReservationState.NONE)
    assert contract.car().deleted_at is not None


def _buy(db, car):
    promote_to_vehicle_mdm(db, item=car, vin="WVWZZZ1KZAW001694")
    car.purchase_price = Decimal("9000.00")


def _storno(db, car):
    """What «Einkauf stornieren» leaves: a pipeline car that keeps its vehicle record."""

    promote_to_vehicle_mdm(db, item=car, vin="WVWZZZ1KZAW001694")
    car.lifecycle_status, car.in_stock_at = LifecycleStatus.PIPELINE, None


def _reserve_for_another(db, car):
    reserve_and_flush(db, item=car, contract_id=uuid.uuid4())


def _on_the_website(db, car):
    db.add(StockItemWebsiteListing(tenant_id=car.tenant_id, stock_item_id=car.id, is_listed=True, revision=1))


def _on_autoscout24(db, car):
    db.add(
        StockItemPublishing(
            tenant_id=car.tenant_id, stock_item_id=car.id, channel=MarketplaceChannel.AUTOSCOUT24,
            state=PublishingState.PUBLISHED, at_marketplace=True,
        )
    )


def _with_a_cost(db, car):
    record_cost(
        db, item=car, category=LedgerCategory.LANDED_COST, amount=Decimal("120.00"), occurred_at=utcnow(),
        source_ref=str(uuid.uuid4()), actor_id=None,
    )


def _with_a_purchase_begun(db, car):
    save_draft(db, item=car, if_match=0, data=PurchaseDraftWrite(key_count=2), actor_id=None)


_KEPT_CARS = {
    "bought": (_buy, "stock_item_delete_bought"),
    "stornoed": (_storno, "stock_item_delete_bought"),
    "reserved": (_reserve_for_another, "stock_item_delete_reserved"),
    "on the website": (_on_the_website, "stock_item_delete_listed"),
    "on AutoScout24": (_on_autoscout24, "stock_item_delete_listed"),
    "with a cost": (_with_a_cost, "stock_item_delete_ledger"),
    "with a purchase begun": (_with_a_purchase_begun, "stock_item_delete_purchase_draft"),
}


@pytest.mark.parametrize("held", _KEPT_CARS)
def test_a_car_something_holds_stays_as_it_is_and_its_history_and_a_fact_say_so(contract, held):
    """Criteria 2 and 5: a bought, stornoed, reserved or listed car stays (as one with a cost or a purchase
    begun, which «Löschen» refuses too), and Stock says why: the data-quality fact FR-I-02b asks for."""

    arrange, blocker = _KEPT_CARS[held]
    contract.deliver(contract.states("confirmed"))
    car = contract.car()
    arrange(contract.db, car)
    contract.db.commit()
    before = {c.key: getattr(car, c.key) for c in StockItem.__table__.columns}
    audited = contract.audited()

    contract.deliver(contract.states("cancelled"))

    car = contract.car()
    assert {c.key: getattr(car, c.key) for c in StockItem.__table__.columns} == before
    assert contract.facts(_DELETED) == []
    assert contract.audited()[len(audited):] == [
        (
            "origin_contract_cancelled", None, f"sales.contract.cancelled {_NUMBER}",
            {"contractNumber": _NUMBER, "keptBecause": [blocker]},
        )
    ]
    assert contract.facts(_KEPT) == [
        {
            "stockItemId": str(car.id), "stockNumber": car.stock_number, "contractId": str(contract.id),
            "contractNumber": _NUMBER, "keptBecause": [blocker],
        }
    ]


def test_a_listed_car_is_deleted_by_hand_once_its_advert_is_withdrawn(contract):
    contract.deliver(contract.states("confirmed"))
    _on_the_website(contract.db, contract.car())
    contract.db.commit()
    contract.deliver(contract.states("cancelled"))
    car = contract.car()
    contract.db.scalar(select(StockItemWebsiteListing)).is_listed = False
    contract.db.commit()

    assert check_deletion(contract.db, [car])[car.id].blockers() == []
    # The cancellation delivered again now does not do it: it was settled with the first one.
    contract.deliver(contract.states("cancelled"))
    assert contract.car().deleted_at is None


def test_a_car_kept_for_its_booked_cost_is_deleted_by_hand_once_the_amount_is_named(contract):
    """KAN-1727 (Anto, 27.12.2026, option B): the cancellation leaves the car, a person who was told the amount does not."""

    contract.deliver(contract.states("confirmed"))
    _with_a_cost(contract.db, contract.car())
    contract.deliver(contract.states("cancelled"))
    car = contract.car()
    assert car.deleted_at is None

    delete_and_flush(contract.db, item=car, actor_id=None, entries_named=1)
    contract.db.commit()

    assert contract.car().deleted_at is not None


@pytest.mark.parametrize("listed", [False, True], ids=["the car deleted", "the car kept"])
def test_a_cancellation_delivered_twice_changes_nothing_more(contract, listed):
    """Under its own id (the processed-events table) and under a new one (Stock's own record)."""

    contract.deliver(contract.states("confirmed"))
    if listed:
        _on_the_website(contract.db, contract.car())
        contract.db.commit()
    first = contract.states("cancelled")
    contract.deliver(first)
    facts, audited, version = _facts_of(contract), contract.audited(), contract.car().version
    assert facts[_KEPT if listed else _DELETED] == 1

    assert contract.deliver(first) is False
    assert contract.deliver(contract.states("cancelled")) is True

    assert (_facts_of(contract), contract.audited(), contract.car().version) == (facts, audited, version)


def test_a_late_cancellation_of_an_earlier_life_deletes_nothing(contract):
    """KAN-928 (ADR-347): cancelled while pending, reopened, signed. The first life's cancellation arrives after
    the signed life's car; only the second life's takes the car out."""

    late = contract.states("cancelled", life=0)
    contract.states("reopened", life=1)
    contract.deliver(contract.states("confirmed", life=1))

    contract.deliver(late)

    assert contract.car().deleted_at is None
    assert contract.audited() == []
    assert contract.facts(_KEPT) == []

    contract.deliver(contract.states("cancelled", life=1))
    assert contract.car().deleted_at is not None


@pytest.mark.parametrize("manual", [False, True], ids=["the trade-in alone", "beside an ordered car"])
def test_a_confirmation_that_arrives_after_the_cancellation_creates_no_trade_in_car(contract, manual):
    confirmed = contract.states("confirmed", manual=manual)
    contract.deliver(contract.states("cancelled"))

    contract.deliver(confirmed)

    assert contract.car() is None
    # The ordered car is taken in free, as before (K-12).
    ordered = contract.car("manual")
    assert (ordered is not None) is manual
    assert len(contract.facts("inventory.stock_item.added")) == int(manual)


def test_the_confirmation_of_a_later_life_creates_the_trade_in_car(contract):
    contract.deliver(contract.states("cancelled", life=0))
    contract.states("reopened", life=1)

    contract.deliver(contract.states("confirmed", life=1))

    assert contract.car().deleted_at is None


def test_a_confirmation_delivered_again_after_the_cancellation_changes_nothing(contract):
    contract.deliver(contract.states("confirmed"))
    contract.deliver(contract.states("cancelled"))
    facts, audited, version = _facts_of(contract), contract.audited(), contract.car().version

    contract.deliver(contract.states("confirmed"))

    assert (_facts_of(contract), contract.audited(), contract.car().version) == (facts, audited, version)


def test_the_backfill_of_older_cancellations_deletes_no_car(contract):
    """KAN-166's script records what was cancelled before Stock consumed cancellations; the ticket leaves
    those contracts' cars alone, also when the event itself is delivered afterwards."""

    contract.deliver(contract.states("confirmed"))
    cancelled = contract.states("cancelled")

    backfill_manual_configuration_reservations(contract.db, commit=True)

    assert contract.db.scalar(select(InventoryCancelledContract.contract_id)) == contract.id
    contract.deliver(cancelled)
    assert contract.car().deleted_at is None
    assert contract.audited() == []


@NEEDS_ITS_OWN_CONNECTION
@pytest.mark.parametrize("first", ["confirmed", "cancelled"])
def test_the_two_consumers_of_a_contract_with_only_a_trade_in_run_one_after_the_other(contract, engine, first):
    """Two workers at once, the first one's work not yet committed: the second waits for the contract's lock.
    Without it the cancellation finds no car and the confirmation no cancellation, and the car stays."""

    handlers = {
        "confirmed": handle_sales_contract_confirmed_message, "cancelled": handle_sales_contract_cancelled_message
    }
    messages = {fact: contract.states(fact).id for fact in handlers}
    second = "cancelled" if first == "confirmed" else "confirmed"
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    errors: list[BaseException] = []

    def run_second():
        with factory() as session:
            try:
                handlers[second](session, session.get(OutboxMessage, messages[second]))
                session.commit()
            except Exception as exc:  # noqa: BLE001 — asserted empty below
                errors.append(exc)

    worker = threading.Thread(target=run_second)
    with factory() as session:
        handlers[first](session, session.get(OutboxMessage, messages[first]))
        worker.start()
        wait_until_a_backend_waits_on_a_lock(engine, f"{second} never waited for {first}")
        session.commit()
    worker.join(timeout=LOCK_WAIT_SECONDS)
    assert not worker.is_alive() and not errors, errors

    car = contract.car()
    if first == "confirmed":
        assert car.deleted_at is not None
    else:
        assert car is None
