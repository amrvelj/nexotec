"""State worktime's facts again: every person's working patterns, the fixed breaks and the absences
(KAN-1874; ADR-522 (4)).

The planner keeps its own copy of them, fed by `worktime.pattern.changed`,
`worktime.break.changed` and `worktime.absence.*`. What was entered before planning
listened never arrived there, and a copy somebody damaged stays wrong until its
record is written again. This script has worktime state each record as it is now, at
the version it has; it writes worktime's outbox only. A consumer that already holds
that version writes the same again, one that holds a newer one leaves it (rule 6), and
nobody is notified: an absence stated again is no news.

Of the absences those are stated that ended at most 31 days ago or are still to come,
whatever their state. A break removed before planning listened is not stated: planning
never had it.

MANDATORY DRY RUN. The default writes nothing: each business's facts are added in a
transaction that is rolled back, during which a commit is refused, and the report
lists what a real run would state. Re-run with --commit after reading it
(`.claude/rules/migrations-scripts.md`).

One transaction per business, so its people wait for the run only briefly. Re-runnable:
a second --commit run, also after one that stopped half way, states the same again.

Run it once after the deploy that brings KAN-1874, once the new worker runs.

Exit status: 0 when it ran (the report is the result); 2 when --dealership names a
business without any working time.

Usage:
    DMS_DATABASE_URL=... python scripts/restate_worktime_facts.py                       # dry run
    DMS_DATABASE_URL=... python scripts/restate_worktime_facts.py --dealership <uuid>   # one business
    DMS_DATABASE_URL=... python scripts/restate_worktime_facts.py --commit              # writes
"""

import argparse
import sys
import uuid
from collections.abc import Callable, Sequence

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.correlation import correlation_scope
from app.db import SessionLocal
from app.worktime.services.restating import RestatedFacts, dealerships_with_working_time, restate_facts


def _refuse_commit(session: Session) -> None:
    raise RuntimeError("dry run: a commit was attempted — refused, nothing is written")


def run(db: Session, *, dealership_ids: Sequence[uuid.UUID], commit: bool) -> tuple[uuid.UUID, list[RestatedFacts]]:
    """The run's correlation id, which every fact it states carries, and what was (or would be) stated."""

    if not commit:
        event.listen(db, "before_commit", _refuse_commit)
    restated: list[RestatedFacts] = []
    try:
        with correlation_scope() as correlation_id:
            for dealership_id in dealership_ids:
                restated.append(restate_facts(db, dealership_id=dealership_id))
                if commit:
                    db.commit()
                else:
                    db.rollback()
    finally:
        if not commit:
            event.remove(db, "before_commit", _refuse_commit)
    return correlation_id, restated


def render(correlation_id: uuid.UUID, restated: Sequence[RestatedFacts], *, committed: bool) -> str:
    mode = "COMMITTED" if committed else "DRY RUN — nothing written"
    return "\n".join(
        [
            f"KAN-1874 restate worktime's facts ({mode})",
            f"correlation id: {correlation_id}",
            "",
            f"businesses: {len(restated)}",
            *(
                f"  {facts.dealership_id} — people: {facts.patterns}, breaks: {facts.breaks}, absences: {facts.absences}"
                for facts in restated
            ),
        ]
    )


def main(argv: list[str] | None = None, *, session_factory: Callable[[], Session] = SessionLocal) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dealership", type=uuid.UUID, help="one business only")
    parser.add_argument(
        "--commit", action="store_true", help="Actually write. Omit for a dry run (default) — read the report first."
    )
    args = parser.parse_args(argv)

    db = session_factory()
    try:
        dealership_ids = dealerships_with_working_time(db)
        if args.dealership is not None:
            if args.dealership not in dealership_ids:
                print(f"KAN-1874: business {args.dealership} has no working time to state")
                return 2
            dealership_ids = [args.dealership]
        correlation_id, restated = run(db, dealership_ids=dealership_ids, commit=args.commit)
    finally:
        db.close()

    print(render(correlation_id, restated, committed=args.commit))
    return 0


if __name__ == "__main__":
    sys.exit(main())
