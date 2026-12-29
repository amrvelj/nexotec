"""The garage's own kinds of due date (KAN-1529, AS11-01; build slice 11, section 3.1; decision
F-10; ADR-516).

| What happens | Result | Refused when |
| --- | --- | --- |
| A kind is added: a name as typed, a name per language, months, kilometres | Active; offered for a new due date | The name is empty, too long or another kind's of this Betrieb (case ignored); a language is none of Nexotec's; months or kilometres out of range |
| A kind is changed (If-Match on its version) | New due dates get the new interval; no due date that exists changes | As when added; an old version (409) |
| A kind is switched off | Offered for no new due date; every due date that has it stays (check 1210) | – |

A kind is never deleted (3.1): there is no route for it. The four fixed kinds are `DueKind`'s
members, not rows, and are neither added, changed nor switched off here.

The caller (the API) checks the role, the Betrieb and the module. Every write is audited and
commits here; a change that changes nothing writes nothing.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.aftersales.models.due_date import (
    KIND_NAME_LENGTH,
    MAX_KIND_KILOMETRES,
    MAX_KIND_MONTHS,
    ServiceDueKind,
)
from app.aftersales.services.service_order import advisory_lock
from app.core.audit import record_audit_event
from app.core.concurrency import check_version
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.i18n import SwissLanguage
from app.core.text_collation import TextSortKey

ENTITY_TYPE = "service_due_kind"
_LANGUAGES = frozenset(language.value for language in SwissLanguage)
_UNSET: Any = object()


@dataclass(frozen=True)
class KindInput:
    """A kind as typed. On a change, a field left `_UNSET` keeps its value."""

    name: Any = _UNSET
    name_translations: Any = _UNSET
    months: Any = _UNSET
    kilometres: Any = _UNSET
    is_active: Any = _UNSET


UNSET = _UNSET


def _clean(value: str | None) -> str:
    return " ".join((value or "").split())


def _clean_name(name: str | None) -> str:
    cleaned = _clean(name)
    if not cleaned:
        raise UnprocessableEntityError(
            "A kind of due date needs a name.", details={"reason": "service_due_kind_name_required"}
        )
    if len(cleaned) > KIND_NAME_LENGTH:
        raise UnprocessableEntityError(
            f"A kind's name has at most {KIND_NAME_LENGTH} characters.",
            details={"reason": "service_due_kind_name_too_long"},
        )
    return cleaned


def _clean_translations(translations: dict[str, str] | None) -> dict[str, str] | None:
    """Only the languages given; an empty one is dropped."""

    if not translations:
        return None
    cleaned: dict[str, str] = {}
    for language, value in sorted(translations.items()):
        code = str(getattr(language, "value", language))
        if code not in _LANGUAGES:
            raise UnprocessableEntityError(
                f"{code!r} is no language of Nexotec.", details={"reason": "service_due_kind_name_language"}
            )
        name = _clean(value)
        if len(name) > KIND_NAME_LENGTH:
            raise UnprocessableEntityError(
                f"A kind's name has at most {KIND_NAME_LENGTH} characters.",
                details={"reason": "service_due_kind_name_too_long"},
            )
        if name:
            cleaned[code] = name
    return cleaned or None


def _check_interval(months: int | None, kilometres: int | None) -> None:
    if months is not None and not 0 < months <= MAX_KIND_MONTHS:
        raise UnprocessableEntityError(
            f"A kind's months lie between 1 and {MAX_KIND_MONTHS}.",
            details={"reason": "service_due_kind_months_out_of_range", "field": "months"},
        )
    if kilometres is not None and not 0 < kilometres <= MAX_KIND_KILOMETRES:
        raise UnprocessableEntityError(
            f"A kind's kilometres lie between 1 and {MAX_KIND_KILOMETRES}.",
            details={"reason": "service_due_kind_kilometres_out_of_range", "field": "kilometres"},
        )


def _lock_kinds(db: Session, dealership_id: uuid.UUID) -> None:
    advisory_lock(db, f"aftersales.due_kinds:{dealership_id}")


def _refuse_name_taken(db: Session, dealership_id: uuid.UUID, name: str, *, other_than: uuid.UUID | None) -> None:
    stmt = select(ServiceDueKind.id).where(
        ServiceDueKind.tenant_id == dealership_id, func.lower(ServiceDueKind.name) == name.lower()
    )
    if other_than is not None:
        stmt = stmt.where(ServiceDueKind.id != other_than)
    if db.scalar(stmt.limit(1)) is not None:
        raise ConflictError(
            f"This business already has a kind of due date named «{name}».",
            details={"reason": "service_due_kind_name_taken"},
        )


def snapshot(kind: ServiceDueKind) -> dict[str, Any]:
    return {
        "name": kind.name,
        "nameTranslations": kind.name_translations,
        "months": kind.months,
        "kilometres": kind.kilometres,
        "isActive": kind.is_active,
    }


# --- reads ------------------------------------------------------------------------------------


def list_kinds(db: Session, *, dealership_id: uuid.UUID, active_only: bool = False) -> list[ServiceDueKind]:
    stmt = select(ServiceDueKind).where(ServiceDueKind.tenant_id == dealership_id)
    if active_only:
        stmt = stmt.where(ServiceDueKind.is_active.is_(True))
    return list(db.scalars(stmt.order_by(TextSortKey(ServiceDueKind.name), ServiceDueKind.id)))


def get_kind_or_404(db: Session, *, dealership_id: uuid.UUID, kind_id: uuid.UUID, lock: bool = False) -> ServiceDueKind:
    """The Betrieb's own kind; another Betrieb's is «not found» (rule 7)."""

    stmt = select(ServiceDueKind).where(ServiceDueKind.id == kind_id, ServiceDueKind.tenant_id == dealership_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    kind = db.scalar(stmt)
    if kind is None:
        raise NotFoundError(f"Kind of due date {kind_id} was not found.")
    return kind


# --- writes -----------------------------------------------------------------------------------


def create_kind(
    db: Session, *, dealership_id: uuid.UUID, actor_id: uuid.UUID | None, data: KindInput
) -> ServiceDueKind:
    name = _clean_name(data.name if data.name is not _UNSET else None)
    translations = _clean_translations(data.name_translations if data.name_translations is not _UNSET else None)
    months = data.months if data.months is not _UNSET else None
    kilometres = data.kilometres if data.kilometres is not _UNSET else None
    _check_interval(months, kilometres)
    _lock_kinds(db, dealership_id)
    _refuse_name_taken(db, dealership_id, name, other_than=None)
    kind = ServiceDueKind(
        tenant_id=dealership_id,
        name=name,
        name_translations=translations,
        months=months,
        kilometres=kilometres,
        is_active=data.is_active if data.is_active is not _UNSET else True,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(kind)
    db.flush()
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=kind.id,
        tenant_id=dealership_id,
        action="service_due_kind_created",
        actor_id=actor_id,
        after=snapshot(kind),
    )
    db.commit()
    db.refresh(kind)
    return kind


def change_kind(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    kind_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
    data: KindInput,
) -> ServiceDueKind:
    """The fields sent, with If-Match on the kind's version. Switching it off (`is_active` false)
    touches no due date (check 1210)."""

    _lock_kinds(db, dealership_id)
    kind = get_kind_or_404(db, dealership_id=dealership_id, kind_id=kind_id, lock=True)
    check_version(kind.version, expected_version, entity_name="Kind of due date")
    before = snapshot(kind)
    if data.name is not _UNSET:
        name = _clean_name(data.name)
        _refuse_name_taken(db, dealership_id, name, other_than=kind.id)
        kind.name = name
    if data.name_translations is not _UNSET:
        kind.name_translations = _clean_translations(data.name_translations)
    months = kind.months if data.months is _UNSET else data.months
    kilometres = kind.kilometres if data.kilometres is _UNSET else data.kilometres
    _check_interval(months, kilometres)
    kind.months, kind.kilometres = months, kilometres
    if data.is_active is not _UNSET:
        kind.is_active = bool(data.is_active)
    after = snapshot(kind)
    if after == before:
        db.rollback()
        return get_kind_or_404(db, dealership_id=dealership_id, kind_id=kind_id)
    kind.version += 1
    kind.updated_by = actor_id
    action = "service_due_kind_changed"
    if before["isActive"] != after["isActive"]:
        action = "service_due_kind_switched_on" if after["isActive"] else "service_due_kind_switched_off"
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=kind.id,
        tenant_id=dealership_id,
        action=action,
        actor_id=actor_id,
        before=before,
        after=after,
    )
    db.commit()
    db.refresh(kind)
    return kind
