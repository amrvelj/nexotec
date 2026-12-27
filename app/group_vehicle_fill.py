"""Composition root for the fill of the cars a dealer group knows (KAN-1339, ADR-043 as amended; the
pattern of `app/planning_vehicle_merge.py`).

The list «Fahrzeuge» shows only the cars the caller's group has dealt with, from Vehicle's own table
(`app/vehicle/services/group_vehicle.py`), which the other contexts' facts feed. Vehicle sits below
those contexts and asks them nothing (ADR-131). This module, which may import every `public`, asks
each which vehicle records its rows name (ids only), and hands them to Vehicle: the cars from before
the consumers existed, and any a fact failed to deliver.

It runs without anyone's hand:

- the worker's daily job `vehicle.group_vehicles.fill` (`app/daily_job_registry.py`): a job of a new
  name runs on the first poll after the deploy, then every day after reconciliation;
- staging, which runs no worker: `scripts/backfill_group_vehicle.py --commit`, at every start
  (`scripts/staging_start.py`);
- by hand, with a dry run: the same script.

It only adds rows, and moves the rows of a record merged since; so it may run at any time, beside
the consumers, and twice. The first run that ends is recorded; until then the list also reads
Vehicle's own rows of the caller's group.

Last it works out again the rows whose values the list may no longer read (KAN-1112, ADR-NEW-1112): a
plate that started or ended at midnight, a renamed brand, a row nobody has worked out yet. The list is
right without it, for all but the renamed brand's place in the order: it works such a car out live.
"""

import dataclasses
import logging
import uuid
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.aftersales.public import vehicles_named_by_service_orders
from app.contact.public import vehicles_named_by_vehicle_parties
from app.inventory.public import vehicles_named_by_stock_items
from app.sales.public import vehicles_named_by_contracts, vehicles_named_by_offers
from app.valuation.public import vehicles_named_by_valuations
from app.vehicle.public import (
    group_vehicle_fill_recorded,
    note_vehicles_known_to_betriebe,
    note_vehicles_known_to_groups,
    note_vehicles_vehicle_holds,
    record_group_vehicle_fill,
    refresh_stale_list_rows,
)

logger = logging.getLogger(__name__)

# (row, its Betrieb or dealer group, the vehicle record it names), a page by row id
Reader = Callable[..., list[tuple[uuid.UUID, uuid.UUID, uuid.UUID]]]

_PAGE = 1000

# What each owner calls its rows, and its reader. Contact's rows name the dealer group itself.
OF_BETRIEBE: tuple[tuple[str, Reader], ...] = (
    ("stock items", vehicles_named_by_stock_items),
    ("workshop orders", vehicles_named_by_service_orders),
    ("valuations", vehicles_named_by_valuations),
    ("offers", vehicles_named_by_offers),
    ("contracts", vehicles_named_by_contracts),
)
OF_GROUPS: tuple[tuple[str, Reader], ...] = (("contacts' vehicle links", vehicles_named_by_vehicle_parties),)


@dataclasses.dataclass(frozen=True)
class GroupVehicleFillReport:
    # What added how many cars to a group: "vehicle's own rows", "stock items", ...
    added: dict[str, int]
    first: bool
    # Cars whose list values were worked out again (KAN-1112).
    refreshed: int = 0

    @property
    def total(self) -> int:
        return sum(self.added.values())


def fill_group_vehicles(db: Session, *, commit: bool = True) -> GroupVehicleFillReport:
    """Adds every car a group's rows name that its list does not hold. Each page commits on its own
    (`commit=False`: one transaction, for the dry run, which the caller rolls back)."""

    def step() -> None:
        if commit:
            db.commit()
        else:
            db.flush()

    first = not group_vehicle_fill_recorded(db)
    added = {"vehicle's own rows": note_vehicles_vehicle_holds(db)}
    step()
    for sources, note in ((OF_BETRIEBE, note_vehicles_known_to_betriebe), (OF_GROUPS, note_vehicles_known_to_groups)):
        for name, read in sources:
            added[name] = 0
            after: uuid.UUID | None = None
            while page := read(db, after=after, limit=_PAGE):
                added[name] += note(db, [(owner_id, vehicle_id) for _row_id, owner_id, vehicle_id in page])
                step()
                after = page[-1][0]
    record_group_vehicle_fill(db, rows_added=sum(added.values()))
    step()
    return GroupVehicleFillReport(added=added, first=first, refreshed=refresh_stale_list_rows(db, step=step))


def run_daily_group_vehicle_fill(db: Session) -> None:
    """The daily-job adapter (`vehicle.group_vehicles.fill`). After the first run a car it adds is one
    no fact has brought yet: a warning, since a fact of the last seconds counts too (the nightly
    checks in `app/vehicle/reconciliation.py` report the ones an hour old)."""

    report = fill_group_vehicles(db)
    per_source = ", ".join(f"{name}: {count}" for name, count in report.added.items() if count) or "none"
    if report.total and not report.first:
        logger.warning(
            "vehicle.group_vehicles.fill: %d car(s) no fact had brought yet to their dealer group's list (%s); "
            "list values of %d car(s) worked out again",
            report.total, per_source, report.refreshed,
        )
    else:
        logger.info(
            "vehicle.group_vehicles.fill: %d car(s) added (%s); list values of %d car(s) worked out again",
            report.total, per_source, report.refreshed,
        )
