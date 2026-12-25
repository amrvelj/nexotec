"""KAN-1335 (ADR-NEW-1335): each business's «Kaufvertrag» and «Lagernummer» number
ranges take over the sequence Sales and Stock numbered with before.

Contracts and stock items were numbered by counters of their own, so the
Number ranges screen showed C-000001 as the next contract number of a business
that already had C-000003. Since KAN-1335 both draw from the range.

Why a script, as the offers' was (KAN-207): a platform migration may not read
Sales' or Stock's table. It decides no number — from the first contract or
stock item on, `platform.public.allocate_number` continues after the old counter
whatever this script did (`continue_after`) — it only does the same take-over
now, so the screen and the status page show each business's true last number
before its next record, and the nightly check of a record's number against its
range finds nothing.

It reads the last counters through `sales.public` and `inventory.public` and
writes through `platform.public.continue_sequence`: the range's current value
becomes the last number, and the range is frozen, since the business has issued
numbers in it (A-RULE-3). A range that has handed out a number itself is left
alone. The business's own pattern stays, unless it could never print the next
number (`{location_code}`, which neither record can fill, or too few digits):
then the seed pattern takes its place. Each change is audited
(`number_range_continued`). It publishes no event.

Dry run by default: the real path runs in one transaction that is rolled
back, and the report says what a `--commit` run would change. Idempotent.

    python scripts/continue_contract_and_stock_number_ranges.py            # dry run
    python scripts/continue_contract_and_stock_number_ranges.py --commit   # writes
"""

import argparse
import sys
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.inventory.public import last_stock_counters
from app.platform.public import NumberRangeDocumentType, continue_sequence
from app.sales.public import last_contract_counters


@dataclass
class Report:
    # (document type, the Betrieb's dealership id, the counter its range goes on after)
    continued: list[tuple[str, uuid.UUID, int]] = field(default_factory=list)
    unchanged: int = 0


def run(db: Session, *, commit: bool) -> Report:
    report = Report()
    counters = (
        (NumberRangeDocumentType.SALES_CONTRACT, last_contract_counters(db)),
        (NumberRangeDocumentType.STOCK_NUMBER, last_stock_counters(db)),
    )
    for document_type, last_by_dealership in counters:
        for dealership_id, last in sorted(last_by_dealership.items()):
            if continue_sequence(db, dealership_id=dealership_id, document_type=document_type, after=last):
                report.continued.append((document_type.value, dealership_id, last))
            else:
                report.unchanged += 1
    if commit:
        db.commit()
    else:
        db.rollback()
    return report


def main(argv: Sequence[str] | None = None, *, session_factory: Callable[[], Session] = SessionLocal) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--commit", action="store_true", help="write the changes (default: dry run)")
    args = parser.parse_args(argv)
    db = session_factory()
    try:
        report = run(db, commit=args.commit)
    finally:
        db.close()
    mode = "written" if args.commit else "DRY RUN — would write (rolled back; pass --commit)"
    print(f"contract and stock number ranges: {mode}")
    for document_type, dealership_id, last in report.continued:
        print(f"  {dealership_id} {document_type}: goes on after {last}")
    print(f"  continued: {len(report.continued)}, unchanged: {report.unchanged}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
