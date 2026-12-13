"""KAN-965 test support: a Betrieb with Aftersales and the module Parts, a stock article kept at
its seat, and a purchase order line for the shelf to receive on (decision 101).

The goods receipt dialog that makes that purchase order in the background is KAN-965 PR-2; until
then the line is written here as the receipt will write it, and the shelf is driven through
`app.parts.services.stock`, its one writer."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.parts.models.article_location import PartsLocation
from app.parts.models.purchase import PlacedVia, PurchaseOrder, PurchaseOrderKind, PurchaseOrderLine
from app.parts.models.stock import Stock
from app.parts.services import stock as shelf
from app.parts.services import suppliers
from tests import parts_support as p
from tests.parts import article_support as a
from tests.stock_support import supplier_contact
from tests.token_support import dealer_group_of


@dataclass
class Shelf:
    shop: a.Shop
    article_id: uuid.UUID
    parts_location_id: uuid.UUID
    supplier_id: uuid.UUID

    @property
    def dealership_id(self) -> uuid.UUID:
        return self.shop.dealership_id

    @property
    def key(self) -> shelf.StockKey:
        return (self.article_id, self.parts_location_id)


def make_shelf(client, db: Session, *, number: str = "FI-OEL-2241", name: str = "Ölfilter") -> Shelf:
    shop = a.make_shop(client, db, p.betrieb(client, db, modules=p.WITH_PARTS))
    seat = a.seat(db, shop)
    article = a.create_stock(client, shop, number, name, locations=[{"locationId": seat, "storagePlace": "R3-F2"}])
    location = db.scalars(
        select(PartsLocation).where(
            PartsLocation.tenant_id == shop.dealership_id, PartsLocation.location_id == uuid.UUID(seat)
        )
    ).one()
    contact_id = supplier_contact(db, tenant_id=shop.dealership_id, name="Teile Muster AG", business=True)
    supplier = suppliers.ensure_supplier_row(
        db,
        dealership_id=shop.dealership_id,
        group_id=dealer_group_of(shop.dealership_id),
        contact_id=contact_id,
        actor_id=None,
    )
    db.commit()
    return Shelf(shop=shop, article_id=uuid.UUID(article["id"]), parts_location_id=location.id, supplier_id=supplier.id)


_NUMBERS = iter(range(1, 1_000_000))


def stock_line(db: Session, s: Shelf, quantity, unit_price) -> uuid.UUID:
    """A Stock-kind purchase order with one line, as the goods receipt will make it (ADR-356 (1))."""

    order = PurchaseOrder(
        tenant_id=s.dealership_id,
        number=f"TB-T-{next(_NUMBERS)}",
        supplier_id=s.supplier_id,
        parts_location_id=s.parts_location_id,
        kind=PurchaseOrderKind.STOCK,
        placed_via=PlacedVia.PHONE,
    )
    db.add(order)
    db.flush()
    line = PurchaseOrderLine(
        tenant_id=s.dealership_id,
        purchase_order_id=order.id,
        article_id=s.article_id,
        quantity_ordered=Decimal(str(quantity)),
        unit_price=Decimal(str(unit_price)),
        expected_date=dt.date(2026, 12, 14),
    )
    db.add(line)
    db.flush()
    return line.id


def locked(db: Session, s: Shelf) -> Stock:
    return shelf.lock_stock(db, dealership_id=s.dealership_id, keys=[s.key])[s.key]


def receive(db: Session, s: Shelf, quantity, unit_price, *, commit: bool = True) -> shelf.Posted:
    row = locked(db, s)
    posted = shelf.receive(
        db,
        row,
        quantity=Decimal(str(quantity)),
        unit_price=Decimal(str(unit_price)),
        purchase_order_line_id=stock_line(db, s, quantity, unit_price),
        actor_id=None,
    )
    if commit:
        db.commit()
    return posted


def book_out(db: Session, s: Shelf, quantity, *, line: uuid.UUID | None = None) -> shelf.Posted:
    posted = shelf.book_out(
        db,
        locked(db, s),
        quantity=Decimal(str(quantity)),
        purpose_reference=line or uuid.uuid4(),
        order_number="SA-2026-00042",
        actor_id=None,
    )
    db.commit()
    return posted


def take_back(db: Session, s: Shelf, booking_id: uuid.UUID, quantity) -> shelf.Posted:
    posted = shelf.take_back(db, locked(db, s), booking_id=booking_id, quantity=Decimal(str(quantity)), actor_id=None)
    db.commit()
    return posted


def row(db: Session, s: Shelf) -> Stock:
    db.expire_all()
    return db.scalars(select(Stock).where(Stock.article_id == s.article_id)).one()
