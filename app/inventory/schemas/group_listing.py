"""ADR-055: the group-readable stock projection is its own enumerated
shape, never the tenant grid's schema with fields hidden at
serialization time. effectivePrice, discounts/promotions, acquisition
(landedCost, notionalInputTax*, purchasePrice) and Wagenbuch data are
absent BY CONSTRUCTION here — a field this schema never declares can't
leak through a forgotten `exclude` list the way a shared schema's could.
listPrice stands in for effectivePrice; dealershipId/dealershipLabel are
first-class, filterable/sortable dimensions unique to this projection.
"""

import datetime as dt
import uuid
from decimal import Decimal

from pydantic import Field

from app.core.schemas import CamelModel
from app.inventory.models.stock_item import LifecycleStatus, ReservationState, StockItemCondition


class StockItemGroupRead(CamelModel):
    id: uuid.UUID
    dealership_id: uuid.UUID
    dealership_label: str
    stock_number: str
    vin: str | None
    vehicle_label: str
    plate: str | None = Field(
        default=None,
        description=(
            "KAN-1129 PR-4b (ADR-361): the car's Kontrollschild current on the Swiss day in the caller's group's "
            "register; null for a car without one or without a vehicle record. Not sortable (Vehicle's value)."
        ),
    )
    lifecycle_status: LifecycleStatus
    reservation_state: ReservationState
    condition: StockItemCondition
    odometer_km: int | None
    list_price: Decimal | None
    first_registration_date: dt.date | None
    updated_at: dt.datetime


class StockItemGroupPage(CamelModel):
    """Same page envelope as the tenant grid's StockItemPage (KAN-152)."""

    items: list[StockItemGroupRead]
    next_cursor: str | None
    total: int
    total_is_estimate: bool


class GroupStockDealershipRead(CamelModel):
    """KAN-565: one Betrieb of the caller's group, as the group stock
    listing's «Betrieb» filter offers it — the id the listing's
    `dealershipId` / `dealershipIdNot` take and the label it shows."""

    id: uuid.UUID
    label: str


class GroupStockDealershipList(CamelModel):
    """The whole roster in one response: a group has a handful of Betriebe,
    never a page's worth."""

    items: list[GroupStockDealershipRead]
