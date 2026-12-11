"""KAN-928 — Stock's records of Sales' contracts learn a reopen.

A contract cancelled before signing can be reopened (Anto, 2026-12-11,
option 1). Stock's projection (ADR-145) and its record of cancellations
(KAN-158) treated «cancelled» as final; every `sales.contract.*` fact now
carries `reopenCount`, and both compare (reopen count, status): a fact of the
contract's later life wins, one of an earlier life never closes it again —
whatever order the facts arrive in."""

import itertools
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.base import utcnow
from app.core.consumer import consume_once
from app.core.outbox import OutboxEvent, publish
from app.core.outbox_model import OutboxMessage
from app.inventory.consumers import handle_sales_contract_cancelled_message
from app.inventory.models.cancelled_contract import InventoryCancelledContract
from app.inventory.models.sales_contract import InventorySalesContract, ProjectedContractStatus
from app.inventory.models.stock_item import ReservationState
from app.inventory.services.reservation import contract_is_cancelled, record_contract_cancelled
from app.inventory.services.sales_contract import (
    CONSUMERS,
    ContractFact,
    apply_contract_fact,
    contract_with_invoice_requested,
)
from app.sales.schemas.offer import OfferUpdate
from app.sales.services.contract import cancel_contract, confirm_contract, create_contract, reopen_contract
from app.sales.services.offer import create_offer, update_offer
from tests.inventory.test_inventory_reservation_sweep import _session_factory
from tests.sales.test_sales_lifecycle_reservation import _contact
from tests.sales.test_sales_manual_configuration_link import _dealership, _stock_creates_the_pipeline_item
from tests.sales_contract_projection_support import deliver_contract_fact


def _row(db_session, contract_id) -> InventorySalesContract:
    db_session.expire_all()
    return db_session.scalars(
        select(InventorySalesContract).where(InventorySalesContract.contract_id == contract_id)
    ).one()


_PENDING, _CONFIRMED, _CANCELLED = (
    ProjectedContractStatus.PENDING,
    ProjectedContractStatus.CONFIRMED,
    ProjectedContractStatus.CANCELLED,
)

# created, cancelled before signing, reopened, signed: the facts of two lives.
_LIFE = [(_PENDING, 0), (_CANCELLED, 0), (_PENDING, 1), (_CONFIRMED, 1)]


@pytest.mark.parametrize("order", list(itertools.permutations(range(len(_LIFE)))))
def test_the_projection_ends_in_the_latest_life_whatever_order_the_facts_arrive_in(db_session, order):
    tenant_id, contract_id = uuid.uuid4(), uuid.uuid4()

    for index in order:
        status, reopen_count = _LIFE[index]
        apply_contract_fact(
            db_session,
            ContractFact(tenant_id=tenant_id, contract_id=contract_id, status=status, reopen_count=reopen_count),
            observed_at=utcnow(),
        )
        db_session.commit()

    row = _row(db_session, contract_id)
    assert (row.status, row.reopen_count) == (_CONFIRMED, 1)


def test_a_cancellation_of_the_later_life_closes_it_and_an_earlier_fact_changes_nothing(db_session):
    tenant_id, contract_id = uuid.uuid4(), uuid.uuid4()

    def apply(status, reopen_count) -> bool:
        changed = apply_contract_fact(
            db_session,
            ContractFact(tenant_id=tenant_id, contract_id=contract_id, status=status, reopen_count=reopen_count),
            observed_at=utcnow(),
        )
        db_session.commit()
        return changed

    apply(_CANCELLED, 1)
    assert apply(_CONFIRMED, 1) is False  # within one life, cancelled stays final
    assert apply(_PENDING, 0) is False  # a redelivered fact of the first life
    assert (_row(db_session, contract_id).status, _row(db_session, contract_id).reopen_count) == (_CANCELLED, 1)


def test_the_cancellation_record_is_of_the_life_it_cancelled(db_session):
    tenant_id, contract_id = uuid.uuid4(), uuid.uuid4()

    def cancelled_in(reopen_count) -> None:
        record_contract_cancelled(
            db_session, tenant_id=tenant_id, contract_id=contract_id, contract_label="C-000001",
            cancelled_at=utcnow(), reopen_count=reopen_count,
        )
        db_session.commit()

    cancelled_in(0)
    assert contract_is_cancelled(db_session, tenant_id=tenant_id, contract_id=contract_id)
    assert not contract_is_cancelled(db_session, tenant_id=tenant_id, contract_id=contract_id, reopen_count=1)

    cancelled_in(1)
    cancelled_in(0)  # redelivered: never lowers the record
    [record] = db_session.scalars(
        select(InventoryCancelledContract).where(InventoryCancelledContract.contract_id == contract_id)
    ).all()
    assert record.reopen_count == 1
    assert contract_is_cancelled(db_session, tenant_id=tenant_id, contract_id=contract_id, reopen_count=1)


def test_an_unapplied_invoice_request_of_the_later_life_still_refuses_the_storno(db_session):
    """«Einkauf stornieren» asks whether a contract on the car requested its
    invoice. The projection still says «cancelled» (life 0) while the
    reopened contract's request (life 1) waits in the outbox: it counts."""

    tenant_id, contract_id, stock_item_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    apply_contract_fact(
        db_session,
        ContractFact(tenant_id=tenant_id, contract_id=contract_id, status=_CANCELLED, contract_label="C-000007"),
        observed_at=utcnow(),
    )

    def requested_in(reopen_count) -> None:
        publish(
            db_session,
            OutboxEvent(
                event_type="sales.contract.invoice_requested", tenant_id=tenant_id, producer="sales",
                aggregate_type="sales_contract", aggregate_id=contract_id,
                payload={
                    "contractId": str(contract_id), "contractNumber": "C-000007", "reopenCount": reopen_count,
                    "stockItemId": str(stock_item_id),
                },
            ),
        )
        db_session.commit()

    requested_in(0)
    assert contract_with_invoice_requested(db_session, tenant_id=tenant_id, stock_item_id=stock_item_id) is None

    requested_in(1)
    assert contract_with_invoice_requested(db_session, tenant_id=tenant_id, stock_item_id=stock_item_id) == "C-000007"


def _pending_manual_contract(db_session, dealership):
    group_id = uuid.uuid4()
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = update_offer(
        db_session, offer=offer, group_id=group_id,
        data=OfferUpdate(
            contact_id=_contact(db_session, group_id).id,
            vehicle_source="manual", vehicle_label="Volkswagen ID.4 Pro", manual_vehicle_condition="new",
            manual_base_price=Decimal("52000.00"),
        ),
        actor_id=uuid.uuid4(),
    )
    return create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=uuid.uuid4()), group_id


def _facts(db_session, contract_id) -> list[OutboxMessage]:
    return list(
        db_session.scalars(
            select(OutboxMessage).where(OutboxMessage.aggregate_id == contract_id).order_by(OutboxMessage.id)
        ).all()
    )


def test_a_reopened_and_signed_manual_order_keeps_its_car_reserved_and_its_projection_signed(db_session, engine):
    """End to end through Sales' services and Stock's consumers: the first
    life's cancellation reaches Stock before the second life's signing. The
    ordered car is created reserved for the contract, and the projection —
    fed newest first — says signed."""

    dealership = _dealership(db_session)
    contract, group_id = _pending_manual_contract(db_session, dealership)
    cancelled = cancel_contract(
        db_session, contract=contract, reason="Später", actor_id=None, session_factory=_session_factory(engine)
    )
    [first_cancellation] = [m for m in _facts(db_session, contract.id) if m.event_type == "sales.contract.cancelled"]
    consume_once(
        db_session, message=first_cancellation, consumer_name="inventory.sales_contract_cancelled",
        handler=handle_sales_contract_cancelled_message,
    )
    db_session.commit()

    reopened = reopen_contract(
        db_session, contract=cancelled, version_seen=cancelled.version, group_id=group_id, actor_id=None,
        session_factory=_session_factory(engine),
    )
    signed = confirm_contract(
        db_session, contract=reopened, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine)
    )
    item = _stock_creates_the_pipeline_item(db_session, signed)

    assert (item.reservation_state, item.reserved_by_contract_id) == (ReservationState.RESERVED, contract.id)

    for message in reversed(_facts(db_session, contract.id)):
        if message.event_type in CONSUMERS:
            deliver_contract_fact(db_session, message)
    db_session.commit()
    row = _row(db_session, contract.id)
    assert (row.status, row.reopen_count) == (_CONFIRMED, 1)
