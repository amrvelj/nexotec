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
its reason `REASON`). It is what an admin's resolve in Katalog › Mapping-Lücken
does, gap by gap.

A gap whose code is still unmapped stays open; one the resolve refuses (a
value deactivated since) is rolled back alone, stays open and is counted.
Idempotent. Run it once per database after a deploy whose migration seeds new
mappings:

    python scripts/resolve_mapped_mapping_gaps.py --provider auto_i_dat

The demo provider has its own script, which copies the real map first
(`scripts/seed_demo_provider_code_map.py`).
"""

from __future__ import annotations

import argparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, UnprocessableEntityError
from app.db import SessionLocal
from app.vehicle.models.provider import MappingGap, ProviderCodeMap
from app.vehicle.services import catalogue_admin

REASON = "kan1309_open_gaps_resolved_to_their_seeded_mapping"


def resolve_mapped_gaps(db: Session, *, provider: str) -> tuple[int, int]:
    """Returns (resolved, refused). Each resolve commits on its own, as an admin's does."""

    open_gaps = db.scalars(
        select(MappingGap)
        .where(MappingGap.provider == provider, MappingGap.resolved.is_(False))
        .order_by(MappingGap.code_group, MappingGap.provider_code)
    ).all()
    mapped = {
        (row.vehicle_kind, row.code_group, row.provider_code): (row.canonical_list_code, row.canonical_value_code)
        for row in db.scalars(select(ProviderCodeMap).where(ProviderCodeMap.provider == provider))
    }
    targets = [
        (gap.id, mapped[(gap.vehicle_kind, gap.code_group, gap.provider_code)])
        for gap in open_gaps
        if (gap.vehicle_kind, gap.code_group, gap.provider_code) in mapped
    ]
    resolved = refused = 0
    for gap_id, (list_code, value_code) in targets:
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
            refused += 1
            print(f"gap {gap_id} ({list_code} -> {value_code}) left open: {exc}")
            continue
        resolved += 1
    return resolved, refused


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--provider", required=True, help="the integration provider code, e.g. auto_i_dat")
    args = parser.parse_args(argv)
    db = SessionLocal()
    try:
        resolved, refused = resolve_mapped_gaps(db, provider=args.provider)
    finally:
        db.close()
    print(f"{args.provider} gaps: {resolved} resolved to their mapping, {refused} left open (refused).")


if __name__ == "__main__":
    main()
