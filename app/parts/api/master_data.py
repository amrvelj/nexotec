"""Parts' master data in Dealer Administration (KAN-963; slice 2, section 5; A-RULE-0): units,
article groups and reasons — tabs of Verwaltung's page «Werkstatt».

Every route sits behind the router-level `aftersales` gate and no other (ADR-258: the switch
«Parts» is not the area; D-A-04: 404 for everyone without the module, before any role check; for
platform staff the modules of the Betrieb in the path decide, ADR-NEW-914-c),
is the Betrieb's own (tenant match; the platform tenant 404) and depends on the matrix row
`parts_master_data`: the desk, the parts store and the auditor read, the manager writes
(ADR-262). The session guard counts this router as Dealer Administration, so a manager sets
the lists up before activation.

Mutations of an entry take If-Match on its version; every POST honours an Idempotency-Key
(the route class), claimed only after the role check has passed.
"""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.concurrency import require_if_match
from app.core.errors import NotFoundError
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import (
    ModuleCode,
    ReadModule,
    require_administration_entitlement,
    require_module_read,
    require_read,
    require_write,
)
from app.core.tenancy import require_tenant_match
from app.db import get_db
from app.parts.models.master_data import PartsReasonKind
from app.parts.schemas.master_data import (
    PartsArticleGroupCreate,
    PartsArticleGroupList,
    PartsArticleGroupRead,
    PartsArticleGroupUpdate,
    PartsReasonCreate,
    PartsReasonList,
    PartsReasonRead,
    PartsReasonUpdate,
    PartsUnitCreate,
    PartsUnitList,
    PartsUnitRead,
    PartsUnitUpdate,
)
from app.parts.services import master_data as lists
from app.platform.public import is_platform_dealership

router = APIRouter(
    tags=["parts-master-data"],
    route_class=IdempotentRoute,
    dependencies=[Depends(require_administration_entitlement(ModuleCode.AFTERSALES)), Depends(require_module_read(ReadModule.WORKSHOP))],
)

_BASE = "/dealerships/{dealership_id}/parts"
_READ = require_read("parts_master_data")
_WRITE = require_write("parts_master_data")


def guard(db: Session, dealership_id: uuid.UUID, principal: Principal) -> None:
    """The Betrieb's own and a dealer Betrieb — else 404."""

    require_tenant_match(dealership_id, principal)
    if is_platform_dealership(db, dealership_id):
        raise NotFoundError("Not found.")


def _entry_fields(entry: Any) -> dict[str, Any]:
    return {
        "id": entry.id,
        "name": entry.name,
        "name_translations": entry.name_translations or {},
        "sort_order": entry.sort_order,
        "version": entry.version,
        "created_at": entry.created_at,
    }


def _unit(entry: Any) -> PartsUnitRead:
    return PartsUnitRead(
        **_entry_fields(entry),
        takes_decimals=entry.takes_decimals,
        seed_code=entry.seed_code,
        is_sample=entry.is_sample,
    )


def _article_group(entry: Any) -> PartsArticleGroupRead:
    return PartsArticleGroupRead(
        **_entry_fields(entry),
        markup_percent=entry.markup_percent,
        may_add_without_asking=entry.may_add_without_asking,
        pairwise=entry.pairwise,
        is_default=entry.is_default,
        seed_code=entry.seed_code,
        is_sample=entry.is_sample,
    )


def _reason(entry: Any) -> PartsReasonRead:
    return PartsReasonRead(**_entry_fields(entry), kind=entry.kind)


def _create(spec: lists.ListSpec, db: Session, dealership_id: uuid.UUID, principal: Principal, body: Any) -> Any:
    guard(db, dealership_id, principal)
    fields = body.model_dump()
    entry = lists.create_entry(
        db,
        spec,
        dealership_id=dealership_id,
        actor_id=principal.user_id,
        name=fields.pop("name"),
        name_translations=fields.pop("name_translations"),
        sort_order=fields.pop("sort_order"),
        **fields,
    )
    db.commit()
    db.refresh(entry)
    return entry


def _change(
    spec: lists.ListSpec,
    db: Session,
    dealership_id: uuid.UUID,
    principal: Principal,
    entry_id: uuid.UUID,
    if_match: int,
    body: Any,
) -> Any:
    guard(db, dealership_id, principal)
    entry = lists.change_entry(
        db,
        spec,
        dealership_id=dealership_id,
        entry_id=entry_id,
        expected_version=if_match,
        actor_id=principal.user_id,
        changes={field: getattr(body, field) for field in body.model_fields_set},
    )
    db.commit()
    db.refresh(entry)
    return entry


def _delete(
    spec: lists.ListSpec, db: Session, dealership_id: uuid.UUID, principal: Principal, entry_id: uuid.UUID, if_match: int
) -> Response:
    guard(db, dealership_id, principal)
    lists.delete_entry(
        db, spec, dealership_id=dealership_id, entry_id=entry_id, expected_version=if_match, actor_id=principal.user_id
    )
    db.commit()
    return Response(status_code=204)


# --- units ------------------------------------------------------------------------------------


@router.get(f"{_BASE}/units", response_model=PartsUnitList)
def list_units(dealership_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)):
    guard(db, dealership_id, principal)
    return PartsUnitList(items=[_unit(entry) for entry in lists.list_entries(db, lists.UNITS, dealership_id=dealership_id)])


@router.post(f"{_BASE}/units", response_model=PartsUnitRead, status_code=201)
def create_unit(
    dealership_id: uuid.UUID, body: PartsUnitCreate, principal: Principal = Depends(_WRITE), db: Session = Depends(get_db)
):
    return _unit(_create(lists.UNITS, db, dealership_id, principal, body))


@router.patch(f"{_BASE}/units/{{entry_id}}", response_model=PartsUnitRead)
def update_unit(
    dealership_id: uuid.UUID,
    entry_id: uuid.UUID,
    body: PartsUnitUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    return _unit(_change(lists.UNITS, db, dealership_id, principal, entry_id, if_match, body))


@router.post(f"{_BASE}/units/{{entry_id}}/confirmation", response_model=PartsUnitRead)
def confirm_unit(
    dealership_id: uuid.UUID,
    entry_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """«Bestätigen»: a unit of the starting set stays as it is and is the Betrieb's own from
    now on (ruling 174). Confirming a unit that is no sample changes nothing."""

    guard(db, dealership_id, principal)
    entry = lists.confirm_entry(
        db,
        lists.UNITS,
        dealership_id=dealership_id,
        entry_id=entry_id,
        expected_version=if_match,
        actor_id=principal.user_id,
    )
    db.commit()
    db.refresh(entry)
    return _unit(entry)


@router.delete(f"{_BASE}/units/{{entry_id}}", status_code=204)
def delete_unit(
    dealership_id: uuid.UUID,
    entry_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """A unit the Betrieb removed does not come back (ruling 196, check 201)."""

    return _delete(lists.UNITS, db, dealership_id, principal, entry_id, if_match)


# --- article groups ---------------------------------------------------------------------------


@router.get(f"{_BASE}/article-groups", response_model=PartsArticleGroupList)
def list_article_groups(
    dealership_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)
):
    guard(db, dealership_id, principal)
    entries = lists.list_entries(db, lists.ARTICLE_GROUPS, dealership_id=dealership_id)
    return PartsArticleGroupList(items=[_article_group(entry) for entry in entries])


@router.post(f"{_BASE}/article-groups", response_model=PartsArticleGroupRead, status_code=201)
def create_article_group(
    dealership_id: uuid.UUID,
    body: PartsArticleGroupCreate,
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    return _article_group(_create(lists.ARTICLE_GROUPS, db, dealership_id, principal, body))


@router.patch(f"{_BASE}/article-groups/{{entry_id}}", response_model=PartsArticleGroupRead)
def update_article_group(
    dealership_id: uuid.UUID,
    entry_id: uuid.UUID,
    body: PartsArticleGroupUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    return _article_group(_change(lists.ARTICLE_GROUPS, db, dealership_id, principal, entry_id, if_match, body))


@router.post(f"{_BASE}/article-groups/{{entry_id}}/confirmation", response_model=PartsArticleGroupRead)
def confirm_article_group(
    dealership_id: uuid.UUID,
    entry_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """«Bestätigen»: a group of the starting set stays as it is and is the Betrieb's own from
    now on (ruling 174). Confirming a group that is no sample changes nothing."""

    guard(db, dealership_id, principal)
    entry = lists.confirm_entry(
        db,
        lists.ARTICLE_GROUPS,
        dealership_id=dealership_id,
        entry_id=entry_id,
        expected_version=if_match,
        actor_id=principal.user_id,
    )
    db.commit()
    db.refresh(entry)
    return _article_group(entry)


@router.post(f"{_BASE}/article-groups/{{entry_id}}/default", response_model=PartsArticleGroupRead)
def make_article_group_the_default(
    dealership_id: uuid.UUID,
    entry_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """«Als Standard festlegen»: this group is the one a new article proposes from now on, by the
    manager's choice, which the starting set never overrides (rulings 213, 219); the group that
    was stops being it, at a new version. Choosing the default again changes nothing; choosing a
    default that only happened (the Betrieb's first group, the copy's «Ersatzteile») marks it
    chosen, at a new version."""

    guard(db, dealership_id, principal)
    entry = lists.make_default(
        db, dealership_id=dealership_id, entry_id=entry_id, expected_version=if_match, actor_id=principal.user_id
    )
    db.commit()
    db.refresh(entry)
    return _article_group(entry)


@router.delete(f"{_BASE}/article-groups/{{entry_id}}", status_code=204)
def delete_article_group(
    dealership_id: uuid.UUID,
    entry_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    return _delete(lists.ARTICLE_GROUPS, db, dealership_id, principal, entry_id, if_match)


# --- reasons ----------------------------------------------------------------------------------


@router.get(f"{_BASE}/reasons", response_model=PartsReasonList)
def list_reasons(
    dealership_id: uuid.UUID,
    kind: PartsReasonKind | None = Query(default=None),
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    entries = lists.list_entries(db, lists.REASONS, dealership_id=dealership_id, partition=kind)
    return PartsReasonList(items=[_reason(entry) for entry in entries])


@router.post(f"{_BASE}/reasons", response_model=PartsReasonRead, status_code=201)
def create_reason(
    dealership_id: uuid.UUID, body: PartsReasonCreate, principal: Principal = Depends(_WRITE), db: Session = Depends(get_db)
):
    return _reason(_create(lists.REASONS, db, dealership_id, principal, body))


@router.patch(f"{_BASE}/reasons/{{entry_id}}", response_model=PartsReasonRead)
def update_reason(
    dealership_id: uuid.UUID,
    entry_id: uuid.UUID,
    body: PartsReasonUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    return _reason(_change(lists.REASONS, db, dealership_id, principal, entry_id, if_match, body))


@router.delete(f"{_BASE}/reasons/{{entry_id}}", status_code=204)
def delete_reason(
    dealership_id: uuid.UUID,
    entry_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    return _delete(lists.REASONS, db, dealership_id, principal, entry_id, if_match)
