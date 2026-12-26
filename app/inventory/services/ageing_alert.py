"""KAN-926 (PRD-Stock FR-I-14; Anto, 2026-12-11): the nightly ageing alert.

A car in stock, not reserved, that has reached one of its Betrieb's ageing thresholds (30, 60
and 90 days unless it set its own) states
`inventory.stock_item.ageing_threshold_crossed`, once per threshold; platform's
consumer tells the Betrieb's managers (ADR-172: Stock never calls `notify`).
The days are the Standtage every screen shows (`compute_days_in_stock`). The
grid's green, amber and red (0–60, 61–120, 121+) is the other, fixed reading of
the same number and is not touched here.

**Once per threshold** (ADR-440): `stock_item.ageing_checked_days` holds the
Standtage at the car's last check, so a threshold is crossed when it lies
above that and not above today's. Days, not «the last threshold told»: a Betrieb
that changes its thresholds is not told again about days already behind a car,
and a night the worker missed is caught up by the next one. Several thresholds
crossed at once are one fact, naming the highest.

- A car the check has never seen starts at zero, so one booked with an old
  purchase date is told the highest threshold it is already past. The
  migration stamped the cars in stock when this shipped.
- Fewer days than last time (a purchase stornoed and booked again under a later
  date) restamp the car: what it then reaches, it reaches anew. A booking repeated
  under the same date tells nothing twice.
- A reserved car is left out (KAN-1671): it needs no nudge to sell it. It
  is not stamped either, so the first check after its reservation ends tells the
  highest threshold it reached meanwhile, once (counted from zero if no check
  saw it before the reservation). Only fewer days restamp it, as above: a
  reserved car may be stornoed, and the old purchase's days would silence the new one's.
- A Betrieb that is not told (`platform.public.get_ageing_alert_thresholds`)
  still has its unreserved cars stamped, so its activation does not announce its whole
  stock in one night.
"""

import dataclasses
import uuid

from sqlalchemy import bindparam, select, update
from sqlalchemy.orm import Session

from app.core.outbox import publish
from app.inventory.models.stock_item import ReservationState, StockItem
from app.inventory.services.stock_item import compute_days_in_stock
from app.inventory.services.stock_item_events import stock_item_event
from app.platform.public import get_ageing_alert_thresholds

AGEING_THRESHOLD_CROSSED_EVENT = "inventory.stock_item.ageing_threshold_crossed"
_BATCH = 500


@dataclasses.dataclass
class AgeingAlertResult:
    """What one run did: the cars in stock it checked, those it stated a crossed
    threshold for, and the reserved ones it left out (not among the checked)."""

    checked: int = 0
    stated: int = 0
    reserved: int = 0


def state_crossed_thresholds(db: Session) -> AgeingAlertResult:
    """Checks every unreserved car in stock, in id order, one commit per batch: a car's
    fact and its stamp commit together (rule 4), so a run that breaks off is
    taken up where it stopped and tells nothing twice. Each batch is read FOR
    NO KEY UPDATE SKIP LOCKED: a car another writer holds is left for the next
    night, which still finds the threshold crossed. Reserved cars are read too,
    not filtered in SQL: a purchase booked anew under a later date lowers their
    stamp, and the run counts them."""

    result = AgeingAlertResult()
    last_id: uuid.UUID | None = None
    while True:
        stmt = (
            select(StockItem)
            .where(StockItem.in_stock_at.is_not(None), StockItem.left_stock_at.is_(None))
            .order_by(StockItem.id)
            .limit(_BATCH)
            .with_for_update(key_share=True, skip_locked=True)
            # The row as the lock sees it, never a copy this session read before.
            .execution_options(populate_existing=True)
        )
        if last_id is not None:
            stmt = stmt.where(StockItem.id > last_id)
        batch = list(db.scalars(stmt).all())
        if not batch:
            return result
        last_id = batch[-1].id

        thresholds = get_ageing_alert_thresholds(db, {item.tenant_id for item in batch})
        stamps: list[dict[str, object]] = []
        for item in batch:
            days = compute_days_in_stock(item)
            assert days is not None  # only a car that never came on the lot has none
            if item.reservation_state == ReservationState.RESERVED:
                result.reserved += 1
                if item.ageing_checked_days is not None and days < item.ageing_checked_days:
                    stamps.append({"item_id": item.id, "days": days})
                continue
            result.checked += 1
            checked_days = item.ageing_checked_days or 0
            crossed = [t for t in thresholds.get(item.tenant_id, ()) if checked_days < t <= days]
            if crossed:
                publish(
                    db,
                    stock_item_event(
                        item,
                        AGEING_THRESHOLD_CROSSED_EVENT,
                        {"vehicleLabel": item.vehicle_label, "thresholdDays": max(crossed), "daysInStock": days},
                    ),
                )
                result.stated += 1
            if item.ageing_checked_days != days:
                stamps.append({"item_id": item.id, "days": days})
        db.flush()
        if stamps:
            # Bookkeeping, no change of the car: neither `version` nor `updated_at` moves
            # (an open car page would refuse its next save, an `updatedSince` sync fetch every car).
            table = StockItem.__table__
            db.connection().execute(
                update(table)  # type: ignore[arg-type]
                .where(table.c.id == bindparam("item_id"))
                .values(ageing_checked_days=bindparam("days"), updated_at=table.c.updated_at),
                stamps,
            )
        db.commit()
