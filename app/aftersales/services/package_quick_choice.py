"""The «Schnellwahl» of the service catalogue (KAN-1667): which packages a workshop order offers as
buttons, and in which order.

- **One list per Betrieb, one version** (`models/service_quick_choice.py`): a write sends the whole
  list with If-Match on the list's version. No package's version moves.
- **At most `QUICK_CHOICE_MAX` packages, each once, only active ones of the Betrieb.** A refusal
  names its reason; the version is checked first, so whoever writes on an old list is told that
  somebody changed it, not why their old list would not do.
- **A package set inactive leaves the list in the same transaction** (`drop_package`, called by
  `service_packages.change_package`); set active again, it does not come back by itself.
- **A read never writes.** Before its first write the list reads as empty at version 1, the version
  its row is created with.
- Every write runs under the catalogue's lock, so the check «is it active» and a deactivation never
  cross, and two first writes never meet. Every change is audited, as the catalogue's others are; a
  write that changes nothing writes nothing.
- The copy from a sister Betrieb carries no mark (`service_catalogue_copier.py`), and nothing is
  marked by Nexotec (ruling 174).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.aftersales.models.service_package import ServicePackage
from app.aftersales.models.service_quick_choice import ServiceQuickChoice, ServiceQuickChoiceEntry
from app.aftersales.services.catalogue_lock import lock_catalogue
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import UnprocessableEntityError

ENTITY_TYPE = "service_quick_choice"
QUICK_CHOICE_MAX = 12
_FIRST_VERSION = 1


@dataclass(frozen=True)
class QuickChoice:
    package_ids: list[uuid.UUID]
    version: int


def _entries(db: Session, dealership_id: uuid.UUID) -> list[uuid.UUID]:
    return list(
        db.scalars(
            select(ServiceQuickChoiceEntry.package_id)
            .where(ServiceQuickChoiceEntry.tenant_id == dealership_id)
            .order_by(ServiceQuickChoiceEntry.place)
        )
    )


def read_quick_choice(db: Session, *, dealership_id: uuid.UUID) -> QuickChoice:
    version = db.scalar(select(ServiceQuickChoice.version).where(ServiceQuickChoice.tenant_id == dealership_id))
    if version is None:
        return QuickChoice(package_ids=[], version=_FIRST_VERSION)
    return QuickChoice(package_ids=_entries(db, dealership_id), version=version)


def _row_for_update(db: Session, dealership_id: uuid.UUID) -> ServiceQuickChoice | None:
    return db.scalar(
        select(ServiceQuickChoice)
        .where(ServiceQuickChoice.tenant_id == dealership_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _check(db: Session, dealership_id: uuid.UUID, package_ids: list[uuid.UUID]) -> None:
    if len(package_ids) > QUICK_CHOICE_MAX:
        raise UnprocessableEntityError(
            f"The quick choice holds at most {QUICK_CHOICE_MAX} packages.",
            details={"reason": "service_quick_choice_too_many", "maximum": QUICK_CHOICE_MAX},
        )
    if len(set(package_ids)) != len(package_ids):
        raise UnprocessableEntityError(
            "A package stands on the quick choice once.", details={"reason": "service_quick_choice_named_twice"}
        )
    active = {
        package_id: is_active
        for package_id, is_active in db.execute(
            select(ServicePackage.id, ServicePackage.is_active).where(
                ServicePackage.tenant_id == dealership_id, ServicePackage.id.in_(package_ids)
            )
        )
    }
    if any(package_id not in active for package_id in package_ids):
        raise UnprocessableEntityError(
            "A package of this quick choice is not one of this business's.",
            details={"reason": "service_quick_choice_package_unknown"},
        )
    if not all(active.values()):
        raise UnprocessableEntityError(
            "An inactive package is not offered, so it does not stand on the quick choice.",
            details={"reason": "service_quick_choice_package_inactive"},
        )


def _snapshot(db: Session, package_ids: list[uuid.UUID]) -> dict[str, Any]:
    names = {
        package_id: name
        for package_id, name in db.execute(
            select(ServicePackage.id, ServicePackage.name).where(ServicePackage.id.in_(package_ids))
        )
    }
    return {"packages": [{"id": str(package_id), "name": names[package_id]} for package_id in package_ids]}


def _write(
    db: Session, *, row: ServiceQuickChoice, before: list[uuid.UUID], after: list[uuid.UUID],
    actor_id: uuid.UUID | None,
) -> None:
    """The list rewritten as a whole: places 1, 2, 3 … without a gap; the version moves once."""

    db.execute(delete(ServiceQuickChoiceEntry).where(ServiceQuickChoiceEntry.quick_choice_id == row.id))
    db.add_all(
        ServiceQuickChoiceEntry(
            tenant_id=row.tenant_id, quick_choice_id=row.id, package_id=package_id, place=place,
            created_by=actor_id, updated_by=actor_id,
        )
        for place, package_id in enumerate(after, start=1)
    )
    row.version += 1
    row.updated_by, row.updated_at = actor_id, utcnow()
    db.flush()
    record_audit_event(
        db, entity_type=ENTITY_TYPE, entity_id=row.id, tenant_id=row.tenant_id, action="update", actor_id=actor_id,
        before=_snapshot(db, before), after=_snapshot(db, after),
    )


def replace_quick_choice(
    db: Session, *, dealership_id: uuid.UUID, package_ids: list[uuid.UUID], expected_version: int,
    actor_id: uuid.UUID | None,
) -> QuickChoice:
    lock_catalogue(db, dealership_id)
    row = _row_for_update(db, dealership_id)
    check_version(row.version if row is not None else _FIRST_VERSION, expected_version, entity_name="Quick choice")
    _check(db, dealership_id, package_ids)
    before = _entries(db, dealership_id) if row is not None else []
    if package_ids != before:
        if row is None:
            row = ServiceQuickChoice(
                tenant_id=dealership_id, version=_FIRST_VERSION, created_by=actor_id, updated_by=actor_id
            )
            db.add(row)
            db.flush()
        _write(db, row=row, before=before, after=package_ids, actor_id=actor_id)
    db.commit()
    return read_quick_choice(db, dealership_id=dealership_id)


def drop_package(
    db: Session, *, dealership_id: uuid.UUID, package_id: uuid.UUID, actor_id: uuid.UUID | None
) -> None:
    """The package was set inactive: it leaves the list, those after it move up. The caller holds
    the catalogue's lock and commits."""

    row = _row_for_update(db, dealership_id)
    if row is None:
        return
    before = _entries(db, dealership_id)
    if package_id in before:
        _write(db, row=row, before=before, after=[kept for kept in before if kept != package_id], actor_id=actor_id)
