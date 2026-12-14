"""The plain values of a part bought for an order (KAN-1006 PR-1; ADR-162): what the order
hands to `parts.public` and what it gets back. No mapped class leaves Parts."""

from __future__ import annotations

import dataclasses
import datetime as dt
import enum
import uuid
from decimal import Decimal

# --- what the order hands in ----------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Purpose:
    """One line of an order, as Parts may know it (ADR-275 (3)), with the order's sequence for it."""

    reference: uuid.UUID
    sequence: int
    order_number: str
    vehicle_id: uuid.UUID | None = None


@dataclasses.dataclass(frozen=True)
class ShareOrder:
    purpose: Purpose
    quantity: Decimal


@dataclasses.dataclass(frozen=True)
class PurchaseLineOrder:
    article_id: uuid.UUID
    quantity: Decimal
    expected_date: dt.date
    shares: tuple[ShareOrder, ...]
    # Net (ADR-261); None when nobody knows it yet (check 134).
    unit_price: Decimal | None = None
    deposit_per_unit: Decimal | None = None


# --- what it gets back ----------------------------------------------------------------------


class ShareState(str, enum.Enum):
    """Section 3.5's states of a part bought for the order, as far as Parts knows them."""

    ORDERED = "ordered"
    PARTLY_ARRIVED = "partly_arrived"
    ARRIVED = "arrived"


@dataclasses.dataclass(frozen=True)
class Arrival:
    arrival_id: uuid.UUID
    quantity_to_share: Decimal
    quantity_surplus: Decimal
    unit_value: Decimal | None
    by_id: uuid.UUID | None
    by_label: str | None
    at: dt.datetime
    taken_back: bool


@dataclasses.dataclass(frozen=True)
class Share:
    """A share as the order draws it: plain values only (ADR-162)."""

    share_id: uuid.UUID
    purpose_reference: uuid.UUID
    order_number: str
    purchase_order_id: uuid.UUID
    purchase_order_number: str
    purchase_order_line_id: uuid.UUID
    article_id: uuid.UUID
    supplier_contact_id: uuid.UUID
    supplier_label: str
    quantity_ordered: Decimal
    quantity_arrived: Decimal
    # The value of the arrived pieces whose purchase price was known, exact (ADR-274 (6)), and
    # how many arrived without one (check 134).
    value_arrived: Decimal
    quantity_cost_unknown: Decimal
    expected_date: dt.date
    arrivals: tuple[Arrival, ...]
    # Rises with every change of the share; a fact carries it (ADR-356 (4)).
    version: int

    @property
    def quantity_on_the_way(self) -> Decimal:
        return self.quantity_ordered - self.quantity_arrived

    @property
    def state(self) -> ShareState:
        if self.quantity_arrived >= self.quantity_ordered:
            return ShareState.ARRIVED
        return ShareState.PARTLY_ARRIVED if self.quantity_arrived else ShareState.ORDERED


@dataclasses.dataclass(frozen=True)
class Superseded:
    """The call carried a sequence not above the last one applied for this line: nothing was done."""

    purpose_reference: uuid.UUID
    last_sequence: int


@dataclasses.dataclass(frozen=True)
class Ordered:
    purchase_order_id: uuid.UUID
    purchase_order_number: str
    shares: tuple[Share, ...]


@dataclasses.dataclass(frozen=True)
class Arrived:
    arrival_id: uuid.UUID
    share: Share
    quantity_surplus: Decimal


@dataclasses.dataclass(frozen=True)
class ArrivalTakenBack:
    arrival_id: uuid.UUID
    share: Share


@dataclasses.dataclass(frozen=True)
class PlacedPieces:
    """Bought pieces of one article at one location in one place (section 3.11): owed by the
    supplier (reference: the purchase order), on the order shelf (reference: the order's line),
    on the list «Teile ohne Auftrag» (reference: the purchase order), written off (reference: the
    write-off). `value` is what the pieces
    whose purchase price was known cost; pieces owed by the supplier are not bought yet and carry
    none."""

    article_id: uuid.UUID
    location_id: uuid.UUID
    place: str
    reference: uuid.UUID
    quantity: Decimal
    value: Decimal
    quantity_cost_unknown: Decimal


OWED_BY_SUPPLIER = "owed_by_supplier"
ORDER_SHELF = "order_shelf"
WITHOUT_ORDER = "without_order"
WRITTEN_OFF = "written_off"


# --- the list «Teile ohne Auftrag» (KAN-1006 PR-2) ----------------------------------------------


@dataclasses.dataclass(frozen=True)
class PartWithoutOrderView:
    """One row of the list as T11 draws it: what lies there, where it came from, since when.
    `unit_value` and `value` are the purchase price and its value — the API hides them without
    «see purchase prices and cost» (check 153); none when the arrival had no price (check 134)."""

    part_without_order_id: uuid.UUID
    cause: str
    # The arrival that brought the pieces (a surplus); what they left with is its unit value.
    arrival_id: uuid.UUID
    article_id: uuid.UUID
    location_id: uuid.UUID
    # Where the pieces lie, as Platform names the location (refreshed nightly, ADR-267 (2)).
    location_label: str
    purchase_order_id: uuid.UUID
    purchase_order_number: str
    purchase_order_line_id: uuid.UUID
    supplier_contact_id: uuid.UUID
    supplier_label: str
    # The order the arrival was ticked for: where the surplus came from.
    came_with_order_number: str | None
    quantity: Decimal
    unit_value: Decimal | None
    value: Decimal | None
    since: dt.datetime


@dataclasses.dataclass(frozen=True)
class WrittenOff:
    write_off_id: uuid.UUID
    document_number: str
    quantity: Decimal
    value: Decimal | None
    reason: str
    # What still lies on the list's row after it.
    remaining: PartWithoutOrderView


@dataclasses.dataclass(frozen=True)
class TakenFromList:
    """Pieces taken from the list for another order's line: the share they now lie in."""

    movement_id: uuid.UUID
    part_without_order_id: uuid.UUID
    quantity: Decimal
    share: Share
