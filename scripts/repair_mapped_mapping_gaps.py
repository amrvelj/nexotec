"""Resolve every open mapping gap of one provider whose key the code map now holds.

A migration that seeds new `vehicle_provider_code_map` rows (KAN-930/KAN-1309's
`20e812c01588`: fuel codes 5–8, 11, 14 and gearbox code 2) maps the code for
the next variant stored, but the variants stored before still carry the NULL
the gap left, and so do the provider configurations built from them. This
closes each open gap of `--provider` whose key is now mapped through the
production path, `catalogue_admin.resolve_gap`: the gap is resolved to the
existing row, and the variants, provider configurations (their NULLs only,
never an advisor's value or a frozen snapshot), options, colours and tyres it
left NULL are filled, with the resolve's audit row (no actor: a system resolve,
its reason `REASON`) and what that path publishes (`configuration.updated` for a
configuration it fills). It is what an admin's resolve in Katalog ›
Mapping-Lücken does, gap by gap — for every open gap of the provider whose key
is mapped, whichever seed mapped it.

**Dry run by default.** The real path runs on one connection inside a
transaction that is rolled back at the end: the session joins it with a
savepoint per commit (`join_transaction_mode="create_savepoint"`), so each
resolve's own commit only releases a savepoint, a later gap sees what an earlier
one filled, and nothing is written. The report names each gap it would resolve
and what it would fill, and each one the resolve refuses (a value deactivated
since) and why. `--commit` writes, one commit per gap as an admin's resolve.

Idempotent. Run it once per environment after the deploy that ships
`20e812c01588` (README «One-time backfills after a deploy»), and on a database
with the demo provider run `scripts/seed_demo_provider_code_map.py` too:

    python scripts/repair_mapped_mapping_gaps.py --provider auto_i_dat           # dry run
    python scripts/repair_mapped_mapping_gaps.py --provider auto_i_dat --commit  # writes
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.audit_model import AuditEvent
from app.core.errors import ConflictError, UnprocessableEntityError
from app.db import engine as app_engine
from app.vehicle.models.provider import MappingGap, ProviderCodeMap
from app.vehicle.services import catalogue_admin

REASON = "mapping_gap_resolved_to_its_seeded_mapping"


@dataclass(frozen=True)
class Resolved:
    vehicle_kind: str
    code_group: str
    provider_code: str
    value_code: str
    variants_filled: int
    configurations_filled: int


@dataclass
class Report:
    resolved: list[Resolved] = field(default_factory=list)
    refused: list[tuple[str, str, str, str]] = field(default_factory=list)  # kind, group, code, why


def _resolve_all(db: Session, *, provider: str) -> Report:
    report = Report()
    open_gaps = db.scalars(
        select(MappingGap)
        .where(MappingGap.provider == provider, MappingGap.resolved.is_(False))
        .order_by(MappingGap.code_group, MappingGap.provider_code, MappingGap.vehicle_kind)
    ).all()
    mapped = {
        (row.vehicle_kind, row.code_group, row.provider_code): (row.canonical_list_code, row.canonical_value_code)
        for row in db.scalars(select(ProviderCodeMap).where(ProviderCodeMap.provider == provider))
    }
    targets = [
        (gap.id, (gap.vehicle_kind, gap.code_group, gap.provider_code))
        for gap in open_gaps
        if (gap.vehicle_kind, gap.code_group, gap.provider_code) in mapped
    ]
    for gap_id, key in targets:
        list_code, value_code = mapped[key]
        gap = db.get(MappingGap, gap_id)
        if gap is None:
            continue
        try:
            catalogue_admin.resolve_gap(
                db, gap=gap, canonical_list_code=list_code, canonical_value_code=value_code,
                actor_id=None, system_reason=REASON,
            )
        except (ConflictError, UnprocessableEntityError) as exc:
            db.rollback()
            report.refused.append((*key, str(exc)))
            continue
        audit = db.scalars(
            select(AuditEvent)
            .where(AuditEvent.entity_type == "vehicle_mapping_gap", AuditEvent.entity_id == gap_id)
            .order_by(AuditEvent.created_at.desc())
        ).first()
        after = (audit.after or {}) if audit is not None else {}
        report.resolved.append(
            Resolved(*key, value_code, int(after.get("variantsFilled", 0)), int(after.get("configurationsFilled", 0)))
        )
    return report


def run(bind: Engine, *, provider: str, commit: bool) -> Report:
    """Resolves and commits, or runs the very same path and rolls it all back."""

    if commit:
        with Session(bind=bind, autoflush=False, expire_on_commit=False) as db:
            return _resolve_all(db, provider=provider)
    with bind.connect() as connection:
        outer = connection.begin()
        try:
            with Session(
                bind=connection, autoflush=False, expire_on_commit=False, join_transaction_mode="create_savepoint"
            ) as db:
                return _resolve_all(db, provider=provider)
        finally:
            outer.rollback()


def render(provider: str, report: Report, *, committed: bool) -> str:
    lines = [f"{'COMMITTED' if committed else 'DRY RUN — nothing written'}: {provider}"]
    for row in report.resolved:
        lines.append(
            f"  resolved kind {row.vehicle_kind} {row.code_group} {row.provider_code} -> {row.value_code}: "
            f"{row.variants_filled} variant(s), {row.configurations_filled} configuration(s) filled"
        )
    for kind, group, code, why in report.refused:
        lines.append(f"  left open kind {kind} {group} {code}: {why}")
    lines.append(f"{len(report.resolved)} gap(s) resolved, {len(report.refused)} left open (refused).")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None, *, bind: Engine = app_engine) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--provider", required=True, help="the integration provider code, e.g. auto_i_dat")
    parser.add_argument(
        "--commit", action="store_true", help="Actually write. Omit for a dry run (default) — read the report first."
    )
    args = parser.parse_args(argv)
    report = run(bind, provider=args.provider, commit=args.commit)
    print(render(args.provider, report, committed=args.commit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
