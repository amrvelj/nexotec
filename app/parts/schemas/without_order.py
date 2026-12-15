"""The API shapes of the list «Teile ohne Auftrag» (KAN-1006 PR-2; slice 2, section 3.6; T11)."""

import datetime as dt
import uuid
from typing import Annotated

from pydantic import Field

from app.core.permissions import WORKSHOP_FIGURE
from app.core.schemas import CamelModel
from app.core.validators import DecimalStr
from app.parts.models.purchase import LABEL_LENGTH

# A quantity in the article's unit: a decimal string, three decimals at most (ADR-261 (1)).
Quantity = Annotated[DecimalStr, Field(max_digits=12, decimal_places=3)]


class PartWithoutOrderCostRead(CamelModel):
    """What only «see purchase prices and cost» shows (section 3.19; check 153). `unitValue` is
    the purchase price net per unit the piece came with, `value` what the pieces on the row cost;
    both null when it arrived without a price (check 134, «cost unknown»)."""

    unit_value: DecimalStr | None
    value: DecimalStr | None


class PartWithoutOrderRead(CamelModel):
    id: uuid.UUID
    # `surplus`: what a pack brought beyond what its lines needed (ruling 93).
    cause: str
    article_id: uuid.UUID
    article_number: str
    article_name: str
    unit: str | None
    location_id: uuid.UUID
    # Where the pieces lie.
    location_name: str
    purchase_order_id: uuid.UUID
    purchase_order_number: str
    supplier_contact_id: uuid.UUID
    supplier_name: str
    # The order whose arrival brought the surplus.
    came_with_order_number: str | None
    quantity: DecimalStr
    since: dt.datetime
    # Null for a reader without «see purchase prices and cost».
    cost: Annotated[PartWithoutOrderCostRead | None, WORKSHOP_FIGURE]


class PartsWithoutOrderList(CamelModel):
    items: list[PartWithoutOrderRead]
    # Whether the Betrieb keeps write-off reasons: then the dialog chooses one, else it is typed
    # (ruling 202).
    write_off_reasons_listed: bool


class PartWriteOffCreate(CamelModel):
    quantity: Quantity
    # One of the Betrieb's write-off reasons — or, while it keeps none, the reason typed.
    reason_id: uuid.UUID | None = None
    reason_text: str | None = Field(default=None, max_length=LABEL_LENGTH)


class PartWriteOffRead(CamelModel):
    id: uuid.UUID
    document_number: str
    quantity: DecimalStr
    reason: str
    remaining: PartWithoutOrderRead
