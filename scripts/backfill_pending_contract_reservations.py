"""Reserve the stock car of every pending contract from before KAN-1588 (ADR-420 (8)).

A contract holds its car from its creation on. One created before the deploy that ships this holds
nothing: its car is free for a second contract and on the website. This asks Stock for each, the
oldest contract first (`app/sales/services/reservation_backfill.py`). Where another contract holds
the car, or it left stock or was deleted, nothing changes and the contract is counted: its seller
chooses another car or cancels it.

MANDATORY DRY RUN. The default writes nothing and says how many contracts would ask; whether Stock
says yes is only known by asking. Re-run with --commit. Re-runnable: a later run finds only the
contracts refused before. Run it right after the switch-over: until then another seller can take a
pending contract's car. Start the new outbox worker first, so that it reads the fact this publishes.

Counts only, never a contract.

Exit status: 0 when every contract holds its car, 1 when one still needs a person.

Usage:
    DMS_DATABASE_URL=... python scripts/backfill_pending_contract_reservations.py           # dry run
    DMS_DATABASE_URL=... python scripts/backfill_pending_contract_reservations.py --commit  # writes
"""

import argparse
import sys

from app.db import SessionLocal
from app.sales.services.reservation_backfill import FAILED, REFUSALS, RESERVED, reserve_waiting, waiting


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--commit", action="store_true", help="Actually write. Omit for a dry run (default).")
    args = parser.parse_args(argv)

    if not args.commit:
        db = SessionLocal()
        try:
            count = len(waiting(db))
        finally:
            db.close()
        print(f"KAN-1588 pending contracts' reservations (DRY RUN — nothing written)\nwould ask Stock: {count}")
        return 1 if count else 0

    counts = reserve_waiting(SessionLocal)
    print("KAN-1588 pending contracts' reservations (COMMITTED)")
    for outcome in (RESERVED, *REFUSALS, FAILED):
        print(f"{outcome}: {counts[outcome]}")
    return 1 if any(counts[outcome] for outcome in (*REFUSALS, FAILED)) else 0


if __name__ == "__main__":
    sys.exit(main())
