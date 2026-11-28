"""What another context's nightly reconciliation checks against planning's
bookings (rule 10; ADR-107; ADR-221 T6), built here so the mapped `Booking`
class never leaves planning (ADR-162). KAN-812: Aftersales holds booking ids
— an order's drop-off and pick-up slots, its projection of the order's
bookings, its release decisions — and asks:

- `booking_reference_check` — the id names a booking (an orphan otherwise);
- `booking_starts_elsewhere` — an EXISTS: the booking is booked (not
  released) and starts at another instant than the caller's time
  (decision 12: the order's time and its slot are one fact).

Builders only: each reads nothing itself — the reconciliation run executes
it. Each EXISTS correlates to `correlate` when it is given.
"""

from collections.abc import Callable
from typing import Any

from sqlalchemy import ColumnElement, Exists, select
from sqlalchemy.orm import DeclarativeBase, InstrumentedAttribute

from app.core.reconciliation import ReferenceCheck
from app.planning.models.booking import Booking, BookingStatus

_Column = ColumnElement[Any] | InstrumentedAttribute[Any]


def booking_reference_check(
    *,
    label: str,
    source_model: type[DeclarativeBase],
    source_row_id_column: InstrumentedAttribute[Any],
    source_fk_column: InstrumentedAttribute[Any],
    nullable: bool = False,
    source_where: Callable[[], ColumnElement[bool]] | None = None,
) -> ReferenceCheck:
    """`source_fk_column` names a `planning_booking` row."""

    return ReferenceCheck(
        label=label,
        source_model=source_model,
        source_row_id_column=source_row_id_column,
        source_fk_column=source_fk_column,
        target_model=Booking,
        target_id_column=Booking.id,
        nullable=nullable,
        source_where=source_where,
    )


def booking_starts_elsewhere(
    booking_id: _Column, at: _Column, *, correlate: type[DeclarativeBase] | None = None
) -> Exists:
    """The booking `booking_id` names is booked and starts at another instant than `at`."""

    query = select(Booking.id).where(
        Booking.id == booking_id, Booking.status == BookingStatus.BOOKED, Booking.starts_at.is_distinct_from(at)
    )
    return (query.correlate(correlate) if correlate is not None else query).exists()
