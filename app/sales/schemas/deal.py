"""SalesDeal schemas — the overview grid's own read shape (ADR-060). A
distinct schema from OfferRead/ContractRead, matching app.inventory's own
"a separate, hand-authored schema, never the entity reused" convention for
a read model.
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated

from pydantic import Field

from app.core.permissions import MARGIN_FIGURE, SALES_FIGURE
from app.core.schemas import CamelModel


class DealRead(CamelModel):
    id: uuid.UUID
    entity_type: str
    # KAN-1695: null for an offer cancelled before it was generated.
    number: str | None
    status: str
    offer_id: uuid.UUID | None
    offer_number: str | None
    contract_id: uuid.UUID | None
    contract_number: str | None
    cancelled_contract_number: str | None = Field(
        default=None,
        description=(
            "KAN-1788: the deal's cancelled contract whose whole number was typed as `q`, set only when that number "
            "is why the row is listed."
        ),
    )
    contact_id: uuid.UUID | None
    contact_label: str | None
    contact_locality: str | None
    vehicle_label: str | None
    # KAN-570: the stock car's number (null for a manual car or none yet).
    stock_item_label: str | None = None
    # KAN-553: the live entity's «Fahrzeug im Lager geändert» flag.
    vehicle_changed_at: dt.datetime | None = None
    # KAN-926: the live entity's «Fahrzeug nicht mehr im Lager».
    vehicle_removed_from_stock_at: dt.datetime | None = None
    # KAN-928: a contract row's signature (null on an offer row, or unsigned):
    # «Wieder öffnen» is disabled with its reason on a signed one.
    contract_signed_at: dt.datetime | None = None
    # KAN-1375 (HO-01): a signed contract's agreed handover — the day, «HH:MM» and «voraussichtlich».
    delivery_date: dt.date | None = None
    delivery_time: str | None = None
    delivery_tentative: bool = False
    # KAN-1376 (HO-02): the deposit asked for now, its due day and «Anzahlung überfällig».
    deposit_amount: Annotated[Decimal | None, SALES_FIGURE] = None
    deposit_due_date: dt.date | None = None
    deposit_overdue: bool = False
    # KAN-1378 (HO-04): «Papiere offen», a point of the signed contract's registration is open.
    papers_open: bool = False
    # KAN-200: the responsible seller of the live entity; null = unassigned.
    owner_user_id: uuid.UUID | None = None
    owner_label: str | None = None
    gross_price: Decimal | None
    margin: Annotated[Decimal | None, MARGIN_FIGURE]
    documents_count: int
    created_at: dt.datetime
    updated_at: dt.datetime


class DealPage(CamelModel):
    items: list[DealRead]
    next_cursor: str | None
    total: int
    total_is_estimate: bool
