"""Give a used valuation that names no contact the buyer of the signed
contract carrying it (KAN-928).

Anto, 2026-12-03: «if a valuation is tied to a contract then we have a
contact behind it — we should map once it's here». Since KAN-928 PR-1b the
signing hands the buyer over (`app.valuation.services.contract_carry.
take_buyer_as_contact`, called from `record_contract_carry_signed`). A
contract signed before that deploy did not, so its walk-in valuation still
names nobody. This script gives each such valuation its buyer:

- the valuations naming no contact that a signed contract carries are read
  from valuation's own rows (`valuation_contract_carry`, state `signed`);
- those contracts' buyers are read from Sales through
  `app.sales.public.trade_in_valuation_carries` (plain data), on a session
  of its own that ends before any row is written (ADR-047);
- one buyer across the valuation's signed contracts → it is taken through
  the same `take_buyer_as_contact` the signing calls (audited
  `valuation_contact_from_contract`);
- several signed contracts with different buyers → AMBIGUOUS, left for a
  person (one valuation may back several contracts, Anto 2026-09-29);
- no buyer in Sales for its signed contracts → NO BUYER, left (a signed
  contract always has one, so this is a finding for Sales' nightly check).

A valuation that names a contact is never touched (KAN-929 Q1).

MANDATORY DRY RUN. The default writes nothing: the real path runs in one
transaction that is rolled back, and any commit on the way is refused.
Re-run with --commit after reading it. Re-runnable: a second --commit run
writes nothing.

Exit status: 0 when nothing is ambiguous or without a buyer (dry run: and
nothing needed writing), 1 otherwise.

Usage:
    DMS_DATABASE_URL=... python scripts/backfill_valuation_contact_from_signed_contract.py           # dry run
    DMS_DATABASE_URL=... python scripts/backfill_valuation_contact_from_signed_contract.py --commit  # writes
"""

import argparse
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.own_session import own_bind
from app.db import SessionLocal
from app.sales.public import ContractValuationCarry, trade_in_valuation_carries
from app.valuation.models.contract_carry import ContractCarryState, ValuationContractCarry
from app.valuation.models.valuation import Valuation
from app.valuation.services.contract_carry import take_buyer_as_contact


@dataclass
class Report:
    taken: list[tuple[uuid.UUID, uuid.UUID, str]] = field(default_factory=list)  # (valuation, contact, contract)
    ambiguous: list[tuple[uuid.UUID, list[str]]] = field(default_factory=list)  # (valuation, contract numbers)
    no_buyer: list[uuid.UUID] = field(default_factory=list)


class _CommitRefused(RuntimeError):
    pass


def _contactless_signed(db: Session) -> dict[uuid.UUID, tuple[uuid.UUID, set[uuid.UUID]]]:
    """valuation id → (its tenant, the contracts signed on it), for every
    valuation naming no contact that a signed contract carries."""

    rows = db.execute(
        select(Valuation.id, Valuation.tenant_id, ValuationContractCarry.contract_id)
        .join(ValuationContractCarry, ValuationContractCarry.valuation_id == Valuation.id)
        .where(Valuation.contact_id.is_(None), ValuationContractCarry.state == ContractCarryState.SIGNED)
    ).all()
    found: dict[uuid.UUID, tuple[uuid.UUID, set[uuid.UUID]]] = {}
    for valuation_id, tenant_id, contract_id in rows:
        found.setdefault(valuation_id, (tenant_id, set()))[1].add(contract_id)
    return found


def _read_sales(session_factory: Callable[[], Session], contract_ids: set[uuid.UUID]) -> dict[uuid.UUID, ContractValuationCarry]:
    if not contract_ids:
        return {}
    with session_factory() as sales_db:
        return {c.contract_id: c for c in trade_in_valuation_carries(sales_db, contract_ids=contract_ids)}


def backfill(db: Session, *, commit: bool, session_factory: Callable[[], Session] | None = None) -> Report:
    """`db` writes valuation's rows; Sales is read on a session from
    `session_factory` (default: a session on `db`'s engine)."""

    report = Report()
    factory = session_factory or sessionmaker(bind=own_bind(db), autoflush=False, expire_on_commit=False)

    def refuse(session: Session) -> None:
        if session.in_nested_transaction():
            return
        raise _CommitRefused("the dry run writes nothing: a commit was attempted")

    if not commit:
        event.listen(db, "before_commit", refuse)
    try:
        found = _contactless_signed(db)
        contracts = _read_sales(factory, {c for _tenant, ids in found.values() for c in ids})
        for valuation_id, (tenant_id, contract_ids) in sorted(found.items()):
            signed = sorted(
                (
                    c
                    for c in (contracts.get(contract_id) for contract_id in contract_ids)
                    if c is not None
                    and c.carry == "signed"
                    and c.valuation_id == valuation_id
                    and c.tenant_id == tenant_id
                    and c.contact_id is not None
                ),
                key=lambda c: (c.signed_at, c.contract_number),
            )
            buyers = {c.contact_id for c in signed}
            if not buyers:
                report.no_buyer.append(valuation_id)
                continue
            if len(buyers) > 1:
                report.ambiguous.append((valuation_id, [c.contract_number for c in signed]))
                continue
            first = signed[0]
            assert first.contact_id is not None
            if take_buyer_as_contact(
                db, tenant_id=tenant_id, valuation_id=valuation_id, contact_id=first.contact_id,
                contact_label=first.contact_label, contract_label=first.contract_number, actor_id=None,
            ):
                report.taken.append((valuation_id, first.contact_id, first.contract_number))
        db.flush()
        if commit:
            db.commit()
        else:
            db.rollback()
    finally:
        if not commit:
            event.remove(db, "before_commit", refuse)
    return report


def render(report: Report, *, committed: bool) -> str:
    mode = "COMMITTED" if committed else "DRY RUN — nothing written"
    lines = [f"KAN-928 valuation contact from its signed contract ({mode})", "", f"taken: {len(report.taken)}"]
    lines += [f"  valuation {v} ← contact {c} (contract {n})" for v, c, n in report.taken]
    lines += ["", f"AMBIGUOUS (signed contracts with different buyers — for a person): {len(report.ambiguous)}"]
    lines += [f"  valuation {v}: contracts {', '.join(numbers)}" for v, numbers in report.ambiguous]
    lines += ["", f"NO BUYER (no signed contract in Sales names a buyer): {len(report.no_buyer)}"]
    lines += [f"  valuation {v}" for v in report.no_buyer]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--commit", action="store_true", help="Actually write. Omit for a dry run (default) — read the report first."
    )
    args = parser.parse_args(argv)
    db = SessionLocal()
    try:
        report = backfill(db, commit=args.commit, session_factory=SessionLocal)
    finally:
        db.close()
    print(render(report, committed=args.commit))
    if args.commit:
        return 1 if report.ambiguous or report.no_buyer else 0
    return 1 if report.taken or report.ambiguous or report.no_buyer else 0


if __name__ == "__main__":
    sys.exit(main())
