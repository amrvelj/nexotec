"""The planner lists as another context reads them (KAN-1389, AS6-01; build slice 6, section 3.1;
ADR-517).

Aftersales names what a job needs — a technician type, qualifications, a workplace type — by
entries of the Betrieb's planner lists, by rule 2's three-column pattern. It asks Planning for
those entries as frozen records of plain values (ADR-162): which list, the name as typed (the
label it keeps), and a technician type's rank. A read on the caller's session; Planning reads or calls nothing above it.

`list_entry_reference_check` is the builder Aftersales' nightly reconciliation runs (ADR-107,
ADR-221 T6): the id names an entry of that list (an orphan otherwise — an entry the Betrieb
deleted since).
"""

from __future__ import annotations

import enum
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import DeclarativeBase, InstrumentedAttribute, Session

from app.core.reconciliation import ReferenceCheck
from app.planning.models.lists import Qualification, TechnicianType, WorkplaceType


class PlannerList(str, enum.Enum):
    TECHNICIAN_TYPE = "technician_type"
    QUALIFICATION = "qualification"
    WORKPLACE_TYPE = "workplace_type"


_MODELS: dict[PlannerList, Any] = {
    PlannerList.TECHNICIAN_TYPE: TechnicianType,
    PlannerList.QUALIFICATION: Qualification,
    PlannerList.WORKPLACE_TYPE: WorkplaceType,
}


@dataclass(frozen=True)
class ListEntryRecord:
    id: uuid.UUID
    list: PlannerList
    # The name as typed (ruling 176: the label a caller keeps; translations stay Planning's).
    name: str
    # A technician type's rank, 1–99; None: not ranked, or not a technician type.
    rank: int | None


def _records(db: Session, kind: PlannerList, *, dealership_id: uuid.UUID,
             ids: Collection[uuid.UUID] | None) -> list[ListEntryRecord]:
    model = _MODELS[kind]
    stmt = select(model).where(model.tenant_id == dealership_id)
    if ids is not None:
        if not ids:
            return []
        stmt = stmt.where(model.id.in_(list(ids)))
    return [
        ListEntryRecord(
            id=entry.id, list=kind, name=entry.name, rank=entry.rank if kind is PlannerList.TECHNICIAN_TYPE else None
        )
        for entry in db.scalars(stmt.order_by(model.sort_order, model.id))
    ]


def list_entries_of(
    db: Session, kind: PlannerList, *, dealership_id: uuid.UUID, ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, ListEntryRecord]:
    """The entries among `ids` that are entries of this Betrieb's list `kind`; another Betrieb's,
    another list's or a deleted one is not in the answer."""

    return {record.id: record for record in _records(db, kind, dealership_id=dealership_id, ids=ids)}


def all_list_entries(db: Session, kind: PlannerList, *, dealership_id: uuid.UUID) -> list[ListEntryRecord]:
    """Every entry of the Betrieb's list `kind`, in the list's order (the catalogue's copy from a
    sister Betrieb matches by name)."""

    return _records(db, kind, dealership_id=dealership_id, ids=None)


def list_entry_reference_check(
    kind: PlannerList,
    *,
    label: str,
    source_model: type[DeclarativeBase],
    source_row_id_column: InstrumentedAttribute[Any],
    source_fk_column: InstrumentedAttribute[Any],
    nullable: bool = False,
    source_where: Callable[[], ColumnElement[bool]] | None = None,
) -> ReferenceCheck:
    """`source_fk_column` names an entry of the planner list `kind`."""

    model = _MODELS[kind]
    return ReferenceCheck(
        label=label,
        source_model=source_model,
        source_row_id_column=source_row_id_column,
        source_fk_column=source_fk_column,
        target_model=model,
        target_id_column=model.id,
        nullable=nullable,
        source_where=source_where,
    )
