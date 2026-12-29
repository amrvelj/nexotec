"""KAN-1067 (Anto, 15.12.2026, option 1; ADR-434): the margin of a contract comes from the
car's purchase and is fixed at «Rechnung anfordern».

- A car bought after signing gives the confirmed contract its cost and margin; the price stays.
- Nebenkosten booked later count until the invoice is requested, and never after it.
- A contract signed with a figure before KAN-1327's formula keeps it (Anto, 24.12.2026; ADR-041).
- Stock states `inventory.stock_item.cost_changed` (no amount, ADR-029); Sales re-reads the cost
  through `inventory.public` on that fact, on a purchase and on a storno. An open offer and a
  pending contract follow the same way, without an edit.
- The figure is Stock's one formula (KAN-1327): the price incl. MWST minus what was paid incl. VAT.

Events reach Sales as the worker delivers them: `drain_pending_events` over the real outbox rows.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import threading
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

import app.sales.services.contract as contract_module
from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, create_access_token
from app.core.consumer import consume_once
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import ReconciliationAlarm
from app.core.reconciliation_model import ReconciliationOrphan, ReconciliationRun
from app.inventory.consumers import handle_sales_contract_confirmed_message
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.models.stock_item_ledger import LedgerCategory
from app.inventory.schemas.purchase import PurchaseStornoRequest, RecordPurchaseRequest
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.ledger import record_cost
from app.inventory.services.purchase import record_purchase, storno_purchase
from app.inventory.services.stock_item import create_stock_item
from app.outbox_drain import drain_pending_events
from app.sales import reconciliation as sales_reconciliation
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.deal import SalesDeal
from app.sales.models.offer import SalesOffer
from app.sales.schemas.offer import OfferUpdate
from app.sales.services.contract import cancel_contract, confirm_contract, create_contract, request_invoice
from app.sales.services.contract_reopen import reopen_contract
from app.sales.services.offer import cancel_offer, create_offer, reopen_offer, update_offer
from tests.cross_context.test_kan1327_one_margin import _script
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.race_support import hold_until_released, wait_until_a_backend_waits_on_a_lock, wait_until_paused
from tests.sales.test_sales_lifecycle_reservation import _contact, _dealership
from tests.stock_support import supplier_contact
from tests.vin_support import unique_vin

COST_CHANGED = "inventory.stock_item.cost_changed"
PRICE = Decimal("27900.00")


def _factory(engine):
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _deliver(db, engine) -> None:
    db.commit()
    drained = drain_pending_events(_factory(engine))
    assert (drained.retried, drained.dead) == (0, 0)
    db.expire_all()


def _car(db, dealership, *, price: Decimal = PRICE) -> StockItem:
    """A car on order: in pipeline, not bought, with its sale price."""

    item = create_stock_item(
        db, tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="VW Golf VIII", condition=StockItemCondition.USED, vin=unique_vin()),
        actor_id=uuid.uuid4(),
    )
    item.effective_price = price
    db.commit()
    return item


def _offer(db, dealership, item) -> SalesOffer:
    offer = create_offer(db, tenant_id=dealership.id, actor_id=uuid.uuid4())
    return update_offer(
        db, offer=offer, group_id=dealership.dealer_group_id,
        data=OfferUpdate(
            contact_id=_contact(db, dealership.dealer_group_id).id, vehicle_source="stock", stock_item_id=item.id
        ),
        actor_id=uuid.uuid4(),
    )


def _pending(db, dealership, item) -> SalesContract:
    return create_contract(
        db, tenant_id=dealership.id, offer=_offer(db, dealership, item), actor_id=uuid.uuid4()
    )


def _confirm(db, engine, dealership, contract) -> SalesContract:
    return confirm_contract(
        db, contract=contract, group_id=dealership.dealer_group_id, actor_id=uuid.uuid4(),
        session_factory=_factory(engine),
    )


def _signed(db, engine, dealership, item) -> SalesContract:
    return _confirm(db, engine, dealership, _pending(db, dealership, item))


def _buy(db, item, price: str = "21500.00", *, vat: bool = False, additional: str | None = None) -> None:
    record_purchase(
        db, item=db.get(StockItem, item.id),
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(
                db, tenant_id=item.tenant_id, name="Auto Grossist AG" if vat else "Hans Muster",
                business=vat, vat_registered=vat,
            ),
            odometer_km=42_000,
            key_count=2,
            supplier_is_vat_registered=vat, purchase_price=Decimal(price), purchase_date=dt.date(2026, 12, 7),
            additional_costs=Decimal(additional) if additional else None,
        ),
        actor_id=uuid.uuid4(),
    )


def _book(db, item, amount: str, *, category=LedgerCategory.LANDED_COST, source_ref: str | None = None) -> None:
    record_cost(
        db, item=db.get(StockItem, item.id), category=category, amount=Decimal(amount),
        occurred_at=dt.datetime.now(dt.UTC), source_ref=source_ref or f"test:{uuid.uuid4()}", actor_id=uuid.uuid4(),
    )


def _request_invoice(db, engine, dealership, contract) -> SalesContract:
    return request_invoice(
        db, contract=db.get(SalesContract, contract.id), actor_id=uuid.uuid4(),
        group_id=dealership.dealer_group_id, session_factory=_factory(engine),
    )


def _figures(db, deal) -> tuple[Decimal | None, Decimal | None]:
    db.refresh(deal)
    return deal.cost_basis, deal.margin


def _refreshes(db, deal) -> list[AuditEvent]:
    return list(
        db.scalars(
            select(AuditEvent)
            .where(AuditEvent.entity_id == deal.id, AuditEvent.action == "margin_refreshed")
            .order_by(AuditEvent.created_at)
        )
    )


def _facts(db) -> list[OutboxMessage]:
    return list(db.scalars(select(OutboxMessage).where(OutboxMessage.event_type == COST_CHANGED)))


@pytest.mark.parametrize(
    ("vat", "price", "additional", "cost", "margin"),
    [
        (False, "21500.00", "350.00", Decimal("21850.00"), Decimal("6050.00")),
        # A supplier who charges VAT: 20'000 without it are 21'620 paid.
        (True, "20000.00", None, Decimal("21620.00"), Decimal("6280.00")),
    ],
)
def test_a_contract_confirmed_before_the_purchase_shows_its_margin_once_the_car_is_bought(
    client, db_session, engine, vat, price, additional, cost, margin
):
    dealership = _dealership(db_session)
    item = _car(db_session, dealership)
    contract = _signed(db_session, engine, dealership, item)
    _deliver(db_session, engine)
    assert _figures(db_session, contract) == (None, None)
    version, gross = contract.version, contract.gross_price

    _buy(db_session, item, price, vat=vat, additional=additional)
    _deliver(db_session, engine)

    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=dealership.id, group_id=dealership.dealer_group_id,
        roles=frozenset({AccessRole.SALES}),
    )
    headers = {"Authorization": f"Bearer {token}"}
    read = client.get(f"/v1/sales/contracts/{contract.id}", headers=headers).json()
    assert (read["grossPrice"], read["margin"]) == ("27900.00", str(margin))
    [row] = client.get("/v1/sales/deals", headers=headers).json()["items"]
    assert row["margin"] == str(margin), "the Sales list's row follows"

    assert _figures(db_session, contract) == (cost, margin)
    assert (contract.version, contract.gross_price) == (version, gross), "no edit: no new version, the price stands"
    [audit] = _refreshes(db_session, contract)
    assert (audit.before["margin"], audit.after["margin"]) == (None, str(margin))
    assert (audit.reason, audit.actor_id) == ("inventory.stock_item.purchased", None)
    # The offer the contract was made from stands as signed (ADR-041).
    assert _figures(db_session, db_session.get(SalesOffer, contract.offer_id)) == (None, None)


def test_nebenkosten_count_until_the_invoice_is_requested_and_never_after(db_session, engine):
    dealership = _dealership(db_session)
    item = _car(db_session, dealership)
    contract = _signed(db_session, engine, dealership, item)
    _buy(db_session, item)
    _deliver(db_session, engine)
    assert _figures(db_session, contract)[1] == Decimal("6400.00")
    assert contract.margin_fixed_at is None

    _book(db_session, item, "350.00")
    _deliver(db_session, engine)
    assert _figures(db_session, contract) == (Decimal("21850.00"), Decimal("6050.00"))

    _request_invoice(db_session, engine, dealership, contract)
    db_session.refresh(contract)
    assert contract.margin_fixed_at is not None and contract.margin_fixed_at == contract.invoice_requested_at

    _book(db_session, item, "500.00")
    _deliver(db_session, engine)
    assert _figures(db_session, contract) == (Decimal("21850.00"), Decimal("6050.00")), "fixed: commission rests on it"
    assert db_session.get(SalesDeal, contract.offer_id).margin == Decimal("6050.00")
    assert len(_refreshes(db_session, contract)) == 2


def test_the_invoice_request_reads_a_cost_no_event_has_delivered_yet(db_session, engine):
    """Delivery is asynchronous (and staging runs no worker): what was booked before «Rechnung
    anfordern» counts, delivered or not, and its late event changes nothing."""

    dealership = _dealership(db_session)
    item = _car(db_session, dealership)
    contract = _signed(db_session, engine, dealership, item)
    _buy(db_session, item)
    _deliver(db_session, engine)
    _book(db_session, item, "350.00")  # not delivered

    _request_invoice(db_session, engine, dealership, contract)
    assert _figures(db_session, contract) == (Decimal("21850.00"), Decimal("6050.00"))
    assert db_session.get(SalesDeal, contract.offer_id).margin == Decimal("6050.00")
    assert [audit.reason for audit in _refreshes(db_session, contract)] == [
        "inventory.stock_item.purchased", "sales.contract.invoice_requested",
    ]
    _deliver(db_session, engine)
    assert _figures(db_session, contract)[1] == Decimal("6050.00")


@NEEDS_ITS_OWN_CONNECTION
def test_a_cost_delivered_while_the_invoice_is_requested_waits_and_leaves_the_fixed_margin(
    db_session, engine, monkeypatch
):
    """The race: the request holds the contract's row; the consumer waits for it and then reads the
    margin as fixed."""

    dealership = _dealership(db_session)
    item = _car(db_session, dealership)
    contract = _signed(db_session, engine, dealership, item)
    _buy(db_session, item)
    _deliver(db_session, engine)
    reached, release, errors = threading.Event(), threading.Event(), []
    real_publish = contract_module.publish

    def pausing_publish(*args, **kwargs):  # after the last re-read, before the commit
        reached.set()
        hold_until_released(release)
        return real_publish(*args, **kwargs)

    monkeypatch.setattr(contract_module, "publish", pausing_publish)

    def requesting():
        session = _factory(engine)()
        try:
            locked = contract_module.get_contract_or_404(session, dealership.id, contract.id, for_update=True)
            request_invoice(
                session, contract=locked, actor_id=uuid.uuid4(), group_id=dealership.dealer_group_id,
                session_factory=_factory(engine),
            )
        except Exception as exc:  # noqa: BLE001 — collected and asserted empty, never swallowed
            errors.append(exc)
        finally:
            session.close()

    def delivering():
        try:
            drain_pending_events(_factory(engine))
        except Exception as exc:  # noqa: BLE001 — collected and asserted empty, never swallowed
            errors.append(exc)

    first, second = threading.Thread(target=requesting), threading.Thread(target=delivering)
    first.start()
    try:
        wait_until_paused(reached, first, errors, "the invoice request never got to its event")
        _book(db_session, item, "500.00")
        db_session.commit()
        second.start()
        wait_until_a_backend_waits_on_a_lock(engine)
    finally:
        release.set()
        first.join(timeout=60)
        if second.ident is not None:
            second.join(timeout=60)

    assert errors == []
    db_session.expire_all()
    assert db_session.scalar(
        select(OutboxMessage.published_at).where(OutboxMessage.event_type == COST_CHANGED)
    ), "the consumer ran"
    assert _figures(db_session, contract)[1] == Decimal("6400.00")


def test_a_storno_takes_the_margin_away_and_the_next_purchase_gives_a_new_one(db_session, engine):
    dealership = _dealership(db_session)
    item = _car(db_session, dealership)
    contract = _signed(db_session, engine, dealership, item)
    _buy(db_session, item)
    _deliver(db_session, engine)

    storno_purchase(
        db_session, item=db_session.get(StockItem, item.id), data=PurchaseStornoRequest(reason="Doppelt gebucht"),
        actor_id=None,
    )
    _deliver(db_session, engine)
    assert _figures(db_session, contract) == (None, None)

    _buy(db_session, item, "22000.00")
    _deliver(db_session, engine)
    assert _figures(db_session, contract)[1] == Decimal("5900.00")


def test_a_manual_configurations_contract_takes_the_cost_of_its_pipeline_car(db_session, engine):
    dealership = _dealership(db_session)
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = update_offer(
        db_session, offer=offer, group_id=dealership.dealer_group_id,
        data=OfferUpdate(
            contact_id=_contact(db_session, dealership.dealer_group_id).id, vehicle_source="manual",
            vehicle_label="Volkswagen ID.4 Pro", manual_vehicle_condition="new", manual_base_price=Decimal("52000.00"),
        ),
        actor_id=uuid.uuid4(),
    )
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=uuid.uuid4())
    _confirm(db_session, engine, dealership, contract)
    db_session.commit()
    # Stock creates the car and it is bought before Sales has heard of it: the link reads the cost.
    confirmed = db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == "sales.contract.confirmed")
    ).one()
    consume_once(
        db_session, message=confirmed, consumer_name="inventory.sales_contract_confirmed",
        handler=handle_sales_contract_confirmed_message,
    )
    item = db_session.scalars(select(StockItem).where(StockItem.pipeline_ref == f"contract:{contract.id}:manual")).one()
    item.vin = unique_vin()
    db_session.commit()
    _buy(db_session, item, "40000.00", vat=True)
    _deliver(db_session, engine)

    assert contract.vehicle_source == "manual"
    assert _figures(db_session, contract) == (Decimal("43240.00"), Decimal("8760.00"))
    _book(db_session, item, "60.00")
    _deliver(db_session, engine)
    assert _figures(db_session, contract)[1] == Decimal("8700.00")


def test_open_deals_follow_too_and_nothing_else_does(db_session, engine):
    dealership, other_betrieb = _dealership(db_session), _dealership(db_session)
    item, other_car = _car(db_session, dealership), _car(db_session, dealership)
    cancelled = cancel_contract(
        db_session, contract=_pending(db_session, dealership, item), reason="Kunde verzichtet", actor_id=None,
        session_factory=_factory(engine),
    )
    draft, pending = _offer(db_session, dealership, item), _pending(db_session, dealership, item)
    neighbour = _signed(db_session, engine, dealership, other_car)
    foreign = _signed(db_session, engine, other_betrieb, _car(db_session, other_betrieb))
    foreign_row = db_session.get(SalesContract, foreign.id)
    foreign_row.stock_item_id = item.id  # another Betrieb naming this car's id (rule 7)
    _buy(db_session, item)
    _deliver(db_session, engine)

    for deal in (draft, pending):
        assert _figures(db_session, deal)[1] == Decimal("6400.00"), type(deal).__name__
    for deal in (cancelled, neighbour, foreign):
        assert _figures(db_session, deal) == (None, None)


def test_a_deal_that_opens_again_reads_the_cost_it_missed(db_session, engine):
    dealership = _dealership(db_session)
    item = _car(db_session, dealership)
    offer = cancel_offer(
        db_session, offer=_offer(db_session, dealership, item), reason="Kunde überlegt", actor_id=uuid.uuid4()
    )
    contract = cancel_contract(
        db_session, contract=_pending(db_session, dealership, item), reason="Kunde verzichtet", actor_id=None,
        session_factory=_factory(engine),
    )
    signed = _signed(db_session, engine, dealership, item)
    _buy(db_session, item)
    _deliver(db_session, engine)
    freed = db_session.get(SalesOffer, signed.offer_id)
    assert [_figures(db_session, deal)[1] for deal in (offer, contract, freed)] == [None, None, None]

    reopen_offer(db_session, offer=offer, group_id=dealership.dealer_group_id, actor_id=None)
    # A signed contract cancelled afterwards hands its offer back to work, and its car to the other one.
    cancel_contract(
        db_session, contract=signed, reason="Kunde tritt zurück", actor_id=None, session_factory=_factory(engine)
    )
    reopen_contract(
        db_session, contract=contract, version_seen=contract.version, group_id=dealership.dealer_group_id,
        actor_id=None, session_factory=_factory(engine),
    )
    assert [_figures(db_session, deal)[1] for deal in (offer, contract, freed)] == [Decimal("6400.00")] * 3


def test_stock_states_a_booked_landed_cost_once_and_without_an_amount(db_session, engine):
    dealership = _dealership(db_session)
    item = _car(db_session, dealership)
    _buy(db_session, item)
    _book(db_session, item, "80.00", category=LedgerCategory.AUFBEREITUNG)
    assert _facts(db_session) == [], "only what the cost basis counts"

    _book(db_session, item, "350.00", source_ref="client-key-1")
    _book(db_session, item, "350.00", source_ref="client-key-1")  # the same submit again
    [fact] = _facts(db_session)
    assert (fact.aggregate_id, fact.tenant_id) == (item.id, dealership.id)
    assert fact.payload == {"stockItemId": str(item.id), "stockNumber": item.stock_number}  # ADR-029: no figure


def test_the_nightly_check_names_a_contract_that_missed_its_purchase(db_session, engine):
    label = "contract without a margin although Stock knows what its car cost"
    dealership = _dealership(db_session)
    item = _car(db_session, dealership)
    contract = _signed(db_session, engine, dealership, item)
    _buy(db_session, item)
    item = db_session.get(StockItem, item.id)

    def found() -> list[uuid.UUID]:
        # The other checks have findings of their own here (contacts without a real dealership).
        with contextlib.suppress(ReconciliationAlarm):
            sales_reconciliation.run(db_session)
        last = select(ReconciliationRun.id).order_by(ReconciliationRun.started_at.desc()).limit(1).scalar_subquery()
        return list(
            db_session.scalars(
                select(ReconciliationOrphan.source_row_id).where(
                    ReconciliationOrphan.run_id == last, ReconciliationOrphan.check_label == label
                )
            )
        )

    db_session.commit()
    assert found() == [], "within the outbox lag"
    db_session.execute(
        StockItem.__table__.update().where(StockItem.id == item.id).values(
            updated_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)
        )
    )
    db_session.commit()
    assert found() == [contract.id]
    _deliver(db_session, engine)
    assert found() == []


def test_the_backfill_fills_a_signed_contracts_missing_margin_once(db_session, engine):
    """Purchases Sales consumed before KAN-1067. An invoiced contract takes the cost as it stood at
    its request (staging's C-000002); a stored figure is never replaced."""

    dealership = _dealership(db_session)

    def signed_and_bought():
        item = _car(db_session, dealership)
        contract = _signed(db_session, engine, dealership, item)
        _buy(db_session, item)
        return item, contract

    waiting_car, waiting = signed_and_bought()
    invoiced_car, invoiced = signed_and_bought()
    _, stored = signed_and_bought()
    _book(db_session, waiting_car, "100.00")
    _book(db_session, invoiced_car, "100.00")
    _deliver(db_session, engine)
    _request_invoice(db_session, engine, dealership, invoiced)
    _book(db_session, invoiced_car, "500.00")  # after the request: never counts
    for contract in (waiting, invoiced):
        contract = db_session.get(SalesContract, contract.id)
        contract.cost_basis = contract.margin = None
    row = db_session.get(SalesContract, stored.id)
    row.cost_basis, row.margin = Decimal("19889.00"), Decimal("8011.00")
    db_session.commit()

    script = _script()
    dry = script.backfill(db_session, commit=False)
    assert set(dry.refreshed) == {("contract", waiting.id), ("contract", invoiced.id)}
    assert _figures(db_session, waiting) == (None, None)

    done = script.backfill(db_session, commit=True)
    assert set(done.refreshed) == set(dry.refreshed)
    assert _figures(db_session, waiting)[1] == Decimal("6300.00")
    assert _figures(db_session, invoiced)[1] == Decimal("6300.00")
    assert _figures(db_session, stored)[1] == Decimal("8011.00")
    assert _refreshes(db_session, waiting)[-1].reason == "backfill:KAN-1067"
    assert db_session.get(SalesContract, waiting.id).status == ContractStatus.CONFIRMED
    assert script.backfill(db_session, commit=True).refreshed == []


def _run_migration(engine) -> int:
    (path,) = (Path(__file__).resolve().parents[2] / "alembic" / "versions" / "sales").glob("7d3b9e1f4a60_*.py")
    spec = importlib.util.spec_from_file_location("kan1067_margin_fixed_at", path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with engine.begin() as conn:
        return conn.execute(migration._BACKFILL).rowcount


@NEEDS_ITS_OWN_CONNECTION
def test_the_migration_fixes_what_was_requested_or_signed_with_a_figure_and_no_other(db_session, engine):
    dealership = _dealership(db_session)

    def bought_car() -> StockItem:
        item = _car(db_session, dealership)
        _buy(db_session, item)
        return item

    requested, with_figure = (_signed(db_session, engine, dealership, bought_car()) for _ in range(2))
    pending = _pending(db_session, dealership, bought_car())
    without_figure = _signed(db_session, engine, dealership, _car(db_session, dealership))
    _deliver(db_session, engine)
    _request_invoice(db_session, engine, dealership, requested)
    db_session.get(SalesContract, requested.id).margin_fixed_at = None  # as before the migration
    db_session.commit()
    assert pending.cost_basis is not None and without_figure.cost_basis is None

    assert [_run_migration(engine), _run_migration(engine)] == [2, 0]
    db_session.expire_all()
    assert requested.margin_fixed_at == requested.invoice_requested_at is not None
    assert with_figure.margin_fixed_at == with_figure.signed_at is not None
    assert (pending.margin_fixed_at, without_figure.margin_fixed_at) == (None, None), "they follow the cost"


@NEEDS_ITS_OWN_CONNECTION
def test_a_contract_signed_with_a_figure_before_the_new_formula_keeps_it(db_session, engine):
    """Anto, 24.12.2026 (KAN-1327): confirmed contracts keep their stored figure (ADR-041). No
    Nebenkosten, storno, new purchase or invoice request rewrites it by the new formula."""

    dealership = _dealership(db_session)
    item = _car(db_session, dealership)
    _buy(db_session, item)
    contract = _signed(db_session, engine, dealership, item)
    _deliver(db_session, engine)
    old = (Decimal("19889.00"), Decimal("8011.00"))  # less the fiktiver Vorsteuerabzug, before KAN-1327
    contract.cost_basis, contract.margin = old
    db_session.get(SalesDeal, contract.offer_id).margin = old[1]
    db_session.commit()
    _run_migration(engine)
    db_session.expire_all()
    audited = len(_refreshes(db_session, contract))

    _book(db_session, item, "350.00")
    _deliver(db_session, engine)
    assert _figures(db_session, contract) == old
    storno_purchase(
        db_session, item=db_session.get(StockItem, item.id), data=PurchaseStornoRequest(reason="Doppelt gebucht"),
        actor_id=None,
    )
    _deliver(db_session, engine)
    _buy(db_session, item, "22000.00")
    _deliver(db_session, engine)
    assert _figures(db_session, contract) == old

    _request_invoice(db_session, engine, dealership, contract)
    assert _figures(db_session, contract) == old
    assert contract.margin_fixed_at == contract.signed_at != contract.invoice_requested_at
    assert db_session.get(SalesDeal, contract.offer_id).margin == old[1]
    assert len(_refreshes(db_session, contract)) == audited


def test_the_backfill_keeps_the_figure_of_a_contract_the_old_instance_confirmed_during_the_deploy(db_session, engine):
    """The migration runs while the old instance serves: what that one confirms has the old formula's
    figure and no `margin_fixed_at`. `--signed-before` fixes it, and nothing the new code handled."""

    dealership = _dealership(db_session)
    old = (Decimal("19889.00"), Decimal("8011.00"))

    def signed_by_the_old_instance() -> tuple[StockItem, SalesContract]:
        item = _car(db_session, dealership)
        _buy(db_session, item)
        contract = _signed(db_session, engine, dealership, item)
        _deliver(db_session, engine)
        contract.cost_basis, contract.margin = old
        db_session.commit()
        return item, contract

    kept_car, kept = signed_by_the_old_instance()
    # Signed without a figure and bought since: its figure is by the new formula and follows the cost.
    bought_later_car = _car(db_session, dealership)
    bought_later = _signed(db_session, engine, dealership, bought_later_car)
    _buy(db_session, bought_later_car)
    _deliver(db_session, engine)
    switched_over = dt.datetime.now(dt.UTC)
    new_car, new = signed_by_the_old_instance()  # signed after it, so by the new code

    script = _script()
    assert script.backfill(db_session, commit=True).fixed == [], "only when asked for"
    assert script.backfill(db_session, commit=False, signed_before=switched_over).fixed == [kept.id]
    db_session.expire_all()
    assert kept.margin_fixed_at is None, "a dry run writes nothing"
    done = script.backfill(db_session, commit=True, signed_before=switched_over)
    assert (done.fixed, done.refreshed, done.skipped) == ([kept.id], [], {})
    assert "8011" not in script.render(done, committed=True)
    db_session.expire_all()
    assert kept.margin_fixed_at == kept.signed_at is not None
    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == kept.id, AuditEvent.action == "margin_fixed")
    ).one()
    assert audit.reason == "backfill:KAN-1067"
    assert script.backfill(db_session, commit=True, signed_before=switched_over).fixed == []

    for item in (kept_car, bought_later_car, new_car):
        _book(db_session, item, "350.00")
    _deliver(db_session, engine)
    assert _figures(db_session, kept) == old
    for contract in (bought_later, new):
        assert _figures(db_session, contract) == (Decimal("21850.00"), Decimal("6050.00"))


@pytest.mark.parametrize("moment", ["2026-12-28T21:14:00", "2999-01-01T00:00:00+00:00", "gestern"])
def test_the_backfill_takes_only_a_past_moment_with_its_offset(moment):
    with pytest.raises(SystemExit):
        _script().main(["--signed-before", moment])


def test_a_deal_moved_from_a_stock_car_to_a_manual_one_lets_the_stock_car_go(db_session, engine):
    """The id left behind would give the signed contract another car's cost, and keep its own
    pipeline car from linking."""

    dealership = _dealership(db_session)
    item = _car(db_session, dealership)
    _buy(db_session, item)
    offer = _offer(db_session, dealership, item)
    assert offer.margin == Decimal("6400.00")

    offer = update_offer(
        db_session, offer=offer, group_id=dealership.dealer_group_id,
        data=OfferUpdate(
            vehicle_source="manual", vehicle_label="Volkswagen ID.4 Pro", manual_vehicle_condition="new",
            manual_base_price=Decimal("52000.00"),
        ),
        actor_id=uuid.uuid4(),
    )
    assert (offer.stock_item_id, offer.stock_item_label) == (None, None)
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=uuid.uuid4())
    _confirm(db_session, engine, dealership, contract)
    _deliver(db_session, engine)
    assert contract.stock_item_id not in (None, item.id), "its own pipeline car"
    assert _figures(db_session, contract) == (None, None)
