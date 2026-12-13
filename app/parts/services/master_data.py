"""The parts master data of a Betrieb (KAN-963; slice 2, section 5): units, article groups
and reasons.

A name typed once with optional translations (ruling 176), a place in the list, and per list
its own fields: a unit's «takes decimals»; an article group's markup and its two ticks; a
reason's kind. Names are unique per list, ignoring case — for reasons per kind.

A unit or an article group copied from Nexotec's starting set is a **sample** until the
manager changes or confirms it (ruling 174; ADR-222, as the planner's types): a real change
ends the sample, «Bestätigen» ends it without a change. Reasons have no starting set (ruling
202).

**One article group is the default** (rulings 213, 219; section 10): a new article proposes
it. The first group of a Betrieb that has no default becomes it; `make_default` moves it; the
default is deleted only after another group was made the default — or as the Betrieb's last
group (409 `parts_article_group_is_default` otherwise). So a default exists while there are
groups. Being or not being the default is the list's, not the entry's: moving it ends no
sample.

A decimal figure is stored and audited at its column's scale: a markup typed `35.5` is
`35.50`, so a PATCH naming the stored value in another spelling changes nothing.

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

from sqlalchemy import Integer, and_, cast, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.concurrency import check_version
from app.core.errors import ConflictError, NotFoundError
from app.core.text_collation import TextSortKey
from app.core.text_fold import fold_name
from app.parts.models.article import Article
from app.parts.models.article_location import ArticleLocation
from app.parts.models.master_data import ArticleGroup, PartsReasonKind, Reason, Unit
from app.parts.models.purchase import PurchaseMovement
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
    # Whether one entry of the list is its default (`is_default`).
    has_default: bool = False


UNITS = ListSpec(Unit, "parts_unit", ("takes_decimals",), has_sample=True, article_column="unit_id")
ARTICLE_GROUPS = ListSpec(
    ArticleGroup,
    "parts_article_group",
    ("markup_percent", "may_add_without_asking", "pairwise"),
    has_sample=True,
    article_column="article_group_id",
    has_default=True,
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
    if spec.has_default:
        snapshot["isDefault"] = entry.is_default
        snapshot["defaultChosen"] = entry.default_chosen
    for field in spec.figures:
        snapshot[_camel(field)] = _plain(getattr(entry, field))
    return snapshot


def snapshot(spec: ListSpec, entry: Any) -> dict[str, Any]:
    """An entry as its audit rows show it."""

    return _audit(spec, entry)


def default_article_group(db: Session, *, dealership_id: uuid.UUID) -> ArticleGroup | None:
    """The group a new article of the Betrieb proposes (rulings 213, 219); None while the
    Betrieb has no group — or none yet made the default."""

    return db.scalar(
        select(ArticleGroup).where(ArticleGroup.tenant_id == dealership_id, ArticleGroup.is_default.is_(True))
    )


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
    if spec.has_default and default_article_group(db, dealership_id=dealership_id) is None:
        # A default exists while there are groups (section 10): the first one is it — not
        # chosen, so the starting set's «Ersatzteile» takes its place when it is copied.
        entry.is_default = True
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
    if spec is UNITS and changes.get("takes_decimals") is False and entry.takes_decimals:
        _refuse_whole_while_fractions(db, entry)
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


def _refuse_whole_while_fractions(db: Session, unit: Unit) -> None:
    """Ruling 235 (KAN-1018): «takes decimals» is turned off only while nothing in the unit holds
    a fraction — otherwise 409 `parts_unit_fractions_held` with how many articles hold one, to be
    corrected first. An article holds one in its purchase unit's content or in a shelf row's
    minimum or target. A merged article is left out: it is unchangeable, and its shelf rows moved
    to the survivor. (Stock on the shelf joins the count with KAN-965.)"""

    def fraction(column: Any) -> Any:
        return and_(column.is_not(None), cast(column, Integer) != column)

    on_a_shelf = (
        select(ArticleLocation.id)
        .where(
            ArticleLocation.article_id == Article.id,
            ArticleLocation.tenant_id == Article.tenant_id,
            or_(fraction(ArticleLocation.minimum), fraction(ArticleLocation.target)),
        )
        .exists()
    )
    held = db.scalar(
        select(func.count(Article.id)).where(
            Article.tenant_id == unit.tenant_id,
            Article.unit_id == unit.id,
            Article.merged_into_article_id.is_(None),
            or_(fraction(Article.purchase_unit_content), on_a_shelf),
        )
    )
    if held:
        raise ConflictError(
            "Articles in this unit hold a fraction; correct them before the unit takes whole numbers only.",
            details={"reason": "parts_unit_fractions_held", "field": "takesDecimals", "articles": int(held)},
        )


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


def move_default(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    to: ArticleGroup,
    actor_id: uuid.UUID | None,
    chosen: bool,
    reason: str | None = None,
    written_now: bool = False,
) -> None:
    """Makes `to` the Betrieb's default article group; the group that was stops being it in the
    same write (flushed first: the unique index allows one per Betrieb). Both rows get a new
    version and an audit row — except a row the caller wrote a moment ago (`written_now`: the
    copy's «Ersatzteile», at version 1, whose copy is audited as a whole). `chosen`: the manager made this group the default («Als Standard
    festlegen»); a default that only happened (the first group, the copy's «Ersatzteile») is
    not chosen and gives way to the starting set. The caller holds the master-data lock.
    Neither group's sample state changes: the default is the list's, not the entry's."""

    was = db.scalar(
        select(ArticleGroup)
        .where(ArticleGroup.tenant_id == dealership_id, ArticleGroup.is_default.is_(True))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if was is not None and was.id != to.id:
        was_before = _audit(ARTICLE_GROUPS, was)
        was.is_default = False
        was.default_chosen = False
        was.version += 1
        was.updated_by = actor_id
        db.flush()
        record_audit_event(
            db,
            entity_type=ARTICLE_GROUPS.entity_type,
            entity_id=was.id,
            tenant_id=dealership_id,
            action="default_moved_away",
            actor_id=actor_id,
            before=was_before,
            after=_audit(ARTICLE_GROUPS, was),
            reason=reason,
        )
    if to.is_default and to.default_chosen == chosen:
        return
    before: dict[str, Any] | None = None if written_now else _audit(ARTICLE_GROUPS, to)
    to.is_default = True
    to.default_chosen = chosen
    if not written_now:
        to.version += 1
        to.updated_by = actor_id
    db.flush()
    if before is not None:
        record_audit_event(
            db,
            entity_type=ARTICLE_GROUPS.entity_type,
            entity_id=to.id,
            tenant_id=dealership_id,
            action="make_default",
            actor_id=actor_id,
            before=before,
            after=_audit(ARTICLE_GROUPS, to),
            reason=reason,
        )


def make_default(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    entry_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
) -> ArticleGroup:
    """«Als Standard festlegen»: this article group is the one a new article proposes, by the
    manager's choice (ruling 219: the Betrieb can move the default) — a choice the starting
    set never overrides. Making the chosen default the default again changes nothing."""

    lock_master_data(db, dealership_id)
    entry = get_entry_or_404(db, ARTICLE_GROUPS, dealership_id=dealership_id, entry_id=entry_id, lock=True)
    check_version(entry.version, expected_version, entity_name="List entry")
    move_default(db, dealership_id=dealership_id, to=entry, actor_id=actor_id, chosen=True)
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
    the entry between this check and the delete. The default article group stays while the
    Betrieb has another group — 409 `parts_article_group_is_default`: another one is made the
    default first (section 10). The Betrieb's last group can go."""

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
    if spec is REASONS:
        # A write-off keeps the reason it was given (KAN-1006 PR-2): that reason stays.
        given = db.scalar(
            select(PurchaseMovement.id)
            .where(PurchaseMovement.tenant_id == dealership_id, PurchaseMovement.reason_id == entry_id)
            .limit(1)
        )
        if given is not None:
            raise ConflictError(
                "A write-off was given this reason; it cannot be deleted.", details={"reason": "parts_list_entry_in_use"}
            )
    # In use is said first: such a group cannot go whichever group is the default.
    if spec.has_default and entry.is_default:
        model = spec.model
        another = db.scalar(select(model.id).where(model.tenant_id == dealership_id, model.id != entry_id).limit(1))
        if another is not None:
            raise ConflictError(
                "This is the default article group; make another group the default first.",
                details={"reason": "parts_article_group_is_default"},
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
    "default_article_group",
    "delete_entry",
    "get_entry_or_404",
    "has_entries",
    "list_entries",
    "make_default",
    "move_default",
    "name_taken",
    "snapshot",
]
