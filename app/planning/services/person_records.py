"""A user's planner person, as another context reads it (KAN-814).

Aftersales' clock asks two things of the planner when a technician starts
work: whether the user is a planner person of the Betrieb, and the
counted-time factor of their technician type (ruling 46: counted time =
clocked time × the factor; without one it is the clocked time). Answered as
a frozen record of plain values (ADR-162). A read on the caller's session.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.planning.models.lists import TechnicianType
from app.planning.models.resource import Resource, ResourceKind


@dataclass(frozen=True)
class PersonRecord:
    resource_id: uuid.UUID
    location_id: uuid.UUID
    is_active: bool
    technician_type_id: uuid.UUID | None
    # The technician type's factor for counted time; None: counted time is clocked time.
    counted_time_factor: Decimal | None


def person_of_user(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> PersonRecord | None:
    """The user's planner person in the Betrieb (at most one, KAN-808), active or not, else None."""

    row = db.execute(
        select(Resource, TechnicianType.counted_time_factor)
        .outerjoin(
            TechnicianType,
            (TechnicianType.id == Resource.technician_type_id) & (TechnicianType.tenant_id == Resource.tenant_id),
        )
        .where(
            Resource.tenant_id == dealership_id,
            Resource.kind == ResourceKind.PERSON,
            Resource.user_id == user_id,
        )
    ).first()
    if row is None:
        return None
    resource, factor = row
    return PersonRecord(
        resource_id=resource.id,
        location_id=resource.location_id,
        is_active=resource.is_active,
        technician_type_id=resource.technician_type_id,
        counted_time_factor=factor,
    )


def planned_user_ids(db: Session, *, dealership_id: uuid.UUID, user_ids: Collection[uuid.UUID]) -> frozenset[uuid.UUID]:
    """Which of these users are planned in the Betrieb: an active planner person."""

    if not user_ids:
        return frozenset()
    return frozenset(
        db.scalars(
            select(Resource.user_id).where(
                Resource.tenant_id == dealership_id,
                Resource.kind == ResourceKind.PERSON,
                Resource.is_active.is_(True),
                Resource.user_id.in_(user_ids),
            )
        )
    )
