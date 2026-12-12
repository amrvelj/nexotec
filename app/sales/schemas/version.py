"""FR-S-13 (KAN-928 PR-3): an offer's or a contract's versions, newest first."""

import datetime as dt
import uuid
from typing import Any

from app.core.schemas import CamelModel
from app.sales.models.version import VersionKind


class VersionRead(CamelModel):
    """One version as it was written: the snapshot, the pricing build-up and the trade-in as
    plain JSON blocks (camelCase keys, amounts as decimal strings), the actor's name as it stood."""

    id: uuid.UUID
    version_number: int
    kind: VersionKind
    document_id: uuid.UUID | None
    vehicle_snapshot: dict[str, Any] | None
    pricing: dict[str, Any]
    trade_in: dict[str, Any] | None
    created_at: dt.datetime
    created_by: uuid.UUID | None
    created_by_label: str | None


class VersionPage(CamelModel):
    items: list[VersionRead]
