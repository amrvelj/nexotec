"""Give every open deal on a stock car the one margin (KAN-1327, ADR-433), and every signed
contract without one its margin (KAN-1067, ADR-434).

Until KAN-1327 an offer and a contract worked out their margin from cost
figures frozen with the car: a supplier's price without its VAT, less the
fiktiver Vorsteuerabzug. The car page now shows the sale price incl. MWST minus
what was paid incl. VAT, and so does a deal from its next edit on. This script
brings the draft and sent offers and the pending contracts nobody edits to the
same figure, through the service's own write
(`deal_margin.refresh_deal_margin`: cost re-read through
`app.inventory.public`, audit row `margin_refreshed` with reason
`backfill:KAN-1327`, deal row re-projected). No price, document or version is
touched. A confirmed, invoiced or cancelled contract keeps its stored figure
(ADR-041; Anto, 24.12.2026), and so does an immutable offer version.

Until KAN-1067 a contract signed before its car was bought never got a margin
(«—»). Sales takes it from the purchase since; for a purchase Sales consumed
before, this script fills it (reason `backfill:KAN-1067`): the cost as it is
now or, once the invoice was requested, as it stood at that moment (the
Nebenkosten booked by then). Only a missing figure is filled.

Confirmed by the old code after the migration: 7d3b9e1f4a60 fixed the figure of
every contract signed before it. Render stops the old instance of a service with a
disk before the new one starts and migrates (`render.yaml`: staging, and production
as a copy of it), so there nothing is confirmed in between and the option below finds
nothing. Where an old instance did serve on after the migration, a contract it
confirmed has a figure by the old formula and no `margin_fixed_at`.
`--signed-before <when the old instance stopped>` fixes those at their signature too
(audit `margin_fixed`, reason `backfill:KAN-1067`), figure untouched. Left alone: one
the new code has already refreshed or filled — its figure is by the new formula and
follows the car's cost. So run it right after the switch-over and before the new
outbox worker starts: a purchase still queued for such a car refreshes its contract as
soon as the worker drains it.

MANDATORY DRY RUN. The default writes nothing: the real path runs in one
transaction that is rolled back. Re-run with --commit after reading it.
Rows are read FOR NO KEY UPDATE SKIP LOCKED (offers, then contracts — the
Sales lock order); a held row is left for the next run, counted as SKIPPED.
Re-runnable: a second --commit run finds nothing to change.

The report names deals, never an amount: cost and margin are private figures.

Exit status: 0 when nothing is left to change or skipped (dry run: when
nothing needed a change), 1 otherwise.

Usage:
    DMS_DATABASE_URL=... python scripts/backfill_open_deal_margins.py           # dry run
    DMS_DATABASE_URL=... python scripts/backfill_open_deal_margins.py --commit  # writes
    ... --signed-before 2026-12-28T21:14:00+00:00 [--commit]  # also the contracts of the switch-over
"""

import argparse
import datetime as dt
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import ColumnElement, event, func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.audit_model import AuditEvent
from app.core.base import utcnow
from app.db import SessionLocal
from app.sales.models.contract import SalesContract
from app.sales.models.offer import SalesOffer
from app.sales.services.deal_margin import (
    fill_missing_margin,
    open_deal_clause,
    refresh_deal_margin,
    signed_contract_clause,
)

REASON = "backfill:KAN-1327"
MISSING_REASON = "backfill:KAN-1067"


@dataclass
class Report:
    refreshed: list[tuple[str, uuid.UUID]] = field(default_factory=list)
    fixed: list[uuid.UUID] = field(default_factory=list)
    unchanged: int = 0
    skipped: dict[str, int] = field(default_factory=dict)


def _signed_without_a_figure(_model: Any) -> ColumnElement[bool]:
    return signed_contract_clause() & SalesContract.cost_basis.is_(None) & SalesContract.gross_price.is_not(None)


def _signed_in_the_switch_over(signed_before: dt.datetime) -> ColumnElement[bool]:
    refreshed = select(AuditEvent.id).where(
        AuditEvent.entity_type == "sales_contract",
        AuditEvent.entity_id == SalesContract.id,
        AuditEvent.action == "margin_refreshed",
    )
    return (
        signed_contract_clause()
        & SalesContract.cost_basis.is_not(None)
        & SalesContract.margin_fixed_at.is_(None)
        & (SalesContract.signed_at < signed_before)
        & ~refreshed.exists()
    )


def _fix_signed_in_the_switch_over(db: Session, *, signed_before: dt.datetime, report: Report) -> None:
    clause = _signed_in_the_switch_over(signed_before)
    contracts = db.scalars(
        select(SalesContract)
        .where(clause)
        .order_by(SalesContract.id)
        .with_for_update(key_share=True, skip_locked=True)
    ).all()
    waiting = db.scalar(select(func.count()).select_from(SalesContract).where(clause)) or 0
    if waiting > len(contracts):
        report.skipped["contract"] = report.skipped.get("contract", 0) + waiting - len(contracts)
    for contract in contracts:
        contract.margin_fixed_at = fixed_at = contract.invoice_requested_at or contract.signed_at
        record_audit_event(
            db,
            entity_type="sales_contract",
            entity_id=contract.id,
            tenant_id=contract.tenant_id,
            action="margin_fixed",
            actor_id=None,
            before={"marginFixedAt": None},
            after={"marginFixedAt": fixed_at.isoformat() if fixed_at else None},
            reason=MISSING_REASON,
        )
        report.fixed.append(contract.id)


def _refuse_commit(session: Session) -> None:
    raise RuntimeError("dry run: a commit was attempted — refused, nothing is written")


def backfill(db: Session, *, commit: bool, signed_before: dt.datetime | None = None) -> Report:
    """Refreshes what it can; commits with `commit`, else rolls the same writes back, refusing any
    commit made while it runs (`migrations-scripts.md`; KAN-1644): a production write that commits
    on its own would otherwise write during a dry run."""

    if not commit:
        event.listen(db, "before_commit", _refuse_commit)
    try:
        return _backfill(db, commit=commit, signed_before=signed_before)
    finally:
        if not commit:
            event.remove(db, "before_commit", _refuse_commit)


def _backfill(db: Session, *, commit: bool, signed_before: dt.datetime | None) -> Report:
    report = Report()
    passes: tuple[tuple[str, Any, Callable[[Any], ColumnElement[bool]], Callable[[Any], bool]], ...] = (
        ("offer", SalesOffer, open_deal_clause, lambda deal: refresh_deal_margin(db, deal=deal, reason=REASON)),
        ("contract", SalesContract, open_deal_clause, lambda deal: refresh_deal_margin(db, deal=deal, reason=REASON)),
        (
            "contract",
            SalesContract,
            _signed_without_a_figure,
            lambda deal: fill_missing_margin(db, contract=deal, reason=MISSING_REASON),
        ),
    )
    for kind, model, clause, write in passes:
        rows: list[SalesOffer | SalesContract] = list(
            db.scalars(
                select(model)
                .where(clause(model))
                .order_by(model.id)
                .with_for_update(key_share=True, skip_locked=True)
            ).all()
        )
        waiting = db.scalar(select(func.count()).select_from(model).where(clause(model))) or 0
        if waiting > len(rows):
            report.skipped[kind] = report.skipped.get(kind, 0) + waiting - len(rows)
        for deal in rows:
            if write(deal):
                report.refreshed.append((kind, deal.id))
            else:
                report.unchanged += 1
    if signed_before is not None:
        _fix_signed_in_the_switch_over(db, signed_before=signed_before, report=report)
    if commit:
        db.commit()
    else:
        db.rollback()
    return report


def render(report: Report, *, committed: bool) -> str:
    mode = "COMMITTED" if committed else "DRY RUN — nothing written"
    lines = [f"KAN-1327 / KAN-1067 deals' margin backfill ({mode})", "", f"refreshed: {len(report.refreshed)}"]
    lines += [f"  {kind} {row_id}" for kind, row_id in report.refreshed]
    lines += ["", f"fixed at the signature, figure kept (--signed-before): {len(report.fixed)}"]
    lines += [f"  contract {row_id}" for row_id in report.fixed]
    lines += ["", f"unchanged: {report.unchanged}"]
    lines += ["", f"SKIPPED (held by another writer — run again): {sum(report.skipped.values())}"]
    lines += [f"  {kind}: {count}" for kind, count in sorted(report.skipped.items())]
    return "\n".join(lines)


def _moment(text: str) -> dt.datetime:
    try:
        moment = dt.datetime.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an ISO 8601 moment: {text}") from exc
    if moment.tzinfo is None:
        raise argparse.ArgumentTypeError(f"name the offset, e.g. {text}+00:00")
    if moment > utcnow():
        raise argparse.ArgumentTypeError(f"{text} is in the future; name when the old instance stopped")
    return moment


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--commit", action="store_true", help="Actually write. Omit for a dry run (default) — read the report first."
    )
    parser.add_argument(
        "--signed-before", type=_moment, metavar="MOMENT",
        help="When the old instance stopped (ISO 8601 with offset): keep the figure of a contract it confirmed.",
    )
    args = parser.parse_args(argv)
    db = SessionLocal()
    try:
        report = backfill(db, commit=args.commit, signed_before=args.signed_before)
    finally:
        db.close()
    print(render(report, committed=args.commit))
    if args.commit:
        return 1 if report.skipped else 0
    return 1 if report.refreshed or report.fixed or report.skipped else 0


if __name__ == "__main__":
    sys.exit(main())
