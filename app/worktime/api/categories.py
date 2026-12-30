"""The absence categories in Dealer Administration (Verwaltung › Betrieb › Arbeitszeit, tab
«Absenzarten», KAN-1873). Gates as for the breaks (`breaks.py`). They are the kinds an absence can
be, and say nothing about a person."""

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.concurrency import require_if_match
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import require_read, require_write
from app.db import get_db
from app.worktime.api.guard import BASE, guard
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.schemas.categories import (
    WorktimeAbsenceCategoryList,
    WorktimeAbsenceCategoryRead,
    WorktimeAbsenceCategoryWrite,
)
from app.worktime.services import categories as service
from app.worktime.services.starting_set import ensure_starting_set

router = APIRouter(tags=["worktime"], route_class=IdempotentRoute)

_CATEGORIES = f"{BASE}/absence-categories"
_READ = require_read("worktime_settings")
_WRITE = require_write("worktime_settings")


def _read(db: Session, rows: list[WorktimeAbsenceCategory]) -> list[WorktimeAbsenceCategoryRead]:
    used = service.used_category_ids(db, {row.id for row in rows})
    return [
        WorktimeAbsenceCategoryRead(
            id=row.id,
            name=row.name,
            name_translations=row.name_translations or {},
            colour=row.colour,
            counts_as_working_time=row.counts_as_working_time,
            takes_holiday_days=row.takes_holiday_days,
            needs_approval=row.needs_approval,
            visible_to_all=row.visible_to_all,
            is_active=row.is_active,
            is_sample=row.is_sample,
            in_use=row.id in used,
            sort_order=row.sort_order,
            version=row.version,
        )
        for row in rows
    ]


def _entry(body: WorktimeAbsenceCategoryWrite) -> service.CategoryEntry:
    translations = {language.value: name for language, name in sorted(body.name_translations.items())}
    return service.CategoryEntry(**{**body.model_dump(), "name_translations": translations or None})


@router.get(_CATEGORIES, response_model=WorktimeAbsenceCategoryList)
def list_categories(dealership_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)):
    """The Betrieb's categories, the deactivated ones included. The first read copies Nexotec's
    starting set."""

    guard(db, dealership_id, principal)
    if ensure_starting_set(db, dealership_id=dealership_id):
        db.commit()
    rows = service.list_categories(db, dealership_id=dealership_id, include_inactive=True)
    return WorktimeAbsenceCategoryList(items=_read(db, rows))


@router.post(_CATEGORIES, response_model=WorktimeAbsenceCategoryRead, status_code=201)
def create_category(
    dealership_id: uuid.UUID,
    body: WorktimeAbsenceCategoryWrite,
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    row = service.create_category(db, dealership_id=dealership_id, actor_id=principal.user_id, entry=_entry(body))
    db.commit()
    return _read(db, [row])[0]


@router.put(f"{_CATEGORIES}/{{category_id}}", response_model=WorktimeAbsenceCategoryRead)
def update_category(
    dealership_id: uuid.UUID,
    category_id: uuid.UUID,
    body: WorktimeAbsenceCategoryWrite,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    row = service.change_category(
        db,
        dealership_id=dealership_id,
        category_id=category_id,
        expected_version=if_match,
        actor_id=principal.user_id,
        entry=_entry(body),
    )
    db.commit()
    return _read(db, [row])[0]


@router.post(f"{_CATEGORIES}/{{category_id}}/confirmation", response_model=WorktimeAbsenceCategoryRead)
def confirm_category(
    dealership_id: uuid.UUID,
    category_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """«Bestätigen»: a sample is kept as it is and becomes the Betrieb's own."""

    guard(db, dealership_id, principal)
    row = service.confirm_category(
        db,
        dealership_id=dealership_id,
        category_id=category_id,
        expected_version=if_match,
        actor_id=principal.user_id,
    )
    db.commit()
    return _read(db, [row])[0]


@router.delete(f"{_CATEGORIES}/{{category_id}}", status_code=204)
def delete_category(
    dealership_id: uuid.UUID,
    category_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    service.delete_category(
        db, dealership_id=dealership_id, category_id=category_id, expected_version=if_match, actor_id=principal.user_id
    )
    db.commit()
    return Response(status_code=204)
