"""FR-S-13 (KAN-928 PR-3): an offer's or a contract's versions, newest first."""

import datetime as dt
import uuid
from typing import Annotated, Any

from app.core.permissions import MARGIN_FIGURE, SALES_FIGURE, STOCK_FIGURE
from app.core.private_figures import PrivateFigureKeys
from app.core.schemas import CamelModel
from app.sales.models.version import VersionKind

# The private figures inside the blocks (KAN-872 PR-3, ADR-370): the keys `services/versions.py` and
# `services/snapshot.py` write. One fact, one mark: the car's purchase price, landed cost and notional
# input tax are Bestand's (`STOCK_FIGURE`, as on the stock read), so under the looser setting (Anto,
# 24.12.2026, Q2) a reader gets the same answer here as on the stock car.
_SNAPSHOT_FIGURES = PrivateFigureKeys(
    {
        # Since KAN-1327 a snapshot carries none of the cost's parts; versions kept before it do.
        "purchasePrice": STOCK_FIGURE,
        "landedCostTotal": STOCK_FIGURE,
        # A snapshot frozen before KAN-920 keeps the item's single landed-cost figure under this key.
        "landedCost": STOCK_FIGURE,
        "notionalInputTaxAmount": STOCK_FIGURE,
    }
)
_PRICING_FIGURES = PrivateFigureKeys(
    {
        # The discount stands on the customer's offer: not withheld (Anto, 24.12.2026, Q3 A).
        "costBasis": MARGIN_FIGURE,
        "margin": MARGIN_FIGURE,
        # KAN-1376 (HO-02): the contract's deposit.
        "depositAmount": SALES_FIGURE,
    }
)
_TRADE_IN_FIGURES = PrivateFigureKeys({"purchasePrice": SALES_FIGURE})


class VersionRead(CamelModel):
    """One version as it was written: the snapshot, the pricing build-up and the trade-in as
    plain JSON blocks (camelCase keys, amounts as decimal strings), the actor's name as it stood."""

    id: uuid.UUID
    version_number: int
    kind: VersionKind
    document_id: uuid.UUID | None
    vehicle_snapshot: Annotated[dict[str, Any] | None, _SNAPSHOT_FIGURES]
    pricing: Annotated[dict[str, Any], _PRICING_FIGURES]
    trade_in: Annotated[dict[str, Any] | None, _TRADE_IN_FIGURES]
    # KAN-1329: a contract version's legal texts, `{slot: {code, language, text}}`; null on an
    # offer's version and on one written before them.
    terms: dict[str, Any] | None = None
    created_at: dt.datetime
    created_by: uuid.UUID | None
    created_by_label: str | None


class VersionPage(CamelModel):
    items: list[VersionRead]
