"""What a piece of work needs, as a value (KAN-1389, AS6-01; build slice 6, section 3.1; decision 11;
ADR-517).

`NeedSet` is the three needs of a package, a kind of work or a job as plain values: the planner
list entries by id and the name they were read under. One shape on all three owners, so a copy
from one to the other is a copy of a value:

- `resolve` checks what a client sent against the Betrieb's planner lists, through
  `planning.public` (an entry of another Betrieb, of another list or deleted: 422
  `planning_list_entry_unknown`), and names each entry as Planning has it now;
- `stored` reads an owner's columns and qualification rows; `write` replaces them;
- `merged` is a second package put onto a job that already has needs (ADR-517): the
  qualifications of both; the job's technician type, else the package's; the job's workplace
  type, else the package's; «kein Arbeitsplatz nötig» only when both say so.

`snapshot` is the history's shape (`technicianTypeId`, `qualificationIds`, `workplaceTypeId`,
`noWorkplaceNeeded`).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.aftersales.models.work_needs import NEED_LABEL_LENGTH, QUALIFICATIONS_MAX, NeedsMixin
from app.core.errors import UnprocessableEntityError
from app.planning.public import ListEntryRecord, PlannerList, list_entries_of


@dataclass(frozen=True)
class NamedEntry:
    """A planner list entry as Aftersales keeps it: its id and its name then (rule 2)."""

    id: uuid.UUID
    label: str


@dataclass(frozen=True)
class NeedsInput:
    """What a client sent: ids of the Betrieb's planner lists."""

    technician_type_id: uuid.UUID | None = None
    qualification_ids: Sequence[uuid.UUID] = ()
    workplace_type_id: uuid.UUID | None = None
    no_workplace_needed: bool = False


@dataclass(frozen=True)
class NeedSet:
    technician_type: NamedEntry | None = None
    # In the order given, each once.
    qualifications: tuple[NamedEntry, ...] = field(default_factory=tuple)
    workplace_type: NamedEntry | None = None
    no_workplace_needed: bool = False

    @property
    def is_empty(self) -> bool:
        """Nothing special (ruling 401): no type, no qualification, no workplace need."""

        return (
            self.technician_type is None and not self.qualifications and self.workplace_type is None
            and not self.no_workplace_needed
        )


NO_NEEDS = NeedSet()


def _unknown(what: str) -> UnprocessableEntityError:
    return UnprocessableEntityError(
        f"This {what} is not one of this business's planner lists.",
        details={"reason": "planning_list_entry_unknown", "list": what.replace(" ", "_")},
    )


def _label(record: ListEntryRecord) -> str:
    return record.name[:NEED_LABEL_LENGTH]


def resolve(db: Session, *, dealership_id: uuid.UUID, data: NeedsInput) -> NeedSet:
    """The needs a client sent, each entry named as the Betrieb's planner list has it now."""

    # The request schemas refuse both of these first (a schema 422); here for any other caller.
    if data.workplace_type_id is not None and data.no_workplace_needed:
        raise UnprocessableEntityError("Work needs either a workplace type or no workplace, not both.")
    qualification_ids = list(dict.fromkeys(data.qualification_ids))
    if len(qualification_ids) > QUALIFICATIONS_MAX:
        raise UnprocessableEntityError(f"Work names at most {QUALIFICATIONS_MAX} qualifications.")
    technician: NamedEntry | None = None
    if data.technician_type_id is not None:
        found = list_entries_of(
            db, PlannerList.TECHNICIAN_TYPE, dealership_id=dealership_id, ids=[data.technician_type_id]
        ).get(data.technician_type_id)
        if found is None:
            raise _unknown("technician type")
        technician = NamedEntry(found.id, _label(found))
    workplace: NamedEntry | None = None
    if data.workplace_type_id is not None:
        found = list_entries_of(
            db, PlannerList.WORKPLACE_TYPE, dealership_id=dealership_id, ids=[data.workplace_type_id]
        ).get(data.workplace_type_id)
        if found is None:
            raise _unknown("workplace type")
        workplace = NamedEntry(found.id, _label(found))
    entries = list_entries_of(db, PlannerList.QUALIFICATION, dealership_id=dealership_id, ids=qualification_ids)
    if set(qualification_ids) - set(entries):
        raise _unknown("qualification")
    return NeedSet(
        technician_type=technician,
        qualifications=tuple(NamedEntry(entries[i].id, _label(entries[i])) for i in qualification_ids),
        workplace_type=workplace,
        no_workplace_needed=data.no_workplace_needed,
    )


def stored(owner: NeedsMixin, qualification_rows: Iterable[Any]) -> NeedSet:
    """An owner's needs as its columns and its qualification rows hold them."""

    return NeedSet(
        technician_type=(
            NamedEntry(owner.technician_type_id, owner.technician_type_label or "")
            if owner.technician_type_id is not None else None
        ),
        qualifications=tuple(NamedEntry(row.qualification_id, row.qualification_label) for row in qualification_rows),
        workplace_type=(
            NamedEntry(owner.workplace_type_id, owner.workplace_type_label or "")
            if owner.workplace_type_id is not None else None
        ),
        no_workplace_needed=owner.no_workplace_needed,
    )


def qualification_rows(db: Session, model: Any, owner_column: Any, owner_ids: Sequence[uuid.UUID]) -> dict:
    """{owner id: its qualification rows in the order written} for `model`'s rows of `owner_ids`."""

    found: dict[uuid.UUID, list[Any]] = {owner_id: [] for owner_id in owner_ids}
    if not owner_ids:
        return found
    for row in db.scalars(
        select(model).where(owner_column.in_(list(owner_ids))).order_by(model.created_at, model.id)
    ):
        found[getattr(row, owner_column.key)].append(row)
    return found


def write(
    db: Session,
    *,
    owner: NeedsMixin,
    tenant_id: uuid.UUID,
    needs: NeedSet,
    model: Any,
    owner_column: Any,
    actor_id: uuid.UUID | None,
    now: dt.datetime,
) -> None:
    """Replaces the owner's needs: its columns, and its qualification rows (`model`, keyed by
    `owner_column`). The owner must have an id (flushed)."""

    owner_id = owner.id  # type: ignore[attr-defined]
    owner.technician_type_id = needs.technician_type.id if needs.technician_type else None
    owner.technician_type_label = needs.technician_type.label if needs.technician_type else None
    owner.technician_type_label_refreshed_at = now if needs.technician_type else None
    owner.workplace_type_id = needs.workplace_type.id if needs.workplace_type else None
    owner.workplace_type_label = needs.workplace_type.label if needs.workplace_type else None
    owner.workplace_type_label_refreshed_at = now if needs.workplace_type else None
    owner.no_workplace_needed = needs.no_workplace_needed
    db.execute(delete(model).where(owner_column == owner_id))
    for entry in needs.qualifications:
        db.add(model(
            tenant_id=tenant_id,
            **{owner_column.key: owner_id},
            qualification_id=entry.id,
            qualification_label=entry.label,
            qualification_label_refreshed_at=now,
            created_by=actor_id,
            updated_by=actor_id,
        ))
    db.flush()


def snapshot(needs: NeedSet) -> dict[str, Any]:
    return {
        "technicianTypeId": str(needs.technician_type.id) if needs.technician_type else None,
        "qualificationIds": [str(entry.id) for entry in needs.qualifications],
        "workplaceTypeId": str(needs.workplace_type.id) if needs.workplace_type else None,
        "noWorkplaceNeeded": needs.no_workplace_needed,
    }


def merged(job: NeedSet, package: NeedSet) -> NeedSet:
    """A package put onto a job that already has needs (ADR-517): what both together need. The
    job's technician type stays when both name one — which of two ranks higher is the rule
    service's question (AS6-04), and the advisor changes it on the job."""

    qualifications = {entry.id: entry for entry in job.qualifications}
    for entry in package.qualifications:
        qualifications.setdefault(entry.id, entry)
    workplace = job.workplace_type or package.workplace_type
    return NeedSet(
        technician_type=job.technician_type or package.technician_type,
        qualifications=tuple(qualifications.values()),
        workplace_type=workplace,
        no_workplace_needed=workplace is None and job.no_workplace_needed and package.no_workplace_needed,
    )
