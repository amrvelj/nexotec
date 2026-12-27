"""What another context sees of a valuation (KAN-123 step 2, ADR-162).

`app.valuation.public` hands out these plain values, never the mapped
`Valuation` row: with a row in hand, Sales or Stock could select, join, change
and flush valuation's table while the import-linter passes, since the import
went through `public`. Valuation is the single writer (ADR-048 as amended,
ADR-066) and tenant-private (ADR-029); the contract a remote service would offer
(ADR-015) is a value.

`ValuationSummary` carries exactly what the two readers take: Sales' trade-in
(`sales/services/trade_in.py`: the id and number, the car it names with its
first registration and km (KAN-1621), its configuration, the figure) and Stock's `valuationRef` copy
(`inventory/services/pipeline.py`: id, figure, when, source). Valuation's own
code keeps using `services/valuation.py`'s functions of the same names, which
return the rows.
"""

import dataclasses
import datetime as dt
import uuid
from decimal import Decimal
from typing import Literal, cast

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.validators import normalise_vin
from app.valuation.models.valuation import Valuation, ValuationSource
from app.valuation.services import valuation as valuation_service


@dataclasses.dataclass(frozen=True)
class ValuationSummary:
    """One valuation of one Betrieb, as another context reads it."""

    id: uuid.UUID
    tenant_id: uuid.UUID
    valuation_number: str
    vehicle_id: uuid.UUID | None
    vehicle_vin: str | None
    vehicle_make: str | None
    vehicle_model: str | None
    vehicle_trim: str | None
    vehicle_first_registration: dt.date | None
    mileage: int | None
    configuration_id: uuid.UUID | None
    configuration_label: str | None
    final_offer: Decimal
    source: ValuationSource
    created_at: dt.datetime


def summarise(row: Valuation) -> ValuationSummary:
    return ValuationSummary(
        id=row.id,
        tenant_id=row.tenant_id,
        valuation_number=row.valuation_number,
        vehicle_id=row.vehicle_id,
        vehicle_vin=row.vehicle_vin,
        vehicle_make=row.vehicle_make,
        vehicle_model=row.vehicle_model,
        vehicle_trim=row.vehicle_trim,
        vehicle_first_registration=row.vehicle_first_registration,
        mileage=row.mileage,
        configuration_id=row.configuration_id,
        configuration_label=row.configuration_label,
        final_offer=row.final_offer,
        source=row.source,
        created_at=row.created_at,
    )


def get_valuation_or_404(db: Session, tenant_id: uuid.UUID, valuation_id: uuid.UUID) -> ValuationSummary:
    """The Betrieb's valuation, or 404 — another Betrieb's reads as missing (rule 7)."""

    return summarise(valuation_service.get_valuation_or_404(db, tenant_id, valuation_id))


def list_valid_valuations_for_vehicle(
    db: Session, *, tenant_id: uuid.UUID, vehicle_id: uuid.UUID
) -> list[ValuationSummary]:
    """FR-S-08: the Betrieb's valid valuations of the vehicle-mdm record, newest first."""

    rows = valuation_service.list_valid_valuations_for_vehicle(db, tenant_id=tenant_id, vehicle_id=vehicle_id)
    return [summarise(row) for row in rows]


def list_valid_valuations_for_vin(db: Session, *, tenant_id: uuid.UUID, vin: str) -> list[ValuationSummary]:
    """FR-S-08 for a car not in the register (KAN-189): by VIN, compared normalised, newest first."""

    return [summarise(row) for row in valuation_service.list_valid_valuations_for_vin(db, tenant_id=tenant_id, vin=vin)]


CarValuationStatus = Literal["draft", "valid", "expired", "used"]


@dataclasses.dataclass(frozen=True)
class CarValuation:
    """One valuation of a car as Stock's valuations tab lists it (KAN-927 PR-2,
    PRD-Stock FR-I-16): date, actor, source, final figure and the status
    derived on read. No inputs, deductions or note — those stay valuation's."""

    id: uuid.UUID
    valuation_number: str
    created_at: dt.datetime
    created_by: uuid.UUID | None
    source: ValuationSource
    final_offer: Decimal
    status: CarValuationStatus


def list_valuations_for_car(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    vehicle_id: uuid.UUID | None,
    vin: str | None,
    configuration_id: uuid.UUID | None,
    valuation_ids: set[uuid.UUID],
) -> list[CarValuation]:
    """KAN-927 PR-2 (FR-I-16): every valuation of `tenant_id` on one car,
    newest first — whatever its status, because the tab is the car's history
    of dated opinions (ADR-048 as amended, ADR-066). A valuation is the car's
    when it names its vehicle-mdm record, its VIN (compared normalised, as
    `list_valid_valuations_for_vin`), its configuration, or is one of
    `valuation_ids` (Stock's own pointer). Another Betrieb's valuation never
    shows (ADR-029). Nothing named → an empty list."""

    matches = []
    if vehicle_id is not None:
        matches.append(Valuation.vehicle_id == vehicle_id)
    wanted_vin = normalise_vin(vin) if vin else None
    if wanted_vin:
        matches.append(func.upper(func.replace(Valuation.vehicle_vin, " ", "")) == wanted_vin)
    if configuration_id is not None:
        matches.append(Valuation.configuration_id == configuration_id)
    if valuation_ids:
        matches.append(Valuation.id.in_(valuation_ids))
    if not matches:
        return []
    rows = db.scalars(
        select(Valuation)
        .where(Valuation.tenant_id == tenant_id, or_(*matches))
        .order_by(Valuation.created_at.desc(), Valuation.id.desc())
    ).all()
    return [
        CarValuation(
            id=row.id,
            valuation_number=row.valuation_number,
            created_at=row.created_at,
            created_by=row.created_by,
            source=row.source,
            final_offer=row.final_offer,
            status=cast(CarValuationStatus, valuation_service.derive_status(row)),
        )
        for row in rows
    ]


def valuation_mileage(db: Session, *, tenant_id: uuid.UUID, valuation_id: uuid.UUID) -> int | None:
    """KAN-1265 PR 12 (Anto, 25.12.2026, ruling cc): the km a valuation of this Betrieb was made at —
    the figure a trade-in's purchase compares its take-over km with. None for a valuation it does
    not hold (ADR-029: tenant-private; another Betrieb's reads as none) or one made without a km."""

    return db.scalar(select(Valuation.mileage).where(Valuation.id == valuation_id, Valuation.tenant_id == tenant_id))


def vehicles_named_by_valuations(
    db: Session, *, after: uuid.UUID | None, limit: int
) -> list[tuple[uuid.UUID, uuid.UUID, uuid.UUID]]:
    """KAN-1339: (valuation, Betrieb, vehicle-mdm record) of every Betrieb's valuations that name
    one, valid or not, by id, a page of `limit` after `after`: for the daily fill of the cars a
    dealer group knows (`app/group_vehicle_fill.py`). Ids only, a SELECT only."""

    stmt = (
        select(Valuation.id, Valuation.tenant_id, Valuation.vehicle_id)
        .where(Valuation.vehicle_id.is_not(None))
        .order_by(Valuation.id)
        .limit(limit)
    )
    if after is not None:
        stmt = stmt.where(Valuation.id > after)
    return [(row_id, tenant_id, vehicle_id) for row_id, tenant_id, vehicle_id in db.execute(stmt) if vehicle_id]
