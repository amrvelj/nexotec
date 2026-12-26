"""SalesLineItem schemas (WP-8 PR-8, S-D14). One PUT body replaces the
whole line-item picture in a single call — accessories fully (add/update/
remove by presence of `id`) and factory options by per-id patch only
(never created/deleted here; they're system-managed by
services/snapshot.py::freeze_vehicle_snapshot).
"""

import uuid
from decimal import Decimal
from typing import Literal

from pydantic import Field

from app.core.schemas import CamelModel
from app.core.validators import DecimalStr
from app.sales.models.line_item import LineItemKind


class LineItemAccessoryInput(CamelModel):
    # None = a new row; set = update the existing row with this id (any
    # existing accessory row whose id is NOT present in the submitted list
    # is deleted — a full replace, per the module's own "PUT body" idiom).
    id: uuid.UUID | None = None
    code: str
    label: str
    # KAN-1620: no negative price and no quantity below 1 — a negative line
    # would lower the deal's price without showing as a discount, around the
    # no-negatives ruling (KAN-482) and the bounded discount (KAN-1328).
    # The bounds match the column, DECIMAL(12, 2) (models/line_item.py).
    unit_price: DecimalStr = Field(ge=0, max_digits=12, decimal_places=2)
    quantity: int = Field(default=1, ge=1)
    # The deal's own discount's bounds (ContractUpdate, KAN-482); never more
    # than the line it is taken off (KAN-1328, `require_discount_within`).
    discount_type: Literal["percent", "amount"] | None = None
    discount_value: DecimalStr | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    # Required to set a discount on this line when the vehicle is used
    # (see module docstring on services/line_items.py) — optional
    # otherwise.
    discount_suppressed_reason: str | None = None


class LineItemFactoryOptionPatch(CamelModel):
    """A factory-option row always exists already (frozen at snapshot
    time) — this patches `included` and/or its own per-line discount,
    never the row's identity (code/label/unitPrice come from the frozen
    snapshot and are not editable here)."""

    id: uuid.UUID
    included: bool
    discount_type: Literal["percent", "amount"] | None = None
    discount_value: DecimalStr | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    discount_suppressed_reason: str | None = None


class LineItemsReplaceRequest(CamelModel):
    accessories: list[LineItemAccessoryInput] = Field(default_factory=list)
    factory_options: list[LineItemFactoryOptionPatch] = Field(default_factory=list)


class LineItemRead(CamelModel):
    id: uuid.UUID
    kind: LineItemKind
    code: str
    label: str
    unit_price: Decimal
    quantity: int
    included: bool
    discount_type: str | None
    # The discount stands on the customer's offer: shown in Verkauf «ohne Preise» too (Anto, 24.12.2026, Q3 A).
    discount_value: Decimal | None
    discount_resolved_amount: Decimal | None
    discount_suppressed_reason: str | None
    position: int
    # KAN-595 — additive: a configured car's factory option in each language
    # as the provider delivered it (null where it sent none, and on every
    # other line); `label` is the fallback.
    label_de: str | None = None
    label_fr: str | None = None
    label_it: str | None = None
    label_en: str | None = None


class LineItemPage(CamelModel):
    items: list[LineItemRead]
