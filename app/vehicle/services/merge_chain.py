"""Reads of the merge chain (KAN-706), apart from `merge.py` so a service the
merge itself imports (the identity PATCH's stock-holding read) can use them.
"""

import uuid
from collections.abc import Collection

from sqlalchemy import ColumnElement, ScalarSelect, select
from sqlalchemy.orm import Session

from app.vehicle.models.vehicle_mdm import VehicleMdm


def merged_vehicle_chain(db: Session, vehicle_id: uuid.UUID) -> tuple[uuid.UUID, ...]:
    """KAN-706 — every record from `vehicle_id` to the one it lives on, in
    chain order (A merged into B, B into C gives (A, B, C)); an id never
    merged, or naming no record, gives itself alone. Read-only, from the
    column (as `resolve_merged_id`). A writer of rows that follow a merge
    asynchronously — contact's party rows, moved by its consumer of
    `vehicle.vehicle_mdm.merged` — reads its rows on every id here, so a fact
    consumed before that move still finds them."""

    chain: list[uuid.UUID] = [vehicle_id]
    while True:
        merged_into = db.execute(
            select(VehicleMdm.merged_into_vehicle_id).where(VehicleMdm.id == chain[-1])
        ).one_or_none()
        if merged_into is None or merged_into[0] is None or merged_into[0] in chain:
            return tuple(chain)
        chain.append(merged_into[0])


def live_record_id_of(is_the_record: ColumnElement[bool]) -> ScalarSelect[uuid.UUID]:
    """KAN-1672 — the end of `merged_vehicle_chain` for the one record this
    condition names, as a subquery: part of the caller's own statement, so the
    chain's length costs no read more. Reads nothing itself."""

    chain = (
        select(VehicleMdm.id, VehicleMdm.merged_into_vehicle_id)
        .where(is_the_record)
        .cte("merge_chain", recursive=True)
    )
    # UNION, not UNION ALL: a record met twice ends the walk.
    chain = chain.union(
        select(VehicleMdm.id, VehicleMdm.merged_into_vehicle_id).where(VehicleMdm.id == chain.c.merged_into_vehicle_id)
    )
    return select(chain.c.id).where(chain.c.merged_into_vehicle_id.is_(None)).scalar_subquery()


def records_living_on(db: Session, vehicle_id: uuid.UUID) -> tuple[uuid.UUID, ...]:
    """KAN-706 — `vehicle_id` and every record merged into it, directly or
    through a chain (B and A for C, when A was merged into B and B into C).
    What Vehicle's own projections keyed by a record — the stock holding
    (ADR-160), whose unapplied outbox facts still name the record Stock booked
    — count for the live record. Read-only."""

    found: list[uuid.UUID] = [vehicle_id]
    frontier = [vehicle_id]
    while frontier:
        merged = [
            row_id
            for row_id in db.scalars(select(VehicleMdm.id).where(VehicleMdm.merged_into_vehicle_id.in_(frontier)))
            if row_id not in found
        ]
        found.extend(merged)
        frontier = merged
    return tuple(found)


def find_merged_vehicle_ids(db: Session, vehicle_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """KAN-724 — which of `vehicle_ids` name a record merged into another, in
    one query. Read-only. Stock's daily repair asks it for the records its live
    items name, then follows each with `resolve_merged_id`."""

    ids = set(vehicle_ids)
    if not ids:
        return set()
    return set(
        db.scalars(
            select(VehicleMdm.id).where(VehicleMdm.id.in_(ids), VehicleMdm.merged_into_vehicle_id.is_not(None))
        ).all()
    )
