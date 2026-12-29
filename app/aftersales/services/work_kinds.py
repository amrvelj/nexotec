"""The kinds of work (KAN-1389, AS6-01; build slice 6, section 3.1 «typed by hand», ruling 31;
ADR-517).

A short list the Betrieb keeps in Verwaltung → Werkstatt beside the service catalogue (A-RULE-0;
the data is Aftersales', the screen comes with its own ticket): each entry a name typed once, with
an optional translation per language (ruling 176), and the three needs (`work_needs`). The advisor
picks one on a job typed by hand and the job takes its needs as a copy (`job_needs.pick_work_kind`,
check 603).

The kind is the aggregate (`version`, If-Match on every change and on the delete); a change is a
PUT of the whole kind. Names are unique per Betrieb, ignoring case (`fold_name`, as every named
list of a Betrieb is; 409 `planning_list_entry_name_taken`), checked under the catalogue's lock.
A kind no longer wanted is deleted: a job keeps the copy it took and the name it was picked under.
Nexotec ships none — its needs name the Betrieb's own planner lists (ADR-517). Every write is
audited (`service_work_kind`); writes commit here.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.aftersales.models.work_needs import ServiceWorkKind, ServiceWorkKindQualification
from app.aftersales.services import work_needs
from app.aftersales.services.catalogue_lock import lock_catalogue
from app.aftersales.services.work_needs import NeedSet, NeedsInput
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import ConflictError, NotFoundError
from app.core.text_collation import TextSortKey
from app.core.text_fold import fold_name

ENTITY_TYPE = "service_work_kind"


def list_work_kinds(db: Session, *, dealership_id: uuid.UUID) -> list[ServiceWorkKind]:
    return list(db.scalars(
        select(ServiceWorkKind)
        .where(ServiceWorkKind.tenant_id == dealership_id)
        .order_by(TextSortKey(ServiceWorkKind.name), ServiceWorkKind.id)
    ))


def get_work_kind_or_404(
    db: Session, *, dealership_id: uuid.UUID, work_kind_id: uuid.UUID, lock: bool = False
) -> ServiceWorkKind:
    stmt = select(ServiceWorkKind).where(
        ServiceWorkKind.id == work_kind_id, ServiceWorkKind.tenant_id == dealership_id
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    kind = db.scalar(stmt)
    if kind is None:
        raise NotFoundError(f"Kind of work {work_kind_id} was not found.")
    return kind


def needs_of_kinds(db: Session, kinds: list[ServiceWorkKind]) -> dict[uuid.UUID, NeedSet]:
    rows = work_needs.qualification_rows(
        db, ServiceWorkKindQualification, ServiceWorkKindQualification.work_kind_id, [kind.id for kind in kinds]
    )
    return {kind.id: work_needs.stored(kind, rows[kind.id]) for kind in kinds}


def needs_of(db: Session, kind: ServiceWorkKind) -> NeedSet:
    return needs_of_kinds(db, [kind])[kind.id]


def _clean(name: str, translations: Mapping[Any, str] | None) -> tuple[str, dict[str, str] | None]:
    """The schema checked length and languages; whitespace is folded, an empty translation dropped."""

    cleaned = {
        str(getattr(language, "value", language)): " ".join(value.split())
        for language, value in sorted((translations or {}).items(), key=lambda item: str(item[0]))
    }
    return " ".join(name.split()), {code: value for code, value in cleaned.items() if value} or None


def _refuse_taken(db: Session, dealership_id: uuid.UUID, name: str, other_than: uuid.UUID | None) -> None:
    folded = fold_name(name)
    for kind in list_work_kinds(db, dealership_id=dealership_id):
        if kind.id != other_than and fold_name(kind.name) == folded:
            raise ConflictError(
                "The kinds of work already have one of this name.",
                details={"reason": "planning_list_entry_name_taken"},
            )


def _snapshot(kind: ServiceWorkKind, needs: NeedSet) -> dict[str, Any]:
    return {"name": kind.name, "nameTranslations": kind.name_translations, **work_needs.snapshot(needs)}


def _write_needs(db: Session, kind: ServiceWorkKind, needs: NeedSet, actor_id: uuid.UUID | None) -> None:
    work_needs.write(
        db, owner=kind, tenant_id=kind.tenant_id, needs=needs, model=ServiceWorkKindQualification,
        owner_column=ServiceWorkKindQualification.work_kind_id, actor_id=actor_id, now=utcnow(),
    )


def create_work_kind(
    db: Session, *, dealership_id: uuid.UUID, actor_id: uuid.UUID | None, name: str,
    name_translations: Mapping[Any, str] | None, needs: NeedsInput,
) -> ServiceWorkKind:
    cleaned, translations = _clean(name, name_translations)
    resolved = work_needs.resolve(db, dealership_id=dealership_id, data=needs)
    lock_catalogue(db, dealership_id)
    _refuse_taken(db, dealership_id, cleaned, None)
    kind = ServiceWorkKind(
        tenant_id=dealership_id, name=cleaned, name_translations=translations, created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(kind)
    db.flush()
    _write_needs(db, kind, resolved, actor_id)
    record_audit_event(
        db, entity_type=ENTITY_TYPE, entity_id=kind.id, tenant_id=dealership_id, action="create",
        actor_id=actor_id, after=_snapshot(kind, resolved),
    )
    db.commit()
    return kind


def change_work_kind(
    db: Session, *, dealership_id: uuid.UUID, work_kind_id: uuid.UUID, expected_version: int,
    actor_id: uuid.UUID | None, name: str, name_translations: Mapping[Any, str] | None, needs: NeedsInput,
) -> ServiceWorkKind:
    """The whole kind (If-Match). A write that changes nothing writes nothing. No job changes: each
    keeps the copy it took (section 3.1)."""

    cleaned, translations = _clean(name, name_translations)
    lock_catalogue(db, dealership_id)
    kind = get_work_kind_or_404(db, dealership_id=dealership_id, work_kind_id=work_kind_id, lock=True)
    check_version(kind.version, expected_version, entity_name="Kind of work")
    resolved = work_needs.resolve(db, dealership_id=dealership_id, data=needs)
    _refuse_taken(db, dealership_id, cleaned, kind.id)
    before = _snapshot(kind, needs_of(db, kind))
    kind.name, kind.name_translations = cleaned, translations
    after = _snapshot(kind, resolved)
    if after == before:
        db.commit()
        return kind
    _write_needs(db, kind, resolved, actor_id)
    kind.version += 1
    kind.updated_by, kind.updated_at = actor_id, utcnow()
    record_audit_event(
        db, entity_type=ENTITY_TYPE, entity_id=kind.id, tenant_id=dealership_id, action="update",
        actor_id=actor_id, before=before, after=after,
    )
    db.commit()
    return kind


def delete_work_kind(
    db: Session, *, dealership_id: uuid.UUID, work_kind_id: uuid.UUID, expected_version: int,
    actor_id: uuid.UUID | None,
) -> None:
    lock_catalogue(db, dealership_id)
    kind = get_work_kind_or_404(db, dealership_id=dealership_id, work_kind_id=work_kind_id, lock=True)
    check_version(kind.version, expected_version, entity_name="Kind of work")
    before = _snapshot(kind, needs_of(db, kind))
    db.execute(delete(ServiceWorkKindQualification).where(ServiceWorkKindQualification.work_kind_id == kind.id))
    db.delete(kind)
    db.flush()
    record_audit_event(
        db, entity_type=ENTITY_TYPE, entity_id=work_kind_id, tenant_id=dealership_id, action="delete",
        actor_id=actor_id, before=before,
    )
    db.commit()
