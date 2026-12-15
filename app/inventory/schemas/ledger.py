import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated

from app.core.permissions import STOCK_FIGURE
from app.core.schemas import CamelModel
from app.core.validators import DecimalStr
from app.inventory.models.stock_item_ledger import LedgerCategory, LedgerDirection


class RecordCostRequest(CamelModel):
    category: LedgerCategory
    amount: DecimalStr
    occurred_at: dt.datetime
    source_ref: str


class LedgerEntryRead(CamelModel):
    id: uuid.UUID
    stock_item_id: uuid.UUID
    category: LedgerCategory
    direction: LedgerDirection
    amount: Annotated[Decimal | None, STOCK_FIGURE]
    occurred_at: dt.datetime
    source_ref: str
    is_auto: bool
    created_at: dt.datetime


class LedgerEntryPage(CamelModel):
    items: list[LedgerEntryRead]
