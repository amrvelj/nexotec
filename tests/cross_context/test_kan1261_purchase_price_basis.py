"""KAN-1261 — the purchase price is the margin's cost basis exactly as typed (Stock books it, Sales
works out the margin's cost basis from Stock's figures: a flow across two contexts).

ADR-380 (3) (Anto, 2026-12-10): from a supplier who charges VAT, the price is typed
without VAT, so the Einstandspreis — the Wagenbuch's `einstandspreis` line and the
margin's cost basis (ADR-254: Einstandspreis + `landed_cost` lines − fiktiver
Vorsteuerabzug) — is net; from a private seller it is the price paid, less the
fiktiver Vorsteuerabzug (Art. 28a MWSTG). Stock stores the number as typed and no
VAT of its own (input tax is Finance's).

ADR-380 (7): a dealer who sells under margin taxation is VAT-registered, so he
counts as «MWST-pflichtig» when a car is bought from him: his contact prefills
the tick and the booking yields no fiktiver Vorsteuerabzug. How he taxes his own
sales is not recorded on the contact and does not change the prefill.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import select

from app.contact.public import supplier_contact as read_supplier_contact
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.models.stock_item_ledger import LedgerCategory, StockItemLedger
from app.inventory.schemas.purchase import RecordPurchaseRequest
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.pricing import get_stock_item_pricing
from app.inventory.services.purchase import record_purchase
from app.inventory.services.stock_item import create_stock_item
from app.sales.services.pricing import _cost_basis_from_snapshot
from tests.inventory.test_inventory_purchase import _make_dealership
from tests.stock_support import supplier_contact

_VIN = "WVWZZZ1KZAW000001"
_TYPED = Decimal("20000.00")


def _item(db_session, dealership) -> StockItem:
    return create_stock_item(
        db_session,
        tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="VW Golf", condition=StockItemCondition.USED, vin=_VIN),
        actor_id=uuid.uuid4(),
    )


def _book(db_session, item: StockItem, contact_id: uuid.UUID, *, vat_registered: bool) -> StockItem:
    return record_purchase(
        db_session,
        item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=contact_id,
            odometer_km=42_000,
            key_count=2,
            supplier_is_vat_registered=vat_registered,
            purchase_price=_TYPED,
            purchase_date=dt.date(2026, 12, 1),
        ),
        actor_id=uuid.uuid4(),
    )


def _cost_basis(pricing: dict) -> Decimal | None:
    """ADR-254 (1): the margin's cost basis as Sales computes it from the figures Stock hands
    the offer (`get_stock_item_pricing`, frozen as the snapshot) — Sales' own function."""

    return _cost_basis_from_snapshot(pricing)


def _einstandspreis_lines(db_session, item_id: uuid.UUID) -> list[Decimal]:
    return list(
        db_session.scalars(
            select(StockItemLedger.amount).where(
                StockItemLedger.stock_item_id == item_id, StockItemLedger.category == LedgerCategory.EINSTANDSPREIS
            )
        ).all()
    )


def test_from_a_vat_supplier_the_typed_net_price_is_the_cost_basis_with_no_notional_input_tax(db_session):
    dealership = _make_dealership(db_session)
    item = _item(db_session, dealership)
    supplier = supplier_contact(
        db_session, tenant_id=dealership.id, name="Auto Grossist AG", business=True, vat_registered=True, vat_status_confirmed=True
    )

    booked = _book(db_session, item, supplier, vat_registered=True)

    assert booked.purchase_price == _TYPED
    assert _einstandspreis_lines(db_session, item.id) == [_TYPED]
    assert (booked.notional_input_tax_applicable, booked.notional_input_tax_amount) == (False, None)
    pricing = get_stock_item_pricing(db_session, tenant_id=dealership.id, stock_item_id=item.id)
    assert _cost_basis(pricing) == _TYPED


def test_from_a_private_seller_the_price_paid_less_the_notional_input_tax_is_the_cost_basis(db_session):
    dealership = _make_dealership(db_session)
    item = _item(db_session, dealership)
    seller = supplier_contact(db_session, tenant_id=dealership.id, name="Hans Muster")

    booked = _book(db_session, item, seller, vat_registered=False)

    assert booked.purchase_price == _TYPED
    assert _einstandspreis_lines(db_session, item.id) == [_TYPED]
    # Art. 28a MWSTG at the Betrieb's 8.1 %: 20'000 × 8.1 / 108.1 = 1'498.61
    assert (booked.notional_input_tax_applicable, booked.notional_input_tax_amount) == (True, Decimal("1498.61"))
    pricing = get_stock_item_pricing(db_session, tenant_id=dealership.id, stock_item_id=item.id)
    assert _cost_basis(pricing) == Decimal("18501.39")


def test_a_vat_registered_dealer_under_margin_taxation_prefills_vat_liable_and_yields_no_notional_input_tax(db_session):
    dealership = _make_dealership(db_session)
    item = _item(db_session, dealership)
    # A used-car dealer: VAT-registered, selling his cars under margin taxation (Art. 24a MWSTG).
    # The contact holds only the registration; that alone decides the prefill.
    dealer = supplier_contact(
        db_session, tenant_id=dealership.id, name="Occasionen Meier GmbH", business=True, vat_registered=True, vat_status_confirmed=True
    )

    read = read_supplier_contact(db_session, group_id=dealership.dealer_group_id, contact_id=dealer)
    assert read is not None and read.vat_registered_prefill is True

    booked = _book(db_session, item, dealer, vat_registered=read.vat_registered_prefill)

    assert booked.supplier_is_vat_registered is True
    assert (booked.notional_input_tax_applicable, booked.notional_input_tax_rate, booked.notional_input_tax_amount) == (
        False,
        None,
        None,
    )
