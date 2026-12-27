"""The car's mileage now, as an order shows it (KAN-1653, ADR-NEW-1653).

The readings are Vehicle's (FR-V-07: the latest by reading date, then the one recorded last). An
arrival or a departure becomes one of them through the stay's fact, which the worker delivers a
moment later. Until then the order's own stay knows the newer reading, so the page right after
«Fahrzeug ist da» showed the mileage of before.

`mileage_now` takes the newer of the two by Vehicle's own order: the stay's reading as it will be
recorded (its Swiss day) against Vehicle's latest. A reading Vehicle has from this very stay is never
the newer one: the arrival's may be delivered after the car has left. It asks Vehicle once, as before
(rule 11), and stores nothing: Vehicle stays the one owner of the readings (rule 1).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence

from sqlalchemy.orm import Session

from app.aftersales.models.service_stay import ServiceStay
from app.core.relative_dates import session_zone
from app.vehicle.public import latest_odometer_reading


def _own_reading(stay: ServiceStay) -> tuple[int, dt.datetime]:
    """The stay's last mileage and when it was read: at its departure, else at its arrival. A
    cancelled order's car leaves without one (`departure.py`)."""

    if stay.departure_mileage is not None and stay.departed_at is not None:
        return stay.departure_mileage, stay.departed_at
    return stay.arrival_mileage, stay.arrived_at


def mileage_now(db: Session, *, vehicle_id: uuid.UUID | None, stays: Sequence[ServiceStay]) -> int | None:
    """`vehicle_id`: the car's record, None before its VIN (then only the stay knows a mileage).
    `stays`: the order's, latest arrival last; one of another car is left out (an order told apart
    by «VIN korrigieren»)."""

    vehicles = latest_odometer_reading(db, vehicle_id) if vehicle_id is not None else None
    stay = next((s for s in reversed(stays) if s.vehicle_id == vehicle_id), None)
    if stay is None:
        return vehicles.value if vehicles is not None else None
    own, read_at = _own_reading(stay)
    if vehicles is None or vehicles.service_stay_id == stay.id:
        return own
    own_place = (read_at.astimezone(session_zone()).date(), read_at)
    return vehicles.value if (vehicles.reading_date, vehicles.recorded_at) >= own_place else own
