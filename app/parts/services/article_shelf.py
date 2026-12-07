"""Where a stock article is kept (KAN-963; Aftersales build slice 2, sections 3.1 «A stock
article» and 5; ADR-267 (6); check 197).

«A stock article has per location one storage place, as a typed text, a minimum and a target,
and can have a preferred supplier. Minimum and target are not negative, the target is not below
the minimum, and a save never wipes them.»

- **A shelf row is a stock article kept at a location**, so it always has a storage place: a
  row cannot be made without one and the place cannot be emptied (422
  `parts_storage_place_required`).
- **Minimum and target** are levels in the article's stock unit: zero or above, whole where
  the unit takes no decimals, none when not set («no minimum: no stock suggestion», section
  5). The target is not below the minimum (422 `parts_target_below_minimum`).
- **A save names what it changes.** A field the request does not name is left as it was —
  minimum and target among them; a field named with nothing clears it (the storage place
  aside).
- **The preferred supplier** is named by his contact and kept as Parts' own supplier row
  (ADR-267 (1)); one named anew must be a business holding the role today, one that stands is
  not asked about again.

Nothing reads minimum, target, storage place or preferred supplier before the shelf itself
arrives (KAN-965). The caller holds the locks of `locks.py` — the contacts of the suppliers
named, the Betrieb's master-data lock, the article's row.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, UnprocessableEntityError
from app.parts.models.article import Article
from app.parts.models.article_location import ArticleLocation, PartsLocation
from app.parts.models.master_data import Unit
from app.parts.models.supplier import Supplier
from app.parts.services import field_rules
from app.parts.services.locations import ensure_location_row
from app.parts.services.suppliers import ensure_supplier_row

SHELF_FIELDS = ("storage_place", "minimum", "target", "preferred_supplier_contact_id")
_LEVELS = ("minimum", "target")


@dataclass(frozen=True)
class ShelfChange:
    """One location's shelf data as a request names it: only the fields it names."""

    location_id: uuid.UUID
    fields: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ShelfRow:
    row: ArticleLocation
    location: PartsLocation
    preferred_supplier: Supplier | None


def _refuse(reason: str, message: str, **details: Any) -> UnprocessableEntityError:
    return UnprocessableEntityError(message, details={"reason": reason, **details})


def shelf_rows(db: Session, article_id: uuid.UUID) -> list[ShelfRow]:
    rows = db.execute(
        select(ArticleLocation, PartsLocation, Supplier)
        .join(PartsLocation, PartsLocation.id == ArticleLocation.parts_location_id)
        .outerjoin(Supplier, Supplier.id == ArticleLocation.preferred_supplier_id)
        .where(ArticleLocation.article_id == article_id)
        .order_by(ArticleLocation.id)
    )
    return [ShelfRow(row=row, location=location, preferred_supplier=supplier) for row, location, supplier in rows]


def contacts_named(changes: Sequence[ShelfChange]) -> set[uuid.UUID]:
    """The supplier contacts a write of `changes` may lock — taken before every other lock."""

    return {
        contact_id
        for change in changes
        if (contact_id := change.fields.get("preferred_supplier_contact_id")) is not None
    }


def _storage_place(value: Any, *, field_name: str) -> str:
    place = " ".join(value.split()) if isinstance(value, str) else ""
    if not place:
        raise _refuse("parts_storage_place_required", "A stock article has a storage place.", field=field_name)
    return place


def check_levels(row: ArticleLocation, unit: Unit, *, item: int, prefix: str = "locations") -> None:
    """The row's minimum and target against the article's unit, and against each other."""

    for name in _LEVELS:
        level: Decimal | None = getattr(row, name)
        if level is not None:
            setattr(
                row,
                name,
                field_rules.check_level(level, takes_decimals=unit.takes_decimals, field=f"{prefix}.{item}.{name}"),
            )
    if row.minimum is not None and row.target is not None and row.target < row.minimum:
        raise _refuse(
            "parts_target_below_minimum",
            "The target is not below the minimum.",
            field=f"{prefix}.{item}.target",
            minimum=format(row.minimum, "f"),
            target=format(row.target, "f"),
        )


def apply_shelf(
    db: Session,
    article: Article,
    unit: Unit,
    changes: Sequence[ShelfChange],
    *,
    group_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    prefix: str = "locations",
) -> None:
    """Make the shelf rows `changes` name what they say: a location named for the first time
    gets its row (and needs a storage place), one that has a row keeps every field the change
    does not name. Flushes."""

    standing = {item.location.location_id: item for item in shelf_rows(db, article.id)}
    seen: set[uuid.UUID] = set()
    for index, change in enumerate(changes):
        unknown = set(change.fields) - set(SHELF_FIELDS)
        if unknown:
            raise TypeError(f"a shelf row has no {sorted(unknown)}")
        if change.location_id in seen:
            raise _refuse(
                "parts_location_twice", "A request names a location once.", field=f"{prefix}.{index}.locationId"
            )
        seen.add(change.location_id)
        current = standing.get(change.location_id)
        if current is None:
            location = ensure_location_row(
                db,
                dealership_id=article.tenant_id,
                location_id=change.location_id,
                actor_id=actor_id,
                field=f"{prefix}.{index}.locationId",
            )
            row = ArticleLocation(
                tenant_id=article.tenant_id,
                article_id=article.id,
                parts_location_id=location.id,
                storage_place=_storage_place(
                    change.fields.get("storage_place"), field_name=f"{prefix}.{index}.storagePlace"
                ),
                created_by=actor_id,
                updated_by=actor_id,
            )
            preferred_contact: uuid.UUID | None = None
        else:
            row = current.row
            preferred_contact = current.preferred_supplier.contact_id if current.preferred_supplier else None
            if "storage_place" in change.fields:
                place = _storage_place(change.fields["storage_place"], field_name=f"{prefix}.{index}.storagePlace")
                if place != row.storage_place:
                    row.storage_place = place
        for name in _LEVELS:
            if name in change.fields and getattr(row, name) != change.fields[name]:
                setattr(row, name, change.fields[name])
        check_levels(row, unit, item=index, prefix=prefix)
        if "preferred_supplier_contact_id" in change.fields:
            contact_id = change.fields["preferred_supplier_contact_id"]
            if contact_id is None:
                row.preferred_supplier_id = None
            elif contact_id != preferred_contact:
                try:
                    supplier = ensure_supplier_row(
                        db, dealership_id=article.tenant_id, group_id=group_id, contact_id=contact_id, actor_id=actor_id
                    )
                except NotFoundError:
                    raise _refuse(
                        "parts_article_supplier_unknown",
                        "This supplier is not a contact of the group.",
                        field=f"{prefix}.{index}.preferredSupplierContactId",
                    ) from None
                row.preferred_supplier_id = supplier.id
        if current is None:
            db.add(row)
        elif db.is_modified(row):
            row.updated_by = actor_id
    db.flush()


def remove_shelf(db: Session, article: Article, *, location_id: uuid.UUID | None = None) -> int:
    """Take the article off the shelf of `location_id` (None: of every location); returns how
    many rows are left. Flushes."""

    left = 0
    for item in shelf_rows(db, article.id):
        if location_id is None or item.location.location_id == location_id:
            db.delete(item.row)
        else:
            left += 1
    db.flush()
    return left
