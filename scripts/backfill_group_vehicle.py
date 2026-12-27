"""Fill Vehicle's projection of the cars each dealer group knows (KAN-1339, ADR-043 as amended).

The list «Fahrzeuge» shows only the cars the caller's dealer group has dealt with. Facts add them as
they happen; `app/group_vehicle_fill.py` (which says what it reads and why it may run twice) adds the
cars from before that. NOBODY HAS TO RUN THIS: where a worker runs, its daily job
`vehicle.group_vehicles.fill` does the same on its first poll after the deploy, and staging runs
this script at every start (`scripts/staging_start.py`). Until the first run ends the list also
reads Vehicle's own rows of the caller's group.

DRY RUN by default: the real fill runs in one transaction that is rolled back, so the report says
what --commit adds. Publishes no events. Re-runnable: a second --commit run adds nothing.

Exit status: 0 on --commit, or on a dry run with nothing to add; 1 when a dry run would add.

    DMS_DATABASE_URL=... python scripts/backfill_group_vehicle.py            # dry run
    DMS_DATABASE_URL=... python scripts/backfill_group_vehicle.py --commit   # writes
"""

import argparse
import sys
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.group_vehicle_fill import GroupVehicleFillReport, fill_group_vehicles


def backfill(*, commit: bool, session_factory: Callable[[], Session] = SessionLocal) -> GroupVehicleFillReport:
    with session_factory() as db:
        report = fill_group_vehicles(db, commit=commit)
        if not commit:
            db.rollback()
        return report


def render(report: GroupVehicleFillReport, *, committed: bool) -> str:
    mode = "COMMITTED" if committed else "DRY RUN - nothing written"
    return "\n".join(
        [
            f"KAN-1339 the cars each dealer group knows - fill ({mode})",
            *(f"  {name}: {count}" for name, count in report.added.items()),
            f"cars {'added' if committed else 'to add'} to a group's list: {report.total}",
            f"cars whose list values {'were' if committed else 'would be'} worked out again: {report.refreshed}",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--commit", action="store_true", help="Actually write. Omit for a dry run (default).")
    args = parser.parse_args(argv)
    report = backfill(commit=args.commit)
    print(render(report, committed=args.commit))
    return 1 if report.total and not args.commit else 0


if __name__ == "__main__":
    sys.exit(main())
