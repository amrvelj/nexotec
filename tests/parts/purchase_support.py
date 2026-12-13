"""KAN-1006 test support: a Betrieb that buys parts for its orders — a supplier, the seat
location, two articles — and the calls of the order into `parts.public`, as the order will
make them (each with its own key and the line's sequence)."""

from __future__ import annotations

import datetime as dt
import itertools
import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.relative_dates import today_in_session_zone
from app.parts import public as parts
from tests import parts_support as p
from tests.parts import article_support as a
from tests.stock_support import supplier_contact
from tests.token_support import dealer_group_of

_KEYS = itertools.count(1)


def key(action: str = "call") -> str:
    """A key in the order's reserved shape, fresh per call."""

    return f"aftersales.parts_{action}:{uuid.uuid4()}:{next(_KEYS)}"


def today() -> dt.date:
    return today_in_session_zone()[0]


@dataclass
class Garage:
    shop: a.Shop
    group_id: uuid.UUID
    supplier_id: uuid.UUID
    location_id: uuid.UUID
    oil: uuid.UUID  # «l», takes decimals
    pads: uuid.UUID  # «Stk», whole pieces
    sequences: dict[uuid.UUID, int] = field(default_factory=dict)

    @property
    def dealership_id(self) -> uuid.UUID:
        return self.shop.dealership_id

    def purpose(self, reference: uuid.UUID, *, order_number: str = "SA-2026-00042", vehicle_id=None) -> parts.Purpose:
        """The line's next sequence, as the order would count it."""

        self.sequences[reference] = self.sequences.get(reference, 0) + 1
        return parts.Purpose(
            reference=reference, sequence=self.sequences[reference], order_number=order_number, vehicle_id=vehicle_id
        )

    def next_sequence(self, reference: uuid.UUID) -> int:
        self.sequences[reference] = self.sequences.get(reference, 0) + 1
        return self.sequences[reference]


def garage(client, db: Session) -> Garage:
    shop = a.make_shop(client, db, p.betrieb(client, db))
    a.setting(db, shop, "parts.prices_entered", "net")
    oil = a.create(client, shop, "OEL-5W30", "Motorenöl 5W-30", unitId=shop.litre)
    pads = a.create(client, shop, "BB-V-1182", "Bremsbeläge vorne (Satz)")
    return Garage(
        shop=shop,
        group_id=dealer_group_of(shop.dealership_id),
        supplier_id=supplier_contact(db, tenant_id=shop.dealership_id, name="Teile Muster AG", business=True),
        location_id=a.seat_of(db, shop.dealership_id),
        oil=uuid.UUID(oil["id"]),
        pads=uuid.UUID(pads["id"]),
    )


def line(
    article_id: uuid.UUID,
    quantity,
    *shares: parts.ShareOrder,
    unit_price="12.5000",
    expected_date: dt.date | None = None,
    deposit=None,
) -> parts.PurchaseLineOrder:
    return parts.PurchaseLineOrder(
        article_id=article_id,
        quantity=Decimal(str(quantity)),
        unit_price=None if unit_price is None else Decimal(str(unit_price)),
        deposit_per_unit=None if deposit is None else Decimal(str(deposit)),
        expected_date=expected_date or today() + dt.timedelta(days=2),
        shares=shares,
    )


def share(purpose: parts.Purpose, quantity) -> parts.ShareOrder:
    return parts.ShareOrder(purpose=purpose, quantity=Decimal(str(quantity)))


def order(
    db: Session,
    g: Garage,
    *lines: parts.PurchaseLineOrder,
    placed_via=parts.PlacedVia.SHOP,
    supplier_order_number=None,
    idempotency_key: str | None = None,
    actor_id: uuid.UUID | None = None,
):
    return parts.order_for_purposes(
        db,
        dealership_id=g.dealership_id,
        group_id=g.group_id,
        actor_id=actor_id,
        supplier_contact_id=g.supplier_id,
        location_id=g.location_id,
        placed_via=placed_via,
        supplier_order_number=supplier_order_number,
        lines=lines,
        idempotency_key=idempotency_key or key("order"),
    )


def arrive(
    db: Session,
    g: Garage,
    reference: uuid.UUID,
    line_id: uuid.UUID,
    quantity,
    *,
    unit_price=None,
    sequence: int | None = None,
    idempotency_key: str | None = None,
    actor_id: uuid.UUID | None = None,
):
    return parts.mark_arrived(
        db,
        dealership_id=g.dealership_id,
        actor_id=actor_id,
        purpose_reference=reference,
        sequence=sequence if sequence is not None else g.next_sequence(reference),
        purchase_order_line_id=line_id,
        quantity=Decimal(str(quantity)),
        unit_price=None if unit_price is None else Decimal(str(unit_price)),
        idempotency_key=idempotency_key or key("arrived"),
    )


def take_back(
    db: Session,
    g: Garage,
    reference: uuid.UUID,
    arrival_id: uuid.UUID,
    *,
    sequence: int | None = None,
    idempotency_key: str | None = None,
):
    return parts.take_back_arrival(
        db,
        dealership_id=g.dealership_id,
        actor_id=None,
        purpose_reference=reference,
        sequence=sequence if sequence is not None else g.next_sequence(reference),
        arrival_id=arrival_id,
        idempotency_key=idempotency_key or key("take_back"),
    )


def new_date(
    db: Session,
    g: Garage,
    reference: uuid.UUID,
    line_id: uuid.UUID,
    expected_date: dt.date,
    *,
    sequence: int | None = None,
    idempotency_key: str | None = None,
):
    return parts.change_expected_date(
        db,
        dealership_id=g.dealership_id,
        actor_id=None,
        purpose_reference=reference,
        sequence=sequence if sequence is not None else g.next_sequence(reference),
        purchase_order_line_id=line_id,
        expected_date=expected_date,
        idempotency_key=idempotency_key or key("date"),
    )
