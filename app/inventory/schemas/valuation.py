"""WP-7 PR-9 (ADR-066/ADR-048) — a read-only denormalized pointer. There
is deliberately no create/update schema here — Stock is a reader, never
the module that models a valuation's own inputs/deductibles/status
(app.valuation is).
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Literal

from app.core.permissions import VALUATION_FIGURE
from app.core.schemas import CamelModel
from app.valuation.public import ValuationSource


class ValuationRefRead(CamelModel):
    valuation_id: uuid.UUID | None
    amount: Annotated[Decimal | None, VALUATION_FIGURE]
    valued_at: dt.datetime | None
    source: str | None


class StockItemValuationRead(CamelModel):
    """KAN-927 PR-2 (PRD-Stock FR-I-16): one valuation of the car, as the
    valuations tab lists it — read through `valuation.public`, never stored
    by Stock. `createdByLabel` is the user's name; absent when the user is
    unknown here (ADR-093)."""

    valuation_id: uuid.UUID
    valuation_number: str
    created_at: dt.datetime
    created_by: uuid.UUID | None
    created_by_label: str | None
    source: ValuationSource
    final_offer: Annotated[Decimal | None, VALUATION_FIGURE]
    # Derived on read by valuation, never stored.
    status: Literal["draft", "valid", "expired", "used"]
    is_current: bool


class ValuationDeltaRead(CamelModel):
    """The current valuation against the previous one (FR-I-16, 2026-08-21):
    in CHF, and as a percentage of the previous figure (one decimal; absent
    when the previous figure is zero)."""

    amount: Annotated[Decimal | None, VALUATION_FIGURE]
    percent: Annotated[Decimal | None, VALUATION_FIGURE]
    previous_valuation_id: uuid.UUID


class StockItemValuationList(CamelModel):
    """Every valuation of the car, newest first; the newest is current.
    `currentDelta` is absent with fewer than two."""

    items: list[StockItemValuationRead]
    current_delta: ValuationDeltaRead | None
