"""KAN-926 (Anto, 11.12.2026, Q2 A; ADR-461): Stock deletes a pipeline car that deals name, and Sales
says «Fahrzeug nicht mehr im Lager» on them.

- `inventory.stock_item.deleted` marks every draft and open offer and every pending contract on the car,
  once, in Sales' own transaction, audited, no new version; the deal row follows. Nothing else is touched.
- Another car on the deal clears it, and an offer reopened after the deletion is marked then.
- A contract holds its car since KAN-1588, so the pending contracts here are from before that; none is
  made from a marked offer or reopened on a deleted car.
- There is nothing to refresh or to ignore (409), and such a contract is not confirmed (409) before the
  trade-in's valuation is used or anything is reserved.
- An offer copied from one whose car is gone starts without a car.
- The nightly check reports an open deal on a deleted car that carries no mark after an hour.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, create_access_token
from app.core.base import utcnow
from app.core.consumer import consume_once
from app.core.errors import ConflictError
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import find_rows_in_state
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.pricing import set_options
from app.inventory.services.stock_item import create_stock_item, get_stock_item_for_update_or_404
from app.inventory.services.stock_item_deletion import delete_stock_item
from app.sales import reconciliation
from app.sales.consumers import handle_stock_item_deleted_message
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.deal import SalesDeal
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.schemas.offer import OfferUpdate
from app.sales.services import contract as contract_module
from app.sales.services import contract_reservation
from app.sales.services.contract import cancel_contract, confirm_contract, create_contract
from app.sales.services.contract_reopen import reopen_contract
from app.sales.services.offer import cancel_offer, copy_offer, reopen_offer, update_offer
from app.sales.services.vehicle_change import dismiss_vehicle_change, refresh_vehicle
from tests.sales.contract_support import from_before_the_rule
from tests.sales.offer_support import as_sent
from tests.sales.test_sales_lifecycle_reservation import _dealership, _session_factory, _stock_contract
from tests.sales.test_sales_offer_refinements import _offer_with_vehicle
from tests.token_support import dealer_group_of

_CONSUMER = "sales.stock_item_deleted"
_REASON = "vehicle_removed_from_stock"


def _pipeline_car(db, tenant_id, label: str = "VW Golf GTI") -> StockItem:
    item = create_stock_item(
        db, tenant_id=tenant_id, data=StockItemCreate(vehicle_label=label, condition=StockItemCondition.NEW),
        actor_id=uuid.uuid4(),
    )
    return set_options(db, item=item, base_price=Decimal("38000.00"), options=[], actor_id=uuid.uuid4())


def _delete_in_stock(db, item: StockItem) -> OutboxMessage:
    delete_stock_item(db, item=get_stock_item_for_update_or_404(db, item.tenant_id, item.id), actor_id=uuid.uuid4())
    return db.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == "inventory.stock_item.deleted", OutboxMessage.aggregate_id == item.id
        )
    ).one()


def _deliver(db, message: OutboxMessage) -> None:
    consume_once(db, message=message, consumer_name=_CONSUMER, handler=handle_stock_item_deleted_message)
    db.expire_all()


def _pending_contract(db, tenant_id, item) -> SalesContract:
    """From before KAN-1588: since then Stock does not delete the car of a pending contract."""

    contract = create_contract(
        db, tenant_id=tenant_id, offer=None, actor_id=uuid.uuid4(), stock_item_id=item.id,
        vehicle_label=item.vehicle_label, group_id=uuid.uuid4(),
    )
    return from_before_the_rule(db, contract)


def _audits(db, deal_id) -> list[AuditEvent]:
    return list(db.scalars(select(AuditEvent).where(AuditEvent.entity_id == deal_id, AuditEvent.action == _REASON)))


def _marked(db, model, deal_id) -> bool:
    db.expire_all()
    return db.get(model, deal_id).vehicle_removed_from_stock_at is not None


def test_the_open_deals_on_the_car_are_marked_and_no_other(db_session):
    tenant_id = _dealership(db_session).id
    item, other_car = _pipeline_car(db_session, tenant_id), _pipeline_car(db_session, tenant_id, "Škoda Fabia")
    draft, sent, cancelled, deleted, on_other_car = (
        _offer_with_vehicle(db_session, tenant_id, car) for car in (item, item, item, item, other_car)
    )
    pending, invoiced, dropped = (_pending_contract(db_session, tenant_id, item) for _ in range(3))
    as_sent(db_session, sent.id)
    for offer, values in (
        (cancelled, {"status": OfferStatus.CANCELLED}),
        (deleted, {"deleted_at": utcnow()}),
    ):
        db_session.execute(update(SalesOffer).where(SalesOffer.id == offer.id).values(**values))
    for contract, status in ((invoiced, ContractStatus.INVOICED), (dropped, ContractStatus.CANCELLED)):
        db_session.execute(update(SalesContract).where(SalesContract.id == contract.id).values(status=status))
    db_session.commit()
    db_session.expire_all()
    versions = {deal.id: deal.version for deal in (draft, sent, pending)}

    message = _delete_in_stock(db_session, item)
    _deliver(db_session, message)

    deleted_at = db_session.get(StockItem, item.id).deleted_at
    for model, deal_id in ((SalesOffer, draft.id), (SalesOffer, sent.id), (SalesContract, pending.id)):
        deal = db_session.get(model, deal_id)
        assert deal.vehicle_removed_from_stock_at == deleted_at
        assert deal.version == versions[deal_id]  # a notice is not an edit
        assert deal.vehicle_label == "VW Golf GTI" and deal.stock_item_id == item.id  # the deal keeps what it said
        assert db_session.get(SalesDeal, deal_id).vehicle_removed_from_stock_at == deleted_at
        [audit] = _audits(db_session, deal_id)
        assert (audit.actor_id, audit.reason) == (None, "inventory.stock_item.deleted")
    for model, deal_id in (
        (SalesOffer, cancelled.id), (SalesOffer, deleted.id), (SalesOffer, on_other_car.id),
        (SalesContract, invoiced.id), (SalesContract, dropped.id),
    ):
        assert not _marked(db_session, model, deal_id)
        assert _audits(db_session, deal_id) == []

    # The same message again, and the fact under another message id: one notice, one audit row.
    _deliver(db_session, message)
    handle_stock_item_deleted_message(db_session, message)
    db_session.commit()
    assert len(_audits(db_session, draft.id)) == 1


def test_stock_keeps_the_car_of_a_pending_contract_until_the_contract_is_cancelled(db_session, engine):
    """KAN-1588: the car is reserved from the contract's creation on."""

    dealership = _dealership(db_session)
    item = _pipeline_car(db_session, dealership.id)
    contract = create_contract(
        db_session, tenant_id=dealership.id, offer=None, actor_id=uuid.uuid4(), stock_item_id=item.id,
        vehicle_label=item.vehicle_label, group_id=dealership.dealer_group_id,
    )
    db_session.expire_all()

    with pytest.raises(ConflictError) as refused:
        _delete_in_stock(db_session, item)
    db_session.rollback()
    assert refused.value.details["reason"] == "stock_item_delete_reserved"

    cancel_contract(
        db_session, contract=contract, reason="Kunde überlegt", actor_id=uuid.uuid4(),
        session_factory=_session_factory(engine),
    )
    db_session.expire_all()
    _delete_in_stock(db_session, item)
    assert item.deleted_at is not None


def test_another_betriebs_deal_is_never_marked(db_session):
    mine, theirs = _dealership(db_session).id, _dealership(db_session).id
    item = _pipeline_car(db_session, mine)
    offer = _offer_with_vehicle(db_session, theirs, _pipeline_car(db_session, theirs))
    db_session.execute(update(SalesOffer).where(SalesOffer.id == offer.id).values(stock_item_id=item.id))
    db_session.commit()

    _deliver(db_session, _delete_in_stock(db_session, item))

    assert not _marked(db_session, SalesOffer, offer.id)


def _marked_offer(db) -> tuple[uuid.UUID, StockItem, SalesOffer]:
    tenant_id = _dealership(db).id
    item = _pipeline_car(db, tenant_id)
    offer = _offer_with_vehicle(db, tenant_id, item)
    _deliver(db, _delete_in_stock(db, item))
    offer = db.get(SalesOffer, offer.id)
    assert offer.vehicle_removed_from_stock_at is not None
    return tenant_id, item, offer


def _edit(db, offer, **changes) -> SalesOffer:
    return update_offer(db, offer=offer, group_id=uuid.uuid4(), data=OfferUpdate(**changes), actor_id=uuid.uuid4())


def test_another_car_or_none_clears_the_notice_and_an_edit_of_anything_else_keeps_it(db_session):
    tenant_id, _, offer = _marked_offer(db_session)

    _edit(db_session, offer, discount_type="amount", discount_value="100.00")
    assert _marked(db_session, SalesOffer, offer.id)

    other = _pipeline_car(db_session, tenant_id, "Škoda Fabia")
    offer = _edit(db_session, offer, stock_item_id=other.id)
    assert not _marked(db_session, SalesOffer, offer.id)
    assert not _marked(db_session, SalesDeal, offer.id)

    _, _, emptied = _marked_offer(db_session)
    emptied = _edit(db_session, emptied, vehicle_source=None)
    assert not _marked(db_session, SalesOffer, emptied.id)


def test_there_is_nothing_to_refresh_or_to_ignore(db_session):
    _, _, offer = _marked_offer(db_session)
    # Even when the car had changed before it was deleted: gone is what counts.
    db_session.execute(
        update(SalesOffer)
        .where(SalesOffer.id == offer.id)
        .values(vehicle_changed_at=utcnow(), vehicle_changed_fields=["listPrice"])
    )
    db_session.commit()
    db_session.refresh(offer)
    for action in (refresh_vehicle, dismiss_vehicle_change):
        with pytest.raises(ConflictError) as refused:
            action(db_session, deal=offer, version_seen=offer.version, actor_id=uuid.uuid4())
        assert refused.value.details["reason"] == _REASON
        db_session.rollback()
    assert _marked(db_session, SalesOffer, offer.id)


def test_no_contract_is_made_from_an_offer_whose_car_is_gone(db_session):
    tenant_id, item, offer = _marked_offer(db_session)

    with pytest.raises(ConflictError) as refused:
        create_contract(db_session, tenant_id=tenant_id, offer=offer, actor_id=uuid.uuid4())
    db_session.rollback()

    assert refused.value.details == {"reason": _REASON, "stockItemId": str(item.id)}
    assert db_session.scalars(select(SalesContract).where(SalesContract.tenant_id == tenant_id)).all() == []
    assert _marked(db_session, SalesOffer, offer.id) and _marked(db_session, SalesDeal, offer.id)


def test_an_offer_reopened_after_the_deletion_is_marked_then_and_a_contract_is_not_reopened(db_session, engine):
    dealership = _dealership(db_session)
    item = _pipeline_car(db_session, dealership.id)
    offer = _offer_with_vehicle(db_session, dealership.id, item, group_id=dealership.dealer_group_id)
    contract = _pending_contract(db_session, dealership.id, item)
    cancel_offer(db_session, offer=offer, reason="Kunde überlegt", actor_id=uuid.uuid4())
    cancel_contract(
        db_session, contract=contract, reason="Kunde überlegt", actor_id=uuid.uuid4(),
        session_factory=_session_factory(engine),
    )
    _deliver(db_session, _delete_in_stock(db_session, item))
    assert not _marked(db_session, SalesOffer, offer.id)

    reopen_offer(db_session, offer=offer, group_id=dealership.dealer_group_id, actor_id=uuid.uuid4())
    with pytest.raises(ConflictError) as refused:
        reopen_contract(
            db_session, contract=contract, group_id=dealership.dealer_group_id, version_seen=contract.version,
            actor_id=uuid.uuid4(),
        )
    db_session.rollback()

    assert _marked(db_session, SalesOffer, offer.id) and _marked(db_session, SalesDeal, offer.id)
    assert [a.reason for a in _audits(db_session, offer.id)] == ["sales.offer.reopened"]
    assert refused.value.details == {"reason": _REASON, "stockItemId": str(item.id)}
    db_session.expire_all()
    assert db_session.get(SalesContract, contract.id).status == ContractStatus.CANCELLED
    assert _audits(db_session, contract.id) == []


@pytest.mark.parametrize("told", [True, False], ids=["Sales was told", "Sales was not told yet"])
def test_such_a_contract_is_not_confirmed(db_session, engine, monkeypatch, told):
    dealership = _dealership(db_session)
    group_id = dealership.dealer_group_id
    contract, item, _ = _stock_contract(db_session, dealership.id, group_id)
    from_before_the_rule(db_session, contract)
    message = _delete_in_stock(db_session, item)
    if told:
        _deliver(db_session, message)
        # Refused before anything is called: no valuation used, nothing asked of Stock.
        db_session.execute(
            update(SalesContract).where(SalesContract.id == contract.id).values(trade_in_valuation_id=uuid.uuid4())
        )
        db_session.commit()
        monkeypatch.setattr(contract_module, "consume_valuation_for_contract", lambda *a, **k: pytest.fail("used"))
        monkeypatch.setattr(contract_reservation, "reserve_for_contract", lambda *a, **k: pytest.fail("reserved"))
    db_session.refresh(contract)

    with pytest.raises(ConflictError) as refused:
        confirm_contract(
            db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(),
            session_factory=_session_factory(engine),
        )

    assert refused.value.details == {"reason": _REASON, "stockItemId": str(item.id)}
    db_session.rollback()
    db_session.expire_all()
    assert db_session.get(SalesContract, contract.id).status == ContractStatus.PENDING
    assert db_session.get(StockItem, item.id).reserved_by_contract_id is None


def test_a_copy_of_an_offer_whose_car_is_gone_starts_without_a_car(db_session):
    _, _, offer = _marked_offer(db_session)

    copy = copy_offer(db_session, source=offer, actor_id=uuid.uuid4())

    assert (copy.contact_id, copy.copied_from_offer_id) == (offer.contact_id, offer.id)
    assert (copy.vehicle_source, copy.stock_item_id, copy.stock_item_label, copy.vehicle_label) == (None,) * 4
    assert copy.vehicle_snapshot is None and copy.gross_price is None
    assert copy.vehicle_removed_from_stock_at is None


def test_the_reads_the_list_and_its_filter_say_it(client, db_session):
    tenant_id, _, offer = _marked_offer(db_session)
    other = _offer_with_vehicle(db_session, tenant_id, _pipeline_car(db_session, tenant_id))
    for deal in (offer, other):
        as_sent(db_session, deal.id)
    db_session.commit()
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.SALES}), entitlements=frozenset({"sales"}),
    )
    headers = {"Authorization": f"Bearer {token}"}

    read = client.get(f"/v1/sales/offers/{offer.id}", headers=headers)
    assert read.status_code == 200, read.text
    assert read.json()["vehicleRemovedFromStockAt"] is not None

    told = client.get("/v1/sales/deals?vehicleChanged=true", headers=headers).json()["items"]
    assert [row["id"] for row in told] == [str(offer.id)]
    assert told[0]["vehicleRemovedFromStockAt"] is not None and told[0]["vehicleChangedAt"] is None
    rest = client.get("/v1/sales/deals?vehicleChanged=false", headers=headers).json()["items"]
    assert [row["id"] for row in rest] == [str(other.id)]


def test_the_nightly_check_reports_an_open_deal_left_unmarked_after_an_hour(db_session):
    tenant_id = _dealership(db_session).id
    item = _pipeline_car(db_session, tenant_id)
    offer = _offer_with_vehicle(db_session, tenant_id, item)
    contract = _pending_contract(db_session, tenant_id, item)
    checks = {
        table: next(
            c for c in reconciliation.CHECKS
            if getattr(c, "label", "").startswith(f"{table} on a stock car deleted in Stock")
        )
        for table in ("sales_offer", "sales_contract")
    }

    def findings() -> dict[str, list[uuid.UUID]]:
        return {table: [row for row, _ in find_rows_in_state(db_session, check)] for table, check in checks.items()}

    message = _delete_in_stock(db_session, item)
    assert findings() == {"sales_offer": [], "sales_contract": []}  # in flight, not lost

    db_session.execute(
        update(StockItem).where(StockItem.id == item.id).values(deleted_at=utcnow() - dt.timedelta(hours=2))
    )
    db_session.commit()
    assert findings() == {"sales_offer": [offer.id], "sales_contract": [contract.id]}

    _deliver(db_session, message)
    assert findings() == {"sales_offer": [], "sales_contract": []}
