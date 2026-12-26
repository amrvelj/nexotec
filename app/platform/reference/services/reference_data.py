"""Reference-data service layer: list_code-scoped ReferenceValue CRUD.

ReferenceList rows are seed-only for v1 (see app/models/reference_data.py) —
there is no create-a-new-list operation here, only lookup by list_code plus
create/update of the ReferenceValue rows within an existing list.
"""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.audit import record_audit_event
from app.core.errors import ConflictError, NotFoundError
from app.core.i18n import SwissLanguage
from app.core.pagination import PageParams, build_page, paginate_query
from app.platform.reference.models.reference_data import ReferenceList, ReferenceValue
from app.platform.reference.schemas.reference_data import ReferenceValueCreate, ReferenceValueUpdate

_AUDITED_FIELDS = {"label_de", "label_fr", "label_it", "label_en", "sort_order", "active"}


def _plain(value: Any) -> Any:
    return value.value if hasattr(value, "value") else value


def get_reference_list_or_404(db: Session, list_code: str) -> ReferenceList:
    ref_list = db.scalar(select(ReferenceList).where(ReferenceList.list_code == list_code))
    if ref_list is None:
        raise NotFoundError(f"Reference list '{list_code}' was not found.")
    return ref_list


def get_active_reference_value_codes(db: Session, list_code: str) -> set[str] | None:
    """Every *active* ``value_code`` in ``list_code``, resolved in one query,
    or ``None`` when the list itself does not exist.

    The ``None`` case matters to callers in other contexts: a missing list is
    a deployment fault (the seed migration has not run on this branch head),
    not a client error, and must not be turned into a 404/422 on the caller's
    own endpoint. The one exception is resolving a vehicle mapping gap
    (KAN-77): there the list code is a stored provider code group, and a
    legacy group with no list is a refusal (409) the admin can read, not a
    fault. A value that is present but ``active = false`` is simply
    absent from the returned set — deactivated codes are rejected on new
    writes while rows that already reference them stay readable.
    """

    ref_list = db.scalar(select(ReferenceList).where(ReferenceList.list_code == list_code))
    if ref_list is None:
        return None
    rows = db.scalars(
        select(ReferenceValue.value_code).where(
            ReferenceValue.list_id == ref_list.id, ReferenceValue.active.is_(True)
        )
    )
    return set(rows)


def get_reference_value_label(db: Session, *, list_code: str, value_code: str, language: SwissLanguage) -> str | None:
    """One code's label in ``language`` for a text the server writes itself
    (KAN-1310: the listing text's prompt; KAN-1329: the country of a buyer who
    lives abroad, on a Sales document); a retired value keeps its label.
    ``None`` when the list holds no such code — the caller says what then."""

    value = db.scalar(
        select(ReferenceValue)
        .join(ReferenceList, ReferenceList.id == ReferenceValue.list_id)
        .where(ReferenceList.list_code == list_code, ReferenceValue.value_code == value_code)
    )
    if value is None:
        return None
    labels = {
        SwissLanguage.DE: value.label_de,
        SwissLanguage.FR: value.label_fr,
        SwissLanguage.IT: value.label_it,
        SwissLanguage.EN: value.label_en,
    }
    return labels[language] or None


def get_reference_value_or_404(db: Session, *, list_id: uuid.UUID, value_code: str) -> ReferenceValue:
    value = db.scalar(
        select(ReferenceValue)
        .options(joinedload(ReferenceValue.list))
        .where(ReferenceValue.list_id == list_id, ReferenceValue.value_code == value_code)
    )
    if value is None:
        raise NotFoundError(f"Reference value '{value_code}' was not found.")
    return value


def list_reference_values(
    db: Session, *, list_id: uuid.UUID, active: bool | None, params: PageParams
) -> tuple[list[ReferenceValue], str | None]:
    stmt = select(ReferenceValue).options(joinedload(ReferenceValue.list)).where(ReferenceValue.list_id == list_id)
    if active is not None:
        stmt = stmt.where(ReferenceValue.active == active)
    stmt = paginate_query(stmt, model=ReferenceValue, params=params)
    rows = list(db.scalars(stmt).all())
    return build_page(rows, params)


def list_reference_values_by_list(
    db: Session, list_codes: list[str]
) -> tuple[list[tuple[str, list[ReferenceValue]]], list[str]]:
    """Every value of each list in ``list_codes``, retired ones included,
    ordered by the list's own ``sort_order`` — two queries whatever the number
    of lists (KAN-940). Returns ``(list_code, values)`` in the order asked,
    and the codes no list carries, also in the order asked."""

    lists = {
        ref_list.list_code: ref_list
        for ref_list in db.scalars(select(ReferenceList).where(ReferenceList.list_code.in_(list_codes)))
    }
    by_list: dict[uuid.UUID, list[ReferenceValue]] = {ref_list.id: [] for ref_list in lists.values()}
    if by_list:
        rows = db.scalars(
            select(ReferenceValue)
            .options(joinedload(ReferenceValue.list))
            .where(ReferenceValue.list_id.in_(list(by_list)))
            .order_by(ReferenceValue.sort_order, ReferenceValue.id)
        )
        for value in rows:
            by_list[value.list_id].append(value)
    found = [(code, by_list[lists[code].id]) for code in list_codes if code in lists]
    unknown = [code for code in list_codes if code not in lists]
    return found, unknown


def create_reference_value(
    db: Session, *, ref_list: ReferenceList, data: ReferenceValueCreate, actor_id: uuid.UUID
) -> ReferenceValue:
    value = ReferenceValue(
        list_id=ref_list.id,
        value_code=data.value_code,
        label_de=data.label_de,
        label_fr=data.label_fr,
        label_it=data.label_it,
        label_en=data.label_en,
        sort_order=data.sort_order,
        active=data.active,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(value)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            f"Reference value '{data.value_code}' already exists in list '{ref_list.list_code}'.",
            details={"listCode": ref_list.list_code, "valueCode": data.value_code},
        ) from exc

    record_audit_event(
        db,
        entity_type="reference_value",
        entity_id=value.id,
        tenant_id=None,
        action="create",
        actor_id=actor_id,
        after={
            "list_code": ref_list.list_code,
            "value_code": value.value_code,
            "label_de": value.label_de,
            "label_fr": value.label_fr,
            "label_it": value.label_it,
            "label_en": value.label_en,
            "sort_order": value.sort_order,
            "active": value.active,
        },
    )
    db.commit()
    db.refresh(value)
    return value


def update_reference_value(
    db: Session, *, value: ReferenceValue, data: ReferenceValueUpdate, actor_id: uuid.UUID
) -> ReferenceValue:
    changes = data.model_dump(exclude_unset=True)

    before: dict[str, Any] = {}
    after: dict[str, Any] = {}

    for field, new_value in changes.items():
        current = getattr(value, field)
        if current == new_value:
            continue
        if field in _AUDITED_FIELDS:
            before[field] = _plain(current)
            after[field] = _plain(new_value)
        setattr(value, field, new_value)

    value.updated_by = actor_id
    value.version += 1

    if before or after:
        record_audit_event(
            db,
            entity_type="reference_value",
            entity_id=value.id,
            tenant_id=None,
            action="update",
            actor_id=actor_id,
            before=before or None,
            after=after or None,
        )

    db.commit()
    db.refresh(value)
    return value
