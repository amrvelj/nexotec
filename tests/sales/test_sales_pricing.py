"""WP-8 PR-3: vehicle snapshot (ADR-041) + pricing.build_up()."""

import uuid
from decimal import Decimal

from app.inventory.models.stock_item import StockItemCondition
from app.inventory.schemas.pricing import OptionInput
from app.inventory.schemas.purchase import RecordPurchaseRequest
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.pricing import get_stock_item_pricing, set_options
from app.inventory.services.purchase import record_purchase
from app.inventory.services.stock_item import create_stock_item
from app.platform.organisation.models.dealership import DealerGroup, Dealership, FranchiseType
from app.sales.models.line_item import LineItemKind, SalesLineItem
from app.sales.schemas.offer import OfferUpdate
from app.sales.services.offer import create_offer, update_offer
from tests.dealership_support import valid_uid
from tests.stock_support import supplier_contact
from tests.vin_support import unique_vin


def _make_dealership(db_session) -> Dealership:
    group = DealerGroup(name="Garage AG group")
    db_session.add(group)
    db_session.flush()
    dealership = Dealership(
        id=uuid.uuid4(),
        dealer_group_id=group.id,
        legal_name="Garage AG",
        franchise_type=FranchiseType.INDEPENDENT,
        address_street="Bahnhofstrasse",
        address_house_number="1",
        address_postal_code="8001",
        address_locality="Zürich",
        address_canton="ZH",
        phone="+41441234567",
        uid=valid_uid(),
        vat_rate=Decimal("8.10"),
    )
    db_session.add(dealership)
    db_session.commit()
    return dealership


def _priced_stock_item(db_session, tenant_id):
    item = create_stock_item(
        db_session,
        tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="BMW 3er 320d xDrive Touring M Sport", condition=StockItemCondition.NEW),
        actor_id=uuid.uuid4(),
    )
    item = set_options(
        db_session,
        item=item,
        base_price=Decimal("50000.00"),
        options=[OptionInput(code="LED", label="LED-Scheinwerfer", price=Decimal("800.00"))],
        actor_id=uuid.uuid4(),
    )
    item = record_purchase(
        db_session,
        item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(db_session, tenant_id=item.tenant_id, name="Auto AG", business=True),
            odometer_km=42_000,
            key_count=2,
            supplier_is_vat_registered=True,
            purchase_price=Decimal("42000.00"),
            purchase_date="2026-01-01", vin=unique_vin(),
        ),
        actor_id=uuid.uuid4(),
    )
    return item


def test_selecting_a_stock_vehicle_freezes_snapshot_and_builds_pricing(db_session):
    dealership = _make_dealership(db_session)
    tenant_id = dealership.id
    item = _priced_stock_item(db_session, tenant_id)
    offer = create_offer(db_session, tenant_id=tenant_id, actor_id=uuid.uuid4())

    updated = update_offer(
        db_session,
        offer=offer,
        group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label),
        actor_id=uuid.uuid4(),
    )

    assert updated.vehicle_snapshot_frozen_at is not None
    assert updated.base_price == Decimal("50000.00")
    assert updated.options_total == Decimal("800.00")
    assert updated.list_price == Decimal("50800.00")
    assert updated.accessories_total == Decimal("0.00")
    assert updated.total_before_discount == Decimal("50800.00")
    assert updated.discount_amount == Decimal(0)
    assert updated.gross_price == Decimal("50800.00")
    assert updated.cost_basis == Decimal("42000.00")
    assert updated.margin == Decimal("8800.00")

    line_items = db_session.query(SalesLineItem).filter_by(offer_id=updated.id).all()
    assert len(line_items) == 1
    assert line_items[0].kind == LineItemKind.FACTORY_OPTION
    assert line_items[0].code == "LED"


def _priced_stock_item_with_landed_cost(db_session, tenant_id):
    """KAN-25 fixture: a used car bought from a private individual (no
    real input VAT paid), so the fiktiver Vorsteuerabzug applies and
    the acquisition cost genuinely differs from the raw purchase price.
    KAN-920 (ADR-254): what it cost beyond the purchase price is the
    dialog's «Nebenkosten», booked as a Wagenbuch `landed_cost` line.
    """

    item = create_stock_item(
        db_session,
        tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="Audi A4 2.0 TDI Avant", condition=StockItemCondition.USED),
        actor_id=uuid.uuid4(),
    )
    item = record_purchase(
        db_session,
        item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(db_session, tenant_id=item.tenant_id, name="Privat, Hans Muster"),
            odometer_km=42_000,
            key_count=2,
            supplier_is_vat_registered=False,
            purchase_price=Decimal("30000.00"),
            purchase_date="2026-01-01", vin=unique_vin(),
            additional_costs=Decimal("800.00"),  # prep/transport
        ),
        actor_id=uuid.uuid4(),
    )
    return item


def test_stock_item_pricing_returns_landed_cost_and_notional_input_tax(db_session):
    """KAN-25 exit criterion 1: get_stock_item_pricing returns the landed
    cost and the notional input tax fields, correctly signed — no sign
    applied at this layer. KAN-920: the landed cost is the sum of the car's
    Wagenbuch `landed_cost` lines (`landedCostTotal`); `landedCost` is gone.
    """

    dealership = _make_dealership(db_session)
    item = _priced_stock_item_with_landed_cost(db_session, dealership.id)

    pricing = get_stock_item_pricing(db_session, tenant_id=dealership.id, stock_item_id=item.id)

    assert pricing["landedCostTotal"] == Decimal("800.00")
    assert "landedCost" not in pricing
    assert pricing["purchasePrice"] == Decimal("30000.00")
    assert pricing["notionalInputTaxApplicable"] is True
    assert pricing["notionalInputTaxRate"] == dealership.vat_rate
    assert pricing["notionalInputTaxAmount"] == item.notional_input_tax_amount
    assert pricing["notionalInputTaxAmount"] > 0  # a credit, stored positive — never pre-negated


def test_landed_cost_and_notional_input_tax_survive_acquisition_to_offer(db_session):
    """KAN-25 exit criterion 3: the value read from a Sales offer equals
    the value persisted at acquisition — the acquisition-to-offer hop,
    end to end, in one test rather than two units that never cross it
    (the trap the ticket named).
    """

    dealership = _make_dealership(db_session)
    item = _priced_stock_item_with_landed_cost(db_session, dealership.id)
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    updated = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label),
        actor_id=uuid.uuid4(),
    )

    snapshot = updated.vehicle_snapshot
    assert Decimal(snapshot["landedCostTotal"]) == Decimal("800.00")
    assert "landedCost" not in snapshot
    assert snapshot["notionalInputTaxApplicable"] == item.notional_input_tax_applicable
    assert Decimal(snapshot["notionalInputTaxRate"]) == item.notional_input_tax_rate
    assert Decimal(snapshot["notionalInputTaxAmount"]) == item.notional_input_tax_amount


def test_margin_uses_landed_cost_net_of_the_notional_input_tax_credit(db_session):
    """KAN-25's sign test: the credit REDUCES cost basis. A sign error
    (adding instead of subtracting) would silently overstate cost and
    understate margin by twice the credit — invisible until it's on a
    VAT return, per the ticket's own warning. KAN-920 (Anto, Q2): the basis
    is the Einstandspreis plus every Wagenbuch `landed_cost` line, net of it.
    """

    dealership = _make_dealership(db_session)
    item = _priced_stock_item_with_landed_cost(db_session, dealership.id)
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    updated = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label),
        actor_id=uuid.uuid4(),
    )

    expected_cost_basis = Decimal("30800.00") - item.notional_input_tax_amount
    assert updated.cost_basis == expected_cost_basis
    assert updated.cost_basis < Decimal("30800.00")  # the credit reduced it, not inflated it
    assert updated.margin == updated.gross_price - expected_cost_basis


def test_every_wagenbuch_landed_cost_line_counts_towards_the_cost_basis(db_session):
    """KAN-920 (Anto, 2026-12-03, Q2): a landed cost booked by hand in the
    Wagenbuch counts as the dialog's «Nebenkosten» do — before KAN-920 the
    margin read only the stock item's own figure and ignored every line."""

    import datetime as dt

    from app.inventory.models.stock_item_ledger import LedgerCategory
    from app.inventory.services.ledger import record_cost

    dealership = _make_dealership(db_session)
    item = _priced_stock_item_with_landed_cost(db_session, dealership.id)
    record_cost(
        db_session, item=item, category=LedgerCategory.LANDED_COST, amount=Decimal("450.00"),
        occurred_at=dt.datetime(2026, 1, 5, tzinfo=dt.UTC), source_ref="zoll-2026-01", actor_id=uuid.uuid4(),
    )
    # Another category is no landed cost: the margin's basis leaves it out (FR-I-15a).
    record_cost(
        db_session, item=item, category=LedgerCategory.AUFBEREITUNG, amount=Decimal("300.00"),
        occurred_at=dt.datetime(2026, 1, 6, tzinfo=dt.UTC), source_ref="prep-2026-01", actor_id=uuid.uuid4(),
    )
    db_session.commit()
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    updated = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label),
        actor_id=uuid.uuid4(),
    )

    assert Decimal(updated.vehicle_snapshot["landedCostTotal"]) == Decimal("1250.00")
    assert updated.cost_basis == Decimal("31250.00") - item.notional_input_tax_amount


def test_a_snapshot_frozen_before_kan920_keeps_its_cost_basis():
    """ADR-041: a frozen offer never changes. A snapshot frozen before
    KAN-920 carries the item's `landedCost` figure (the whole acquisition
    cost) and no `landedCostTotal`; it keeps the basis it was frozen with."""

    from app.sales.services.pricing import _cost_basis_from_snapshot

    legacy = {"purchasePrice": "30000.00", "landedCost": "30800.00", "notionalInputTaxAmount": "100.00"}
    assert _cost_basis_from_snapshot(legacy) == Decimal("30700.00")
    legacy_without_figure = {"purchasePrice": "30000.00", "landedCost": None, "notionalInputTaxAmount": "100.00"}
    assert _cost_basis_from_snapshot(legacy_without_figure) == Decimal("29900.00")
    current = {"purchasePrice": "30000.00", "landedCostTotal": "800.00", "notionalInputTaxAmount": "100.00"}
    assert _cost_basis_from_snapshot(current) == Decimal("30700.00")
    not_bought = {"purchasePrice": None, "landedCostTotal": "800.00", "notionalInputTaxAmount": None}
    assert _cost_basis_from_snapshot(not_bought) is None


def test_cost_basis_falls_back_to_purchase_price_when_no_landed_cost_recorded(db_session):
    """Backward compatible: a car bought with no «Nebenkosten» and no
    landed-cost line in its Wagenbuch has the purchase price as its basis.
    Same fixture and assertion as
    test_selecting_a_stock_vehicle_freezes_snapshot_and_builds_pricing.
    """

    dealership = _make_dealership(db_session)
    item = _priced_stock_item(db_session, dealership.id)
    assert get_stock_item_pricing(db_session, tenant_id=dealership.id, stock_item_id=item.id)["landedCostTotal"] == 0
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    updated = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label),
        actor_id=uuid.uuid4(),
    )

    assert updated.cost_basis == Decimal("42000.00")
    assert updated.margin == Decimal("8800.00")


def _priced_stock_item_no_landed_cost_but_vat_free_supplier(db_session, tenant_id):
    """KAN-71 fixture: a used car bought from a private individual — the
    fiktiver Vorsteuerabzug applies — but landed_cost was never entered.
    Unlike _priced_stock_item (supplier_is_vat_registered=True, so there
    is no credit to lose either way), this item genuinely carries a
    stored notional_input_tax_amount with no landed_cost to net it off
    against — the exact combination the fallback branch was dropping.
    """

    item = create_stock_item(
        db_session,
        tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="Audi A4 2.0 TDI Avant", condition=StockItemCondition.USED),
        actor_id=uuid.uuid4(),
    )
    item = record_purchase(
        db_session,
        item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(db_session, tenant_id=item.tenant_id, name="Privat, Hans Muster"),
            odometer_km=42_000,
            key_count=2,
            supplier_is_vat_registered=False,
            purchase_price=Decimal("30000.00"),
            purchase_date="2026-01-01", vin=unique_vin(),
        ),
        actor_id=uuid.uuid4(),
    )
    return item


def test_cost_basis_nets_the_notional_credit_off_purchase_price_when_no_landed_cost_recorded(db_session):
    """KAN-71: _cost_basis_from_snapshot's fallback (no landed_cost) used
    to return bare purchase_price, silently dropping a real credit — the
    same sign bug test_margin_uses_landed_cost_net_of_the_notional_input_
    tax_credit guards on the landed-cost branch, but for this one nothing
    covered it."""

    dealership = _make_dealership(db_session)
    item = _priced_stock_item_no_landed_cost_but_vat_free_supplier(db_session, dealership.id)
    assert get_stock_item_pricing(db_session, tenant_id=dealership.id, stock_item_id=item.id)["landedCostTotal"] == 0
    assert item.notional_input_tax_applicable is True
    assert item.notional_input_tax_amount > 0  # a credit exists to lose
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    updated = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label),
        actor_id=uuid.uuid4(),
    )

    expected_cost_basis = item.purchase_price - item.notional_input_tax_amount
    assert updated.cost_basis == expected_cost_basis
    assert updated.cost_basis < item.purchase_price  # the credit reduced it, not just equalled it
    assert updated.margin == updated.gross_price - expected_cost_basis


def test_percent_discount_resolves_against_total_before_discount(db_session):
    dealership = _make_dealership(db_session)
    tenant_id = dealership.id
    item = _priced_stock_item(db_session, tenant_id)
    offer = create_offer(db_session, tenant_id=tenant_id, actor_id=uuid.uuid4())
    offer = update_offer(
        db_session,
        offer=offer,
        group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label),
        actor_id=uuid.uuid4(),
    )

    updated = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(), data=OfferUpdate(discount_type="percent", discount_value=Decimal(10)),
        actor_id=uuid.uuid4(),
    )

    assert updated.discount_amount == Decimal("5080.00")
    assert updated.gross_price == Decimal("45720.00")


def test_amount_discount_is_used_as_is(db_session):
    dealership = _make_dealership(db_session)
    tenant_id = dealership.id
    item = _priced_stock_item(db_session, tenant_id)
    offer = create_offer(db_session, tenant_id=tenant_id, actor_id=uuid.uuid4())
    offer = update_offer(
        db_session,
        offer=offer,
        group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label),
        actor_id=uuid.uuid4(),
    )

    updated = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(), data=OfferUpdate(discount_type="amount", discount_value=Decimal(2000)),
        actor_id=uuid.uuid4(),
    )
    assert updated.discount_amount == Decimal(2000)
    assert updated.gross_price == Decimal("48800.00")


def test_manual_configuration_has_no_cost_basis_or_margin(db_session):
    tenant_id = uuid.uuid4()
    offer = create_offer(db_session, tenant_id=tenant_id, actor_id=uuid.uuid4())

    updated = update_offer(
        db_session,
        offer=offer,
        group_id=uuid.uuid4(),
        data=OfferUpdate(
            vehicle_source="manual", vehicle_label="Volkswagen Käfer", manual_vehicle_condition="used",
            manual_base_price=Decimal("18000.00"),
        ),
        actor_id=uuid.uuid4(),
    )

    assert updated.base_price == Decimal("18000.00")
    assert updated.gross_price == Decimal("18000.00")
    assert updated.cost_basis is None
    assert updated.margin is None


def test_reselecting_the_same_vehicle_does_not_refreeze(db_session):
    """Confirmed live, verbatim: "a later catalogue correction never
    changes an existing offer." """

    dealership = _make_dealership(db_session)
    tenant_id = dealership.id
    item = _priced_stock_item(db_session, tenant_id)
    offer = create_offer(db_session, tenant_id=tenant_id, actor_id=uuid.uuid4())
    first = update_offer(
        db_session,
        offer=offer,
        group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label),
        actor_id=uuid.uuid4(),
    )
    frozen_at = first.vehicle_snapshot_frozen_at

    # A later catalogue correction to the stock item itself...
    item.base_price = Decimal("99999.00")
    db_session.commit()

    # ...must not change anything on an offer already frozen for it, even
    # touched again via an unrelated field.
    second = update_offer(
        db_session, offer=first, group_id=uuid.uuid4(), data=OfferUpdate(leasing_term_months=36), actor_id=uuid.uuid4()
    )
    assert second.vehicle_snapshot_frozen_at == frozen_at
    assert second.base_price == Decimal("50000.00")


def test_switching_to_a_different_stock_item_refreezes(db_session):
    dealership = _make_dealership(db_session)
    tenant_id = dealership.id
    item_a = _priced_stock_item(db_session, tenant_id)
    item_b = _priced_stock_item(db_session, tenant_id)
    item_b.base_price = Decimal("30000.00")
    item_b.list_price = Decimal("30000.00")
    db_session.commit()

    offer = create_offer(db_session, tenant_id=tenant_id, actor_id=uuid.uuid4())
    offer = update_offer(
        db_session,
        offer=offer,
        group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item_a.id, vehicle_label=item_a.vehicle_label),
        actor_id=uuid.uuid4(),
    )
    assert offer.base_price == Decimal("50000.00")

    switched = update_offer(
        db_session,
        offer=offer,
        group_id=uuid.uuid4(),
        data=OfferUpdate(stock_item_id=item_b.id, vehicle_label=item_b.vehicle_label),
        actor_id=uuid.uuid4(),
    )
    assert switched.base_price == Decimal("30000.00")


def _used_car_priced_via_intake(db_session, tenant_id, *, list_price=None, effective_price=None):
    """The ONLY way an ordinary used car is priced in this codebase: the
    intake screen creates the item, then Listenpreis/Effektivpreis are
    set inline on the detail page. set_options() is never reached — it
    refuses any condition outside new/tagesz/demo, so base_price stays
    structurally unset for the ordinary used-car case (KAN-62).
    """

    item = create_stock_item(
        db_session,
        tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="VW Golf 8 GTI", condition=StockItemCondition.USED),
        actor_id=uuid.uuid4(),
    )
    if list_price is not None:
        item.list_price = list_price
    if effective_price is not None:
        item.effective_price = effective_price
    db_session.commit()
    return item


def test_get_stock_item_pricing_falls_back_to_list_price_for_a_used_car_with_no_options(db_session):
    dealership = _make_dealership(db_session)
    item = _used_car_priced_via_intake(db_session, dealership.id, list_price=Decimal("32000.00"))
    assert item.base_price is None  # confirms the fixture matches the real bug's precondition

    pricing = get_stock_item_pricing(db_session, tenant_id=dealership.id, stock_item_id=item.id)

    assert pricing["basePrice"] == Decimal("32000.00")


def test_get_stock_item_pricing_prefers_effective_price_over_list_price_when_they_differ(db_session):
    dealership = _make_dealership(db_session)
    item = _used_car_priced_via_intake(
        db_session, dealership.id, list_price=Decimal("32000.00"), effective_price=Decimal("29500.00")
    )

    pricing = get_stock_item_pricing(db_session, tenant_id=dealership.id, stock_item_id=item.id)

    assert pricing["basePrice"] == Decimal("29500.00")


def test_get_stock_item_pricing_stays_honestly_none_when_nothing_is_set(db_session):
    """The fallback must never fabricate a price: with none of
    base_price/list_price/effective_price set, basePrice stays None —
    build_up()'s own existing Decimal(0) fallback (unchanged by this fix)
    is what turns that into a reported zero, not a guess made here."""

    dealership = _make_dealership(db_session)
    item = _used_car_priced_via_intake(db_session, dealership.id)

    pricing = get_stock_item_pricing(db_session, tenant_id=dealership.id, stock_item_id=item.id)

    assert pricing["basePrice"] is None


def test_base_price_fallback_does_not_apply_when_factory_options_exist(db_session):
    """A catalogue-configured car (set_options already ran) must keep its
    real base_price — the number options are added on top of — never
    silently swapped for list_price/effective_price."""

    dealership = _make_dealership(db_session)
    item = _priced_stock_item(db_session, dealership.id)  # NEW condition, set_options already ran

    pricing = get_stock_item_pricing(db_session, tenant_id=dealership.id, stock_item_id=item.id)

    assert pricing["basePrice"] == item.base_price == Decimal("50000.00")


def test_an_offer_against_an_ordinary_used_car_gets_a_real_price_end_to_end(db_session):
    """KAN-62, reproduced exactly as found live: create a stock item the
    normal way, price it the only way the UI allows, build an offer
    against it — the price must not freeze at CHF 0."""

    dealership = _make_dealership(db_session)
    item = _used_car_priced_via_intake(db_session, dealership.id, effective_price=Decimal("32000.00"))
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    updated = update_offer(
        db_session, offer=offer, group_id=uuid.uuid4(),
        data=OfferUpdate(vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label),
        actor_id=uuid.uuid4(),
    )

    assert updated.base_price == Decimal("32000.00")
    assert updated.list_price == Decimal("32000.00")
    assert updated.gross_price == Decimal("32000.00")
    assert Decimal(updated.vehicle_snapshot["effectivePrice"]) == Decimal("32000.00")


def test_margin_has_no_group_scoped_reader_anywhere(client):
    """ADR-029/049 — structural, not a filtered column: there is no
    group-scoped endpoint for sales_offer/sales_contract/sales_deal at
    all."""

    schema = client.app.openapi()
    group_paths = [p for p in schema["paths"] if "/sales/" in p and "group" in p.lower()]
    assert group_paths == []
