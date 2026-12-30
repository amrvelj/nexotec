"""The Betrieb's absence categories in Dealer Administration (FR-Z-15; KAN-1873).

A name stands once per Betrieb, letter case ignored. Any change ends a sample, and so does its
confirmation; one that says what is stored changes nothing. A category an absence names is
deactivated, never deleted.

The caller checks the role and the Betrieb and commits. Every write is audited and takes the
Betrieb's settings lock first.
"""

import uuid
from collections.abc import Collection, Mapping
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.concurrency import check_version
from app.core.errors import ConflictError, NotFoundError
from app.core.text_collation import TextSortKey
from app.core.text_fold import fold_name
from app.worktime.models.absence import WorktimeAbsence
from app.worktime.models.category import AbsenceColour, WorktimeAbsenceCategory
from app.worktime.services.absence_facts import restate_absences_of
from app.worktime.services.locks import lock_settings
from app.worktime.services.starting_set import ensure_starting_set

ENTITY_TYPE = "worktime_absence_category"


@dataclass(frozen=True)
class CategoryEntry:
    """What a manager enters: the whole category."""

    name: str
    name_translations: Mapping[str, str] | None
    colour: AbsenceColour
    counts_as_working_time: bool
    takes_holiday_days: bool
    needs_approval: bool
    visible_to_all: bool
    is_active: bool
    sort_order: int


def list_categories(
    db: Session, *, dealership_id: uuid.UUID, include_inactive: bool
) -> list[WorktimeAbsenceCategory]:
    """In the Betrieb's order. The caller has called `ensure_starting_set`."""

    stmt = select(WorktimeAbsenceCategory).where(WorktimeAbsenceCategory.tenant_id == dealership_id)
    if not include_inactive:
        stmt = stmt.where(WorktimeAbsenceCategory.is_active.is_(True))
    return list(
        db.scalars(
            stmt.order_by(
                WorktimeAbsenceCategory.sort_order, TextSortKey(WorktimeAbsenceCategory.name), WorktimeAbsenceCategory.id
            )
        )
    )


def used_category_ids(db: Session, category_ids: Collection[uuid.UUID]) -> frozenset[uuid.UUID]:
    """Those an absence names, a refused or withdrawn one included: its history keeps it."""

    return frozenset(
        db.scalars(select(WorktimeAbsence.category_id).where(WorktimeAbsence.category_id.in_(category_ids)).distinct())
    )


# What an absence's facts state of its category.
_STATED_FIELDS = ("name", "nameTranslations", "colour", "visibleToAll")


def _locked_or_404(db: Session, *, dealership_id: uuid.UUID, category_id: uuid.UUID) -> WorktimeAbsenceCategory:
    row = db.scalar(
        select(WorktimeAbsenceCategory)
        .where(WorktimeAbsenceCategory.id == category_id, WorktimeAbsenceCategory.tenant_id == dealership_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise NotFoundError("The absence category was not found.")
    return row


def _snapshot(row: WorktimeAbsenceCategory) -> dict[str, Any]:
    return {
        "name": row.name,
        "nameTranslations": row.name_translations,
        "colour": row.colour.value,
        "countsAsWorkingTime": row.counts_as_working_time,
        "takesHolidayDays": row.takes_holiday_days,
        "needsApproval": row.needs_approval,
        "visibleToAll": row.visible_to_all,
        "isActive": row.is_active,
        "sortOrder": row.sort_order,
        "isSample": row.is_sample,
        "seedCode": row.seed_code,
    }


def _audit(db: Session, row: WorktimeAbsenceCategory, action: str, actor_id: uuid.UUID | None, **values: Any) -> None:
    record_audit_event(
        db, entity_type=ENTITY_TYPE, entity_id=row.id, tenant_id=row.tenant_id, action=action, actor_id=actor_id, **values
    )


def _refuse_taken_name(
    db: Session, dealership_id: uuid.UUID, name: str, *, other_than: uuid.UUID | None = None
) -> None:
    stmt = select(WorktimeAbsenceCategory.id).where(
        WorktimeAbsenceCategory.tenant_id == dealership_id, WorktimeAbsenceCategory.name_key == fold_name(name)
    )
    if other_than is not None:
        stmt = stmt.where(WorktimeAbsenceCategory.id != other_than)
    if db.scalar(stmt) is not None:
        raise ConflictError(
            "An absence category of this name exists already.", details={"reason": "worktime_category_name_taken"}
        )


def create_category(
    db: Session, *, dealership_id: uuid.UUID, actor_id: uuid.UUID | None, entry: CategoryEntry
) -> WorktimeAbsenceCategory:
    # First the starting set, so its names never meet an entry of the Betrieb's own.
    ensure_starting_set(db, dealership_id=dealership_id)
    lock_settings(db, dealership_id)
    _refuse_taken_name(db, dealership_id, entry.name)
    row = WorktimeAbsenceCategory(
        tenant_id=dealership_id, is_sample=False, created_by=actor_id, updated_by=actor_id, **asdict(entry)
    )
    db.add(row)
    db.flush()
    _audit(db, row, "create", actor_id, after=_snapshot(row))
    return row


def change_category(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    category_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
    entry: CategoryEntry,
) -> WorktimeAbsenceCategory:
    """Replaces the category as a whole. Another name, colour or visibility is stated for the absences that
    name it (`restate_absences_of`)."""

    lock_settings(db, dealership_id)
    row = _locked_or_404(db, dealership_id=dealership_id, category_id=category_id)
    check_version(row.version, expected_version, entity_name="Absence category")
    before = _snapshot(row)
    _refuse_taken_name(db, dealership_id, entry.name, other_than=row.id)
    for field, value in asdict(entry).items():
        setattr(row, field, value)
    if _snapshot(row) == before:
        return row
    row.is_sample = False
    row.version += 1
    row.updated_by = actor_id
    db.flush()
    after = _snapshot(row)
    _audit(db, row, "update", actor_id, before=before, after=after)
    if any(before[field] != after[field] for field in _STATED_FIELDS):
        restate_absences_of(db, row)
    return row


def confirm_category(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    category_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
) -> WorktimeAbsenceCategory:
    """«Bestätigen»: the sample is kept as it is and becomes the Betrieb's own. No sample: no change."""

    lock_settings(db, dealership_id)
    row = _locked_or_404(db, dealership_id=dealership_id, category_id=category_id)
    check_version(row.version, expected_version, entity_name="Absence category")
    if not row.is_sample:
        return row
    before = _snapshot(row)
    row.is_sample = False
    row.version += 1
    row.updated_by = actor_id
    db.flush()
    _audit(db, row, "confirm", actor_id, before=before, after=_snapshot(row))
    return row


def delete_category(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    category_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
) -> None:
    lock_settings(db, dealership_id)
    row = _locked_or_404(db, dealership_id=dealership_id, category_id=category_id)
    check_version(row.version, expected_version, entity_name="Absence category")
    if used_category_ids(db, {row.id}):
        raise ConflictError(
            "An absence names this category; deactivate it instead.", details={"reason": "worktime_category_in_use"}
        )
    _audit(db, row, "delete", actor_id, before=_snapshot(row))
    db.delete(row)
    db.flush()
