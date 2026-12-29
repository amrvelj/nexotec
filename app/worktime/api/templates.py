"""The pattern templates in Dealer Administration (Verwaltung › Betrieb › Arbeitszeit, tab
«Arbeitszeitmodelle», KAN-1872). Gates as for the breaks (`breaks.py`)."""

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.concurrency import require_if_match
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import require_read, require_write
from app.db import get_db
from app.worktime.api.guard import BASE, guard
from app.worktime.schemas.templates import WorktimeTemplateList, WorktimeTemplateRead, WorktimeTemplateWrite
from app.worktime.schemas.weeks import WorktimeDay, hours_of
from app.worktime.services import templates as service

router = APIRouter(tags=["worktime"], route_class=IdempotentRoute)

_READ = require_read("worktime_settings")
_WRITE = require_write("worktime_settings")


def _read(view: service.TemplateView) -> WorktimeTemplateRead:
    return WorktimeTemplateRead(
        id=view.row.id,
        name=view.row.name,
        stamps=view.row.stamps,
        two_weeks=view.row.two_weeks,
        is_full_time=view.row.is_full_time,
        days=[WorktimeDay.model_validate(day, from_attributes=True) for day in view.days],
        week_minutes=view.week_minutes,
        version=view.row.version,
    )


def _entry(body: WorktimeTemplateWrite) -> service.TemplateEntry:
    return service.TemplateEntry(
        name=body.name,
        stamps=body.stamps,
        two_weeks=body.two_weeks,
        is_full_time=body.is_full_time,
        days=hours_of(body.days),
    )


@router.get(f"{BASE}/templates", response_model=WorktimeTemplateList)
def list_templates(dealership_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)):
    guard(db, dealership_id, principal)
    return WorktimeTemplateList(items=[_read(view) for view in service.list_templates(db, dealership_id=dealership_id)])


@router.post(f"{BASE}/templates", response_model=WorktimeTemplateRead, status_code=201)
def create_template(
    dealership_id: uuid.UUID,
    body: WorktimeTemplateWrite,
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    row = service.create_template(db, dealership_id=dealership_id, actor_id=principal.user_id, entry=_entry(body))
    db.commit()
    return _read(service.template_view(db, row))


@router.put(f"{BASE}/templates/{{template_id}}", response_model=WorktimeTemplateRead)
def update_template(
    dealership_id: uuid.UUID,
    template_id: uuid.UUID,
    body: WorktimeTemplateWrite,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """With `isFullTime` true the template that had it loses it and gets a new version."""

    guard(db, dealership_id, principal)
    row = service.change_template(
        db,
        dealership_id=dealership_id,
        template_id=template_id,
        expected_version=if_match,
        actor_id=principal.user_id,
        entry=_entry(body),
    )
    db.commit()
    return _read(service.template_view(db, row))


@router.delete(f"{BASE}/templates/{{template_id}}", status_code=204)
def delete_template(
    dealership_id: uuid.UUID,
    template_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    service.delete_template(
        db, dealership_id=dealership_id, template_id=template_id, expected_version=if_match, actor_id=principal.user_id
    )
    db.commit()
    return Response(status_code=204)
