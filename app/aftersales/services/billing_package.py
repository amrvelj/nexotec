"""What the billing package keeps beside its money (KAN-964 criterion 7; ADR-278 (4), ADR-327;
slice 1 check 54): each line's quantity in its unit, the date of the work (Anto's D1 = A) and the
car's mileage at «Rechnungsbereit». Split from `billing.py` (KAN-617's size ratchet); `billing`
builds the package with these. Also the package's shape as the event and the read carry it, and
the reads of its versions, withdrawals and invoices (moved from `billing.py` with KAN-1099, when
the merge with KAN-964 PR-3 took `billing.py` past the ratchet).
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from fractions import Fraction
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.aftersales.models.service_billing import (
    ServiceOrderBillingInvoice,
    ServiceOrderBillingPackage,
    ServiceOrderBillingWithdrawal,
)
from app.aftersales.models.service_clock import ServiceOrderClock
from app.aftersales.models.service_order import LabourTimeUnit, PositionKind, ServiceOrder, ServiceOrderPosition
from app.aftersales.models.service_stay import ServiceStay
from app.core.money import to_rappen

_QUANTITY = Decimal("0.0001")


def billed_quantity(position: ServiceOrderPosition, minutes: Decimal | None) -> tuple[Decimal | None, str | None]:
    """The line's quantity as billed and its unit: a position by time in the unit it was entered
    in (hours, or work units at its AW per hour), from the billed `minutes`; a fixed price is one
    piece; an article its quantity in its unit (the unit's name); a text has none."""

    if position.kind is PositionKind.LABOUR_FIXED:
        return Decimal(1), "piece"
    if position.kind is PositionKind.ARTICLE:
        # KAN-964 PR-4: the quantity in the article's unit, by the unit's name as the line kept it.
        return position.quantity, position.unit_label
    if position.kind is not PositionKind.LABOUR_TIME or minutes is None or position.time_unit is None:
        return None, None
    hours = Fraction(minutes) / 60
    if position.time_unit is LabourTimeUnit.WORK_UNITS and position.work_units_per_hour is not None:
        hours *= Fraction(position.work_units_per_hour)
    return (Decimal(hours.numerator) / Decimal(hours.denominator)).quantize(_QUANTITY), position.time_unit.value


def article_cost(position: ServiceOrderPosition) -> dict[str, Any]:
    """KAN-964 PR-4 (criterion 7, check 135; decisions 103, 104): what a package line keeps of its
    article and its cost — the article (id, our number, its name as the line kept them), the cost
    per unit net and the line's cost (quantity × unit cost, to the Rappen). A line without a cost
    («cost missing», section 3.3) counts 0 and says so. Labour and text: all null, not missing."""

    if position.kind is not PositionKind.ARTICLE:
        return {"articleId": None, "articleNumber": None, "articleName": None, "unitCost": None, "cost": None,
                "costMissing": False}
    assert position.quantity is not None
    unit_cost = position.unit_cost if position.unit_cost is not None else Decimal("0.0000")
    return {
        "articleId": str(position.article_id),
        "articleNumber": position.article_number,
        "articleName": position.article_label,
        "unitCost": str(unit_cost),
        "cost": str(to_rappen(Fraction(position.quantity) * Fraction(unit_cost))),
        "costMissing": position.unit_cost is None,
    }


_ZURICH = ZoneInfo("Europe/Zurich")


def work_date_of(db: Session, *, order: ServiceOrder, billed_job_ids: set[uuid.UUID],
                 positions: list[ServiceOrderPosition], now: dt.datetime) -> dt.date:
    """D1 = A (Anto, 2026-12-08): «the date of the work» is the day the work was finished — the
    latest «done» or clock end of the billed work, else the «Rechnungsbereit» day; the
    Europe/Zurich calendar day."""

    billed = billed_job_ids
    ends = [p.done_at for p in positions if p.job_id in billed and p.done_at is not None]
    if billed:
        clock_end = db.scalar(
            select(func.max(ServiceOrderClock.stopped_at)).where(
                ServiceOrderClock.service_order_id == order.id, ServiceOrderClock.job_id.in_(billed)
            )
        )
        if clock_end is not None:
            ends.append(clock_end)
    finished = max(_aware(e) for e in ends) if ends else _aware(now)
    return finished.astimezone(_ZURICH).date()


def _aware(moment: dt.datetime) -> dt.datetime:
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=dt.UTC)


def mileage_of(stays: list[ServiceStay]) -> int | None:
    """Check 54, «the car with its mileage as it was at that moment»: the order's latest reading at
    «Rechnungsbereit» — its latest stay's departure reading when the car has left, else that
    stay's arrival reading. `stays`: the order's stays, latest arrival last."""

    if not stays:
        return None
    latest = stays[-1]
    return latest.departure_mileage if latest.departure_mileage is not None else latest.arrival_mileage


def package_payload(package: ServiceOrderBillingPackage) -> dict[str, Any]:
    """The package as the event and the read carry it."""

    return {
        "packageId": str(package.id),
        # KAN-964: the version within the order (Finance's «released for billing» names it).
        "version": package.version_number,
        # KAN-964: set on `…ready_for_billing_taken_back` only (reason, when, who); null otherwise.
        "takenBack": None,
        "payer": package.payer,
        "madeAt": package.made_at.isoformat(),
        "madeBy": str(package.made_by),
        "invoiceRecipientContactId": str(package.invoice_recipient_contact_id),
        "invoiceRecipientLabel": package.invoice_recipient_label,
        "lines": package.lines,
        "vatLines": package.vat_lines,
        "net": str(package.net),
        "vat": str(package.vat),
        "total": str(package.total),
        "rounding": str(package.rounding),
        "roundedTotal": str(package.rounded_total),
        "paymentTerms": package.payment_terms.value if package.payment_terms else None,
        "paymentTermsDays": package.payment_terms_days,
        "paymentTermsSource": package.payment_terms_source.value,
        # KAN-964 criterion 7: false on a version made before; its fields below are then null.
        "contentsRecorded": package.contents_recorded,
        "workDate": package.work_date.isoformat() if package.work_date else None,
        "invoiceRecipientAddressKind": package.invoice_recipient_address_kind,
        "invoiceRecipientAddress": package.invoice_recipient_address,
        "vehicleId": str(package.vehicle_id) if package.vehicle_id else None,
        "vehicleVin": package.vehicle_vin,
        # KAN-964 D4 = A: null when the car had no current plate, or on a version made before PR-3.
        "vehiclePlate": package.vehicle_plate,
        "vehiclePlateRecorded": package.vehicle_plate_recorded,
        "vehicleMileage": package.vehicle_mileage,
    }


def packages_of(db: Session, order_id: uuid.UUID) -> list[ServiceOrderBillingPackage]:
    """Every version of the order's package, oldest first (KAN-964: earlier ones stay visible)."""

    return list(
        db.scalars(
            select(ServiceOrderBillingPackage)
            .where(ServiceOrderBillingPackage.service_order_id == order_id)
            .order_by(ServiceOrderBillingPackage.version_number)
        )
    )


def package_of(db: Session, order_id: uuid.UUID) -> ServiceOrderBillingPackage | None:
    """The latest version, or None before the first «Rechnungsbereit»."""

    versions = packages_of(db, order_id)
    return versions[-1] if versions else None


def withdrawals_of(db: Session, order_id: uuid.UUID) -> dict[uuid.UUID, ServiceOrderBillingWithdrawal]:
    """Each version taken back, by its package id (KAN-964)."""

    return {
        row.package_id: row
        for row in db.scalars(
            select(ServiceOrderBillingWithdrawal).where(ServiceOrderBillingWithdrawal.service_order_id == order_id)
        )
    }


def invoices_of(db: Session, order_id: uuid.UUID) -> dict[uuid.UUID, ServiceOrderBillingInvoice]:
    """Each version Finance issued an invoice from, by its package id (KAN-964, ADR-278 (6))."""

    return {
        row.package_id: row
        for row in db.scalars(
            select(ServiceOrderBillingInvoice).where(ServiceOrderBillingInvoice.service_order_id == order_id)
        )
    }
