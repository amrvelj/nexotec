"""What the contract page reads of a registration («Einlösung»; KAN-1378, HO-04; slice H-7, H-10):
the list as it stands, with what is worked out on read.

- **The paper going in** is named by the car: the Prüfungsbericht 13.20 A for a car that was never
  registered, the annulled Fahrzeugausweis for any other; unnamed while the condition is unknown.
- **«abgelaufen»** is a mark: an insurance proof from the 30th day after its date.
- **A car without its vehicle record** (a factory order, a purchase not booked) takes no point yet.
"""

import datetime as dt
import enum
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.inventory.public import get_stock_item_vehicle
from app.sales.models.contract import SalesContract
from app.sales.models.contract_registration import (
    RegistrationMode,
    RegistrationPlateKind,
    RegistrationPointCode,
    RegistrationPointState,
    SalesContractRegistrationPoint,
)
from app.sales.services.contract_registration import (
    Points,
    is_open,
    is_optional,
    listed_codes,
    mode_of,
    points_of,
    registration_of,
)
from app.sales.services.invoice_handover import swiss_today
from app.sales.services.priced_deal import vehicle_condition

INSURANCE_VALID_DAYS = 30


class RegistrationPaper(str, enum.Enum):
    """The paper a registration starts with, by the car (H-7)."""

    CANCELLED_REGISTRATION = "cancelled_registration"  # annullierter Fahrzeugausweis
    INSPECTION_REPORT = "inspection_report"  # Prüfungsbericht 13.20 A


@dataclass(frozen=True)
class PointView:
    """One point of the list as it stands; an unsaved one is open, at version 0."""

    code: RegistrationPointCode
    state: RegistrationPointState
    optional: bool
    date: dt.date | None
    insurer: str | None
    plate_kind: RegistrationPlateKind | None
    previous_document_received: bool
    expired: bool
    closed_at: dt.datetime | None
    closed_by_label: str | None
    version: int


@dataclass(frozen=True)
class RegistrationView:
    contract_id: uuid.UUID
    mode: RegistrationMode
    keeper_contact_id: uuid.UUID | None
    keeper_label: str | None
    remark: str | None
    vehicle_known: bool
    paper: RegistrationPaper | None
    points: list[PointView]
    open: bool
    version: int
    updated_at: dt.datetime | None


def vehicle_is_known(db: Session, contract: SalesContract) -> bool:
    """Whether the sold car has its vehicle record (H-10)."""

    if contract.stock_item_id is None:
        return False
    try:
        vehicle = get_stock_item_vehicle(db, tenant_id=contract.tenant_id, stock_item_id=contract.stock_item_id)
    except NotFoundError:
        return False
    return vehicle["vehicleId"] is not None


def paper_of(contract: SalesContract) -> RegistrationPaper | None:
    """A demonstrator and a Tageszulassung were registered once, so their paper is the annulled
    Fahrzeugausweis, as a used car's."""

    condition = vehicle_condition(contract)
    if condition is None:
        return None
    return RegistrationPaper.INSPECTION_REPORT if condition == "new" else RegistrationPaper.CANCELLED_REGISTRATION


def _expired(row: SalesContractRegistrationPoint, today: dt.date) -> bool:
    return (
        row.code is RegistrationPointCode.INSURANCE
        and row.state is not RegistrationPointState.NOT_APPLICABLE
        and row.point_date is not None
        and (today - row.point_date).days >= INSURANCE_VALID_DAYS
    )


def registration_view(db: Session, contract: SalesContract) -> RegistrationView:
    registration, points, today = registration_of(db, contract), points_of(db, contract), swiss_today()
    mode = mode_of(registration)
    return RegistrationView(
        contract_id=contract.id,
        mode=mode,
        keeper_contact_id=registration.keeper_contact_id if registration else None,
        keeper_label=registration.keeper_label if registration else None,
        remark=registration.remark if registration else None,
        vehicle_known=vehicle_is_known(db, contract),
        paper=paper_of(contract),
        points=_point_views(listed_codes(contract, mode=mode, points=points), mode, points, today),
        open=is_open(contract, mode, points),
        version=registration.version if registration else 0,
        updated_at=registration.updated_at if registration else None,
    )


def _point_views(
    codes: Sequence[RegistrationPointCode], mode: RegistrationMode, points: Points, today: dt.date
) -> list[PointView]:
    views = []
    for code in codes:
        row = points.get(code)
        views.append(
            PointView(
                code=code,
                state=row.state if row else RegistrationPointState.OPEN,
                optional=is_optional(code, mode),
                date=row.point_date if row else None,
                insurer=row.insurer if row else None,
                plate_kind=row.plate_kind if row else None,
                previous_document_received=row.previous_document_received if row else False,
                expired=_expired(row, today) if row else False,
                closed_at=row.closed_at if row else None,
                closed_by_label=row.closed_by_label if row else None,
                version=row.version if row else 0,
            )
        )
    return views
