"""Give the record of every car bought before KAN-949 what Vehicle's consumer of
the purchase gives a car bought since (KAN-1089).

Since KAN-949 Vehicle's consumer `vehicle.record_on_stock_purchase` learns from
Stock's `inventory.pipeline_vehicle.vin_assigned` the item's configuration and
mileage: it links the configuration to the record, fills the record's catalogue
variant (make, model, trim) and first registration where it has none, and records
the mileage as a `stock_purchase` reading. A fact published before carries no
`configurationId` nor `odometerKm`, so the record of a car bought before stayed
empty — no make or model, no configuration, no mileage, no first registration on
its Vehicle 360.

Vehicle never calls Stock (ADR-131), so this script composes the two: it reads
every promoted stock item that names a configuration or a mileage through
`app.inventory.public.list_promoted_stock_items` (plain data, on a session of its
own, closed before anything is written) and hands each to
`app.vehicle.public.backfill_from_stock_purchase` — the consumer's own write
(set-if-empty, audited, `vehicle.vehicle_mdm.summary_changed` and
`configuration.updated` published as the consumer publishes them), with the
backfill's two rules: no reading for a record that already holds a
`stock_purchase` one, and the reading dated the day the car came into stock,
judged against the reading the car had that day. Items are applied in the order
they came into stock, as the facts were. Only Vehicle is written (ADR-047).

Seeded from Stock's current state, not by replaying the outbox: the item names
its configuration and mileage now, and the outbox may no longer hold the fact.
A car whose configuration or mileage changed in Stock after the purchase gets
today's values — the same the consumer would read from a fact published today.

MANDATORY DRY RUN. The default writes nothing: the real write runs in one
transaction that is rolled back (and any commit on the way is refused), so the
report says what --commit writes. Each item runs in a savepoint: one that fails
is rolled back alone and listed. Re-runnable: a second --commit run writes
nothing.

Run it once per environment after the deploy, once the worker runs KAN-949's
consumer (README «One-time backfills after a deploy»). --commit refuses to write
while any `vin_assigned` fact is not yet applied by that consumer: such a fact
would give its record a second purchase reading (drain the outbox first).

Exit status: 0 on --commit with no failure, or on a dry run with nothing to
write; 1 otherwise.

Usage:
    DMS_DATABASE_URL=... python scripts/backfill_vehicle_record_from_stock_purchase.py           # dry run
    DMS_DATABASE_URL=... python scripts/backfill_vehicle_record_from_stock_purchase.py --commit  # writes
"""

import argparse
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.inventory.public import PromotedStockItem, list_promoted_stock_items
from app.vehicle.public import backfill_from_stock_purchase, count_unapplied_stock_purchase_facts

_PAGE = 500


@dataclass
class Report:
    items_read: int = 0
    records_changed: int = 0
    configurations_linked: int = 0
    records_filled: int = 0
    readings_recorded: int = 0
    no_record: int = 0
    unapplied_facts: int = 0
    failed: list[tuple[uuid.UUID, str]] = field(default_factory=list)


def _read_all_items(session_factory: Callable[[], Session]) -> list[PromotedStockItem]:
    items: list[PromotedStockItem] = []
    after: uuid.UUID | None = None
    with session_factory() as inventory_db:
        while True:
            page = list_promoted_stock_items(inventory_db, after=after, limit=_PAGE)
            if not page:
                break
            items.extend(page)
            after = page[-1].stock_item_id
    # The order the facts were published in: an earlier stay's configuration fills first.
    return sorted(items, key=lambda item: (item.in_stock_at, item.stock_item_id))


def _refuse_commit(session: Session) -> None:
    if session.in_nested_transaction():
        return  # an item's savepoint released (SQLAlchemy signals it as a commit), not the transaction's
    raise RuntimeError("dry run: a commit was attempted — refused, nothing is written")


def backfill(*, commit: bool, session_factory: Callable[[], Session] = SessionLocal) -> Report:
    report = Report()
    # Items first, then the count: every listed item's fact is then either applied
    # (its reading visible to the write) or counted. Counted first, a purchase booked
    # between the two would be listed with a fact nobody counted.
    items = _read_all_items(session_factory)
    with session_factory() as probe:
        report.unapplied_facts = count_unapplied_stock_purchase_facts(probe)
    if commit and report.unapplied_facts:
        # A fact still in flight would give its record a second reading once the
        # consumer applies it: drain the outbox first (README), then run again.
        return report

    db = session_factory()
    if not commit:
        event.listen(db, "before_commit", _refuse_commit)
    try:
        for item in items:
            report.items_read += 1
            try:
                with db.begin_nested():
                    learned = backfill_from_stock_purchase(
                        db,
                        tenant_id=item.tenant_id,
                        vehicle_id=item.vehicle_id,
                        configuration_id=item.configuration_id,
                        odometer_km=item.odometer_km,
                        occurred_at=item.in_stock_at,
                    )
            except Exception as error:  # noqa: BLE001 — one item's failure is listed, the others go on
                report.failed.append((item.stock_item_id, f"{type(error).__name__}: {error}"))
                continue
            if not learned.vehicle_found:
                report.no_record += 1
            report.records_changed += int(learned.changed)
            report.configurations_linked += int(learned.configuration_linked)
            report.records_filled += int(learned.record_filled)
            report.readings_recorded += int(learned.reading_recorded)
        if commit:
            db.commit()
        else:
            db.rollback()
    finally:
        if not commit:
            event.remove(db, "before_commit", _refuse_commit)
        db.close()
    return report


def render(report: Report, *, committed: bool) -> str:
    mode = "COMMITTED" if committed else "DRY RUN — nothing written"
    verb = "" if committed else " (would be)"
    lines = [
        f"KAN-1089 vehicle records of cars bought before KAN-949 — backfill ({mode})",
        "",
        f"promoted stock items read: {report.items_read}",
        f"items that changed their record{verb}: {report.records_changed}",
        f"  configurations linked{verb}: {report.configurations_linked}",
        f"  records given variant / first registration{verb}: {report.records_filled}",
        f"  stock-purchase readings recorded{verb}: {report.readings_recorded}",
        f"items naming no vehicle record: {report.no_record}",
        f"items that failed (rolled back alone): {len(report.failed)}",
    ]
    if report.unapplied_facts:
        lines.insert(
            2,
            f"{report.unapplied_facts} vin_assigned fact(s) not yet applied by vehicle.record_on_stock_purchase: "
            "--commit writes nothing until the worker or the outbox drain has applied them",
        )
    lines.extend(f"  {stock_item_id}: {reason}" for stock_item_id, reason in report.failed)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--commit", action="store_true", help="Actually write. Omit for a dry run (default) — read the report first."
    )
    args = parser.parse_args(argv)
    report = backfill(commit=args.commit)
    refused = args.commit and bool(report.unapplied_facts)
    print(render(report, committed=args.commit and not refused))
    if report.failed or (args.commit and report.unapplied_facts):
        return 1
    if args.commit:
        return 0
    return 1 if report.records_changed else 0


if __name__ == "__main__":
    sys.exit(main())
