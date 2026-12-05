"""The parts master data of a Betrieb (KAN-963; slice 2, section 5): units, article groups
and reasons.

A name typed once with optional translations (ruling 176), a place in the list, and per list
its own fields: a unit's «takes decimals»; an article group's markup and its two ticks; a
reason's kind. Names are unique per list, ignoring case — for reasons per kind.

A unit copied from Nexotec's starting set is a **sample** until the manager changes or
confirms it (ruling 174; ADR-222, as the planner's types): a real change ends the sample,
«Bestätigen» ends it without a change. Article groups and reasons have no starting set.

A decimal figure is stored and audited at its column's scale: a markup typed `35.5` is
`35.50`, so a PATCH naming the stored value in another spelling changes nothing.

Nothing uses an entry before the article exists (the next pull request of KAN-963): until
then every entry can be deleted. The refusal for an entry in use arrives with the article.

A name is unique in its list ignoring case: compared on the model's `name_key`, the name
folded in Python, so the rule does not depend on the database's ctype — the unique indexes
stand on the same key, for a writer that bypasses the lock.

The caller checks the role and the Betrieb (the API: matrix row `parts_master_data`, tenant
match, the `aftersales` module) and commits. Every write is audited and takes the Betrieb's
master-data lock first.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.concurrency import check_version
from app.core.errors import ConflictError, NotFoundError
from app.core.text_collation import TextSortKey
from app.parts.models.article import Article
from app.parts.models.master_data import ArticleGroup, PartsReasonKind, Reason, Unit, fold_name
from app.parts.services.locks import lock_master_data


@dataclass(frozen=True)
class ListSpec:
    """What differs between the three lists."""

    model: Any
    entity_type: str
    # The fields of this list beyond name, translations and sort order.
    figures: tuple[str, ...]
    # The field that splits the list into lists of their own (a reason's kind), or None.
    partition: str | None = None
    # Whether the list has a starting set, so an entry can be Nexotec's sample.
    has_sample: bool = False
    # The article's column that names an entry of this list, or None: an entry an article
    # names cannot be deleted.
    article_column: str | None = None


UNITS = ListSpec(Unit, "parts_unit", ("takes_decimals",), has_sample=True, article_column="unit_id")
ARTICLE_GROUPS = ListSpec(
    ArticleGroup,
    "parts_article_group",
    ("markup_percent", "may_add_without_asking", "pairwise"),
    article_column="article_group_id",
)
REASONS = ListSpec(Reason, "parts_reason", (), partition="kind")

_BASE_FIELDS = ("name", "name_translations", "sort_order")
# Not nullable: an explicit null in a PATCH leaves them as they are.
_NEVER_NULL = frozenset({"sort_order", "takes_decimals", "may_add_without_asking", "pairwise"})
# Decimal figures and the scale their column stores.
_SCALE = {"markup_percent": Decimal("0.01")}


def _at_scale(field: str, value: Any) -> Any:
    """A decimal figure as its column stores it (the API has refused more decimals). A zero
    carries no sign: `-0` is the `0.00` the column answers with."""

    if value is None or field not in _SCALE:
        return value
    return Decimal(value).quantize(_SCALE[field]) + Decimal(0)


def clean_name(name: str) -> str:
    return " ".join(name.split())


def clean_translations(translations: dict[Any, str] | None) -> dict[str, str] | None:
    """Only the languages given (ruling 176); an empty one is dropped."""

    if not translations:
        return None
    cleaned = {str(getattr(language, "value", language)): clean_name(text or "") for language, text in translations.items()}
    return {language: text for language, text in sorted(cleaned.items()) if text} or None


def list_entries(db: Session, spec: ListSpec, *, dealership_id: uuid.UUID, partition: Any = None) -> list[Any]:
    model = spec.model
    stmt = select(model).where(model.tenant_id == dealership_id)
    if spec.partition is not None and partition is not None:
        stmt = stmt.where(getattr(model, spec.partition) == partition)
    return list(db.scalars(stmt.order_by(model.sort_order, TextSortKey(model.name), model.id)))


def get_entry_or_404(
    db: Session, spec: ListSpec, *, dealership_id: uuid.UUID, entry_id: uuid.UUID, lock: bool = False
) -> Any:
    model = spec.model
    stmt = select(model).where(model.id == entry_id, model.tenant_id == dealership_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    entry = db.scalar(stmt)
    if entry is None:
        raise NotFoundError("The list entry was not found.")
    return entry


def has_entries(db: Session, spec: ListSpec, *, dealership_id: uuid.UUID) -> bool:
    model = spec.model
    return db.scalar(select(model.id).where(model.tenant_id == dealership_id).limit(1)) is not None


def _camel(field: str) -> str:
    head, *rest = field.split("_")
    return head + "".join(part.title() for part in rest)


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    return getattr(value, "value", value)


def _audit(spec: ListSpec, entry: Any) -> dict[str, Any]:
    snapshot: dict[str, Any] = {
        "name": entry.name,
        "nameTranslations": entry.name_translations,
        "sortOrder": entry.sort_order,
    }
    if spec.partition is not None:
        snapshot[_camel(spec.partition)] = _plain(getattr(entry, spec.partition))
    if spec.has_sample:
        snapshot["seedCode"] = entry.seed_code
        snapshot["isSample"] = entry.is_sample
    for field in spec.figures:
        snapshot[_camel(field)] = _plain(getattr(entry, field))
    return snapshot


def name_taken(
    db: Session,
    spec: ListSpec,
    dealership_id: uuid.UUID,
    name: str,
    *,
    partition: Any = None,
    other_than: uuid.UUID | None = None,
) -> bool:
    """The Betrieb's list already has an entry of this (cleaned) name, ignoring case."""

    model = spec.model
    stmt = select(model.id).where(model.tenant_id == dealership_id, model.name_key == fold_name(name))
    if spec.partition is not None:
        stmt = stmt.where(getattr(model, spec.partition) == partition)
    if other_than is not None:
        stmt = stmt.where(model.id != other_than)
    return db.scalar(stmt.limit(1)) is not None


def _name_taken() -> ConflictError:
    return ConflictError(
        "The list already has an entry of this name.", details={"reason": "parts_list_entry_name_taken"}
    )


def create_entry(
    db: Session,
    spec: ListSpec,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    name: str,
    name_translations: dict[Any, str] | None = None,
    sort_order: int = 0,
    **fields: Any,
) -> Any:
    allowed = set(spec.figures) | ({spec.partition} if spec.partition else set())
    unknown = set(fields) - allowed
    if unknown:
        raise TypeError(f"{spec.entity_type} has no {sorted(unknown)}")
    cleaned = clean_name(name)
    lock_master_data(db, dealership_id)
    partition = fields.get(spec.partition) if spec.partition else None
    if name_taken(db, spec, dealership_id, cleaned, partition=partition):
        raise _name_taken()
    entry = spec.model(
        tenant_id=dealership_id,
        name=cleaned,
        name_translations=clean_translations(name_translations),
        sort_order=sort_order,
        created_by=actor_id,
        updated_by=actor_id,
        **{field: _at_scale(field, value) for field, value in fields.items()},
    )
    db.add(entry)
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError:
        # The unique index, for a writer that bypassed the lock.
        raise _name_taken() from None
    record_audit_event(
        db,
        entity_type=spec.entity_type,
        entity_id=entry.id,
        tenant_id=dealership_id,
        action="create",
        actor_id=actor_id,
        after=_audit(spec, entry),
    )
    return entry


def change_entry(
    db: Session,
    spec: ListSpec,
    *,
    dealership_id: uuid.UUID,
    entry_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
    changes: dict[str, Any],
) -> Any:
    """Applies the fields in `changes` (the PATCH's fields set). A reason keeps its kind. A
    PATCH that changes nothing writes nothing; one that changes a sample ends the sample."""

    unknown = set(changes) - set(_BASE_FIELDS) - set(spec.figures)
    if unknown:
        raise TypeError(f"{spec.entity_type} has no {sorted(unknown)}")
    lock_master_data(db, dealership_id)
    entry = get_entry_or_404(db, spec, dealership_id=dealership_id, entry_id=entry_id, lock=True)
    check_version(entry.version, expected_version, entity_name="List entry")
    before = _audit(spec, entry)
    for field, value in changes.items():
        if field == "name":
            if value is None:
                continue
            value = clean_name(value)
            partition = getattr(entry, spec.partition) if spec.partition else None
            if name_taken(db, spec, dealership_id, value, partition=partition, other_than=entry.id):
                raise _name_taken()
        elif field == "name_translations":
            value = clean_translations(value)
        elif field in _NEVER_NULL and value is None:
            continue
        setattr(entry, field, _at_scale(field, value))
    if _audit(spec, entry) == before:
        return entry
    if spec.has_sample:
        entry.is_sample = False
    entry.version += 1
    entry.updated_by = actor_id
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError:
        raise _name_taken() from None
    record_audit_event(
        db,
        entity_type=spec.entity_type,
        entity_id=entry.id,
        tenant_id=dealership_id,
        action="update",
        actor_id=actor_id,
        before=before,
        after=_audit(spec, entry),
    )
    return entry


def confirm_entry(
    db: Session,
    spec: ListSpec,
    *,
    dealership_id: uuid.UUID,
    entry_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
) -> Any:
    """«Bestätigen»: the manager keeps a sample as it is — it becomes the Betrieb's own entry.
    Confirming an entry that is no sample changes nothing."""

    if not spec.has_sample:
        raise TypeError(f"{spec.entity_type} has no samples")
    lock_master_data(db, dealership_id)
    entry = get_entry_or_404(db, spec, dealership_id=dealership_id, entry_id=entry_id, lock=True)
    check_version(entry.version, expected_version, entity_name="List entry")
    if not entry.is_sample:
        return entry
    before = _audit(spec, entry)
    entry.is_sample = False
    entry.version += 1
    entry.updated_by = actor_id
    db.flush()
    record_audit_event(
        db,
        entity_type=spec.entity_type,
        entity_id=entry.id,
        tenant_id=dealership_id,
        action="confirm",
        actor_id=actor_id,
        before=before,
        after=_audit(spec, entry),
    )
    return entry


def delete_entry(
    db: Session,
    spec: ListSpec,
    *,
    dealership_id: uuid.UUID,
    entry_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
) -> None:
    """Deletes an entry nothing uses. A unit or an article group an article names stays —
    409 `parts_list_entry_in_use`; every article write holds the same lock, so none can name
    the entry between this check and the delete."""

    lock_master_data(db, dealership_id)
    entry = get_entry_or_404(db, spec, dealership_id=dealership_id, entry_id=entry_id, lock=True)
    check_version(entry.version, expected_version, entity_name="List entry")
    if spec.article_column is not None:
        named = db.scalar(
            select(Article.id)
            .where(Article.tenant_id == dealership_id, getattr(Article, spec.article_column) == entry_id)
            .limit(1)
        )
        if named is not None:
            raise ConflictError(
                "An article uses this entry; it cannot be deleted.", details={"reason": "parts_list_entry_in_use"}
            )
    before = _audit(spec, entry)
    db.delete(entry)
    db.flush()
    record_audit_event(
        db,
        entity_type=spec.entity_type,
        entity_id=entry_id,
        tenant_id=dealership_id,
        action="delete",
        actor_id=actor_id,
        before=before,
    )


__all__ = [
    "ARTICLE_GROUPS",
    "REASONS",
    "UNITS",
    "ListSpec",
    "PartsReasonKind",
    "change_entry",
    "confirm_entry",
    "create_entry",
    "delete_entry",
    "get_entry_or_404",
    "has_entries",
    "list_entries",
    "name_taken",
]
