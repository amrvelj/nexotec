"""What «Rechnung anfordern» hands on, and the Swiss day Sales reads (KAN-523; Anto, 2026-11-01).

The plate the car leaves with is one value on the contract's registration since KAN-1379
(`contract_plate.py`): the dialog shows it, or types it when it is empty there, and
`sales.contract.plate_recorded` takes it to the car. `sales.contract.invoice_requested` carries none any
more; its keys stay, empty, because consumers know them (ADR-253: additive only).
"""

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from app.core.config import get_settings


@dataclass(frozen=True)
class HandoverPlate:
    """The plate as the user typed it, and the moves they confirmed."""

    plate: str
    canton: str
    move_from: Sequence[tuple[uuid.UUID, int]] = ()


def _clock() -> dt.datetime:
    """The wall clock `swiss_today` reads — one seam, so a test can hold the
    day still across midnight (KAN-1139)."""

    return dt.datetime.now(dt.UTC)


def now() -> dt.datetime:
    """The moment of a request; its stamp and its Swiss day come from one reading."""

    return _clock()


def swiss_day(moment: dt.datetime) -> dt.date:
    """The day of an instant in Switzerland — never the UTC day."""

    return moment.astimezone(ZoneInfo(get_settings().session_timezone)).date()


def swiss_today() -> dt.date:
    """Today in Switzerland."""

    return swiss_day(_clock())


def handover_payload(*, group_id: uuid.UUID, actor_id: uuid.UUID | None, requested_on: dt.date) -> dict:
    """The event's handover fields. A row published before KAN-1379 names the plate and the car here, and
    `vehicle.plate_on_invoice_requested` still records it."""

    return {
        "vehicleId": None,
        "vin": None,
        "groupId": str(group_id),
        "plate": None,
        "canton": None,
        "moveFrom": [],
        "requestedOn": requested_on.isoformat(),
        "requestedBy": str(actor_id) if actor_id else None,
    }
