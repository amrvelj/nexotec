"""KAN-1327 (Anto, 24.12.2026; ADR-291 (8), ADR-433): one car at one price has one margin — on
the stock read, the Stock list (its row, its SQL twin and its key figures), the price card's preview,
the offer, the contract and the Sales list. Stock works it out (`services/margin.py`); Sales reads
the cost through `inventory.public`. Over both contexts, on Postgres.

The margin is the sale price incl. MWST minus what was paid incl. VAT: a private seller's price as
paid (the fiktiver Vorsteuerabzug left out), a VAT-charging supplier's price with its VAT.
"""

from __future__ import annotations

import importlib.util
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.orm import sessionmaker

from app.core.audit import AuditEvent
from app.core.auth import AccessRole
from app.inventory.models.stock_item import StockItem
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.deal import SalesDeal
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.schemas.offer import OfferUpdate
from app.sales.services.contract import create_contract
from app.sales.services.offer import create_offer, update_offer
from tests.inventory.test_kan1265_cost_basis_margin import _book_landed_cost, _car, _set_vat_rate
from tests.platform.test_kan872_role_read_access import _betrieb, _headers
from tests.sales.offer_support import as_sent

I = AccessRole.INVENTORY
STOCK = "/v1/inventory/stock-items"


def _in_session(engine, work):
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        return work(session)
    finally:
        session.close()


def _offer(engine, dealership_id: str, item_id: str, **changes) -> uuid.UUID:
    def work(session):
        offer = create_offer(session, tenant_id=uuid.UUID(dealership_id), actor_id=uuid.uuid4())
        data = OfferUpdate(vehicle_source="stock", stock_item_id=uuid.UUID(item_id), **changes)
        return update_offer(session, offer=offer, group_id=uuid.uuid4(), data=data, actor_id=uuid.uuid4()).id

    return _in_session(engine, work)


def _contract(engine, dealership_id: str, offer_id: uuid.UUID) -> uuid.UUID:
    return _in_session(
        engine,
        lambda session: create_contract(
            session, tenant_id=uuid.UUID(dealership_id), offer=session.get(SalesOffer, offer_id), actor_id=uuid.uuid4()
        ).id,
    )


def _get(client, headers, path: str, **params) -> dict:
    response = client.get(path, headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    ("vat_supplier", "purchase_price", "nebenkosten", "cost", "margin", "percent"),
    [
        # Anto's example of 24.12.2026: bought from a private seller for 21'500, sold for 27'900.
        (False, "21500.00", None, "21500.00", "6400.00", "22.9"),
        # The ticket's Golf: 21'500 and 350 Nebenkosten.
        (False, "21500.00", "350.00", "21850.00", "6050.00", "21.7"),
        # A supplier who charges VAT: 20'000 without it are 21'620 paid.
        (True, "20000.00", None, "21620.00", "6280.00", "22.5"),
    ],
)
def test_one_car_at_one_price_has_one_margin_on_every_screen(
    client, engine, vat_supplier, purchase_price, nebenkosten, cost, margin, percent
):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    headers = _headers(engine, dealership_id, I)
    item_id = _car(
        engine, dealership_id, purchase_price=purchase_price, vat_registered_supplier=vat_supplier,
        additional_costs=nebenkosten, sale_price="27900.00",
    )

    car = _get(client, headers, f"{STOCK}/{item_id}")
    assert (car["costBasis"], car["margin"], car["marginPercent"]) == (cost, margin, percent)
    preview = _get(client, headers, f"{STOCK}/{item_id}/margin", price="27900.00")
    assert (preview["costBasis"], preview["margin"], preview["marginPercent"]) == (cost, margin, percent)
    listed = _get(client, headers, STOCK, filter=f"margin:equals:{margin}")["items"]  # the SQL twin
    assert [(row["id"], row["margin"]) for row in listed] == [(item_id, margin)]
    figures = _get(client, headers, f"{STOCK}/figures")
    assert (figures["margin"], figures["marginPercent"]) == (margin, percent)

    offer_id = _offer(engine, dealership_id, item_id)
    offer = _get(client, headers, f"/v1/sales/offers/{offer_id}")
    assert (offer["grossPrice"], offer["costBasis"], offer["margin"]) == ("27900.00", cost, margin)

    contract_id = _contract(engine, dealership_id, offer_id)
    contract = _get(client, headers, f"/v1/sales/contracts/{contract_id}")
    assert (contract["grossPrice"], contract["costBasis"], contract["margin"]) == ("27900.00", cost, margin)
    deals = _get(client, headers, "/v1/sales/deals")["items"]
    assert [deal["margin"] for deal in deals if deal["contractId"] == str(contract_id)] == [margin]


def test_a_discount_on_the_offer_gives_the_margin_the_car_page_previews_at_that_price(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    headers = _headers(engine, dealership_id, I)
    item_id = _car(engine, dealership_id, vat_registered_supplier=True, purchase_price="19999.99", sale_price="27900.00")
    offer_id = _offer(engine, dealership_id, item_id, discount_type="percent", discount_value=Decimal("3.33"))

    offer = _get(client, headers, f"/v1/sales/offers/{offer_id}")
    preview = _get(client, headers, f"{STOCK}/{item_id}/margin", price=offer["grossPrice"])
    assert (offer["costBasis"], offer["margin"]) == (preview["costBasis"], preview["margin"])


def test_a_cost_booked_later_counts_at_the_next_edit_and_when_the_contract_is_made(client, engine):
    """The price stays the frozen one (ADR-041, ADR-115); what the car cost is Stock's fact as it is now."""

    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    headers = _headers(engine, dealership_id, I)
    item_id = _car(engine, dealership_id, purchase_price="21500.00", sale_price="27900.00")
    offer_id = _offer(engine, dealership_id, item_id)
    _book_landed_cost(engine, item_id, "350.00")

    contract_id = _contract(engine, dealership_id, offer_id)
    contract = _get(client, headers, f"/v1/sales/contracts/{contract_id}")
    assert (contract["grossPrice"], contract["margin"]) == ("27900.00", "6050.00")

    other_offer = _offer(engine, dealership_id, item_id)
    _book_landed_cost(engine, item_id, "50.00")
    _in_session(
        engine,
        lambda session: update_offer(
            session, offer=session.get(SalesOffer, other_offer), group_id=uuid.uuid4(),
            data=OfferUpdate(leasing_term_months=36), actor_id=uuid.uuid4(),
        ),
    )
    offer = _get(client, headers, f"/v1/sales/offers/{other_offer}")
    assert (offer["grossPrice"], offer["margin"]) == ("27900.00", "6000.00")


def test_an_offer_whose_stock_item_no_longer_resolves_keeps_its_figure_and_can_be_edited(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    item_id = _car(engine, dealership_id, purchase_price="21500.00", sale_price="27900.00")
    offer_id = _offer(engine, dealership_id, item_id)

    def gone(session):
        offer = session.get(SalesOffer, offer_id)
        offer.stock_item_id = missing = uuid.uuid4()
        offer.vehicle_snapshot = {**offer.vehicle_snapshot, "_identity": f"stock:{missing}"}
        session.commit()
        return update_offer(
            session, offer=offer, group_id=uuid.uuid4(), data=OfferUpdate(discount_type="amount", discount_value=Decimal(400)),
            actor_id=uuid.uuid4(),
        )

    edited = _in_session(engine, gone)
    assert (edited.gross_price, edited.cost_basis, edited.margin) == (
        Decimal("27500.00"), Decimal("21500.00"), Decimal("6000.00"),
    )


def _script():
    spec = importlib.util.spec_from_file_location(
        "backfill_open_deal_margins", Path(__file__).resolve().parents[2] / "scripts" / "backfill_open_deal_margins.py"
    )
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script


def test_the_backfill_gives_open_deals_the_one_margin_and_leaves_a_confirmed_contract(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    headers = _headers(engine, dealership_id, I)
    old = {"cost_basis": Decimal("19889.00"), "margin": Decimal("8011.00")}  # the offer before KAN-1327

    def deal(*, contract: bool):
        item_id = _car(engine, dealership_id, purchase_price="21500.00", sale_price="27900.00")
        offer_id = _offer(engine, dealership_id, item_id)
        return offer_id, _contract(engine, dealership_id, offer_id) if contract else None

    draft, sent, closed = deal(contract=False)[0], deal(contract=False)[0], deal(contract=False)[0]
    pending_offer, pending = deal(contract=True)
    confirmed_offer, confirmed = deal(contract=True)

    def as_before(session):
        for offer_id in (draft, sent, closed, pending_offer, confirmed_offer):
            offer = session.get(SalesOffer, offer_id)
            offer.cost_basis, offer.margin = old["cost_basis"], old["margin"]
        as_sent(session, sent)
        session.get(SalesOffer, closed).status = OfferStatus.CANCELLED
        for contract_id in (pending, confirmed):
            contract = session.get(SalesContract, contract_id)
            contract.cost_basis, contract.margin = old["cost_basis"], old["margin"]
        session.get(SalesContract, confirmed).status = ContractStatus.CONFIRMED
        session.get(SalesDeal, pending_offer).margin = old["margin"]
        session.commit()
        return {o: session.get(SalesOffer, o).version for o in (draft, sent)}

    versions = _in_session(engine, as_before)
    script = _script()
    expected = {("offer", draft), ("offer", sent), ("offer", pending_offer), ("contract", pending)}

    dry = _in_session(engine, lambda session: script.backfill(session, commit=False))
    assert set(dry.refreshed) == expected
    assert _get(client, headers, f"/v1/sales/offers/{draft}")["margin"] == "8011.00"

    done = _in_session(engine, lambda session: script.backfill(session, commit=True))
    assert set(done.refreshed) == expected and not done.skipped
    # The report names deals, never a private figure.
    assert "6400" not in script.render(done, committed=True) and "8011" not in script.render(done, committed=True)
    for offer_id in (draft, sent, pending_offer):
        assert _get(client, headers, f"/v1/sales/offers/{offer_id}")["margin"] == "6400.00"
    assert _get(client, headers, f"/v1/sales/contracts/{pending}")["margin"] == "6400.00"
    for path in (f"offers/{closed}", f"offers/{confirmed_offer}", f"contracts/{confirmed}"):
        assert _get(client, headers, f"/v1/sales/{path}")["margin"] == "8011.00", path

    def check(session):
        assert {o: session.get(SalesOffer, o).version for o in (draft, sent)} == versions, "no edit, no new version"
        assert session.get(SalesDeal, pending_offer).margin == Decimal("6400.00"), "the Sales list's row follows"
        audit = session.query(AuditEvent).filter_by(entity_id=pending, action="margin_refreshed").one()
        assert (audit.before["margin"], audit.after["margin"], audit.reason) == ("8011.00", "6400.00", "backfill:KAN-1327")
        assert session.query(StockItem).count() == 5

    _in_session(engine, check)
    assert _in_session(engine, lambda session: script.backfill(session, commit=True)).refreshed == []


def test_the_backfills_dry_run_refuses_a_commit_and_writes_nothing(client, engine, monkeypatch):
    """KAN-1644 (`migrations-scripts.md`): a write that commits on its own during the dry run is
    refused, and what it flushed is rolled back."""

    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    item_id = _car(engine, dealership_id, purchase_price="21500.00", sale_price="27900.00")
    offer_id = _offer(engine, dealership_id, item_id)

    def as_before(session):
        offer = session.get(SalesOffer, offer_id)
        offer.cost_basis, offer.margin = Decimal("19889.00"), Decimal("8011.00")
        session.commit()

    _in_session(engine, as_before)
    script = _script()
    real_refresh = script.refresh_deal_margin

    def refresh_and_commit(db, **kwargs):
        changed = real_refresh(db, **kwargs)
        db.commit()
        return changed

    monkeypatch.setattr(script, "refresh_deal_margin", refresh_and_commit)
    with pytest.raises(RuntimeError, match="dry run: a commit was attempted"):
        _in_session(engine, lambda session: script.backfill(session, commit=False))
    assert _in_session(engine, lambda session: session.get(SalesOffer, offer_id).margin) == Decimal("8011.00")
