"""Merging two articles that are the same part (KAN-963; slice 2, section 3.1, decision 178;
Anto's ruling 205; ADR-267 (6), (q)).

Ruling 205: «The user picks the one that stays: its number, name, article group, unit and
prices stay. The other's number keeps finding it in the search; the other's supplier numbers,
price history and, from the ticket that brings the shelf (AS2-04, KAN-965), stock and movements
move over. The merge is refused while the two have different units, until one is changed.»

What a merge does, in one transaction:

- **The one that stays** keeps its own fields and its prices in force. It takes the other's
  supplier numbers (where both have one for the same supplier, its own stays and the other's
  is dropped), the other's shelf rows (where both are kept at a location, its own row stays) —
  kept on a shelf anywhere, it is a stock article —, the other's alternatives (a pair with
  itself, or one it has, is dropped), and the articles the other was the successor of. Where it
  has no successor, the other's becomes its, unless that leads back to it.
- **The price history**: price rows are append-only, never changed (ADR-261 (3)), so the
  other's rows stay where they are, on the merged article, and `article_prices.price_history`
  reads them as the history of the one that stays. Its prices in force are its own.
- **The other** is inactive, names the one that stays in `merged_into_article_id`, is without
  stock keeping, and is changed no more (`articles.refuse_if_merged`); it is no longer listed,
  and its number and manufacturer's number are in the search text of the one that stays.
  Articles merged into it before now name the one that stays (one step, never a chain), each
  with an audit entry (`merged_into_moved`); a merged article's version does not move — it is
  changed no more.
- Both versions move; each gets its audit entry; the fact `parts.article.merged` is stated in
  the outbox in the same transaction (rule 4).
- Stock, holds and movements move over with KAN-965, which brings them.

Locks, in the order every Parts writer takes them (ADR-267 (e)): the supplier contacts of the
numbers that move, sorted; the Betrieb's master-data lock; then every article row the merge
changes, in the order of their ids. A contact merge that re-pointed one of those numbers to
another contact in between is answered with 409 `parts_article_merge_retry` — the request is
sent again.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.concurrency import check_version
from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.outbox import OutboxEvent, publish
from app.parts.models.article import Article, ArticleKind, ArticleSupplierNumber
from app.parts.models.article_location import ArticleLocation
from app.parts.models.master_data import Unit
from app.parts.models.supplier import Supplier
from app.parts.services import article_links, articles
from app.parts.services.article_search import rebuild_search_text
from app.parts.services.locks import lock_master_data, lock_supplier_contacts

ARTICLE_MERGED_EVENT = "parts.article.merged"
_PRODUCER = "parts"
_AGGREGATE = "article"


def _moving_contacts(db: Session, article_id: uuid.UUID) -> set[uuid.UUID]:
    return set(
        db.scalars(
            select(Supplier.contact_id)
            .join(ArticleSupplierNumber, ArticleSupplierNumber.supplier_id == Supplier.id)
            .where(ArticleSupplierNumber.article_id == article_id)
        )
    )


def _lock_articles(db: Session, dealership_id: uuid.UUID, ids: set[uuid.UUID]) -> dict[uuid.UUID, Article]:
    return {
        row.id: row
        for row in db.scalars(
            select(Article)
            .where(Article.tenant_id == dealership_id, Article.id.in_(ids))
            .order_by(Article.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }


def _unit_name(db: Session, unit_id: uuid.UUID) -> str | None:
    return db.scalar(select(Unit.name).where(Unit.id == unit_id))


def merge_articles(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    survivor_id: uuid.UUID,
    survivor_version: int,
    merged_id: uuid.UUID,
    merged_version: int,
    actor_id: uuid.UUID | None,
    parts_module: bool,
) -> Article:
    """Merges `merged_id` into `survivor_id` (ruling 205). Both are the Betrieb's (another
    Betrieb's is a 404), and each version is the one the user saw. `parts_module`: the Betrieb
    holds the switch «Parts» — moving the other's shelf rows is shelf work it licenses (ADR-258),
    so without it a merge that would move one is refused."""

    if survivor_id == merged_id:
        raise UnprocessableEntityError(
            "An article is not merged into itself.",
            details={"reason": "parts_article_merge_itself", "field": "articleId"},
        )
    contacts = _moving_contacts(db, merged_id)
    lock_supplier_contacts(db, contacts)
    lock_master_data(db, dealership_id)
    if not _moving_contacts(db, merged_id) <= contacts:
        raise ConflictError(
            "The article's suppliers changed meanwhile; send the merge again.",
            details={"reason": "parts_article_merge_retry"},
        )

    pointing = set(
        db.scalars(
            select(Article.id).where(
                Article.tenant_id == dealership_id,
                (Article.replaced_by_article_id == merged_id) | (Article.merged_into_article_id == merged_id),
            )
        )
    )
    locked = _lock_articles(db, dealership_id, {survivor_id, merged_id} | pointing)
    survivor, merged = locked.get(survivor_id), locked.get(merged_id)
    if survivor is None or merged is None:
        # Another Betrieb's article, or none: 404 (rule 7).
        raise articles._not_found()
    check_version(survivor.version, survivor_version, entity_name="Article")
    check_version(merged.version, merged_version, entity_name="Article")
    articles.refuse_if_merged(survivor)
    articles.refuse_if_merged(merged)
    if survivor.unit_id != merged.unit_id:
        raise ConflictError(
            "The two articles have different units; change one first.",
            details={
                "reason": "parts_article_merge_units_differ",
                "unit": _unit_name(db, survivor.unit_id),
                "otherUnit": _unit_name(db, merged.unit_id),
            },
        )
    other_shelf = list(db.scalars(select(ArticleLocation).where(ArticleLocation.article_id == merged.id)))
    if other_shelf and not parts_module:
        raise ConflictError(
            "The other article is kept on a shelf; merging it is shelf work, which needs the module Parts.",
            details={"reason": "parts_article_merge_needs_parts"},
        )
    if survivor.in_house and other_shelf:
        raise UnprocessableEntityError(
            "A stock article cannot be marked «in the house, is not ordered».",
            details={"reason": "parts_in_house_stock_article", "field": "inHouse"},
        )

    survivor_before, merged_before = articles._audit(db, survivor), articles._audit(db, merged)

    _move_supplier_numbers(db, merged=merged, survivor=survivor)
    _move_shelf(db, other_shelf, survivor=survivor)
    article_links.move_alternatives(db, from_article=merged, to_article=survivor, actor_id=actor_id)
    _move_successors(db, locked, merged=merged, survivor=survivor, actor_id=actor_id)

    merged.is_active = False
    merged.merged_into_article_id = survivor.id
    merged.kind = ArticleKind.WITHOUT_STOCK
    db.flush()
    for article in (merged, survivor):
        rebuild_search_text(db, article)
        article.version += 1
        article.updated_by = actor_id
    db.flush()

    record_audit_event(
        db,
        entity_type=articles.ENTITY_TYPE,
        entity_id=survivor.id,
        tenant_id=dealership_id,
        action="merge",
        actor_id=actor_id,
        before=survivor_before,
        after={**articles._audit(db, survivor), "mergedArticleId": str(merged.id)},
    )
    record_audit_event(
        db,
        entity_type=articles.ENTITY_TYPE,
        entity_id=merged.id,
        tenant_id=dealership_id,
        action="merged",
        actor_id=actor_id,
        before=merged_before,
        after=articles._audit(db, merged),
    )
    publish(
        db,
        OutboxEvent(
            event_type=ARTICLE_MERGED_EVENT,
            tenant_id=dealership_id,
            producer=_PRODUCER,
            aggregate_type=_AGGREGATE,
            aggregate_id=survivor.id,
            payload=_payload(survivor, merged),
        ),
    )
    return survivor


def _payload(survivor: Article, merged: Article) -> dict[str, Any]:
    """The fact (rule 5): which article was merged into which, as both stood afterwards."""

    return {
        "articleId": str(survivor.id),
        "dealershipId": str(survivor.tenant_id),
        "number": survivor.number,
        "mergedArticleId": str(merged.id),
        "mergedNumber": merged.number,
        "version": survivor.version,
    }


def _move_supplier_numbers(db: Session, *, merged: Article, survivor: Article) -> None:
    standing = set(
        db.scalars(select(ArticleSupplierNumber.supplier_id).where(ArticleSupplierNumber.article_id == survivor.id))
    )
    for number in db.scalars(
        select(ArticleSupplierNumber)
        .where(ArticleSupplierNumber.article_id == merged.id)
        .order_by(ArticleSupplierNumber.id)
    ):
        if number.supplier_id in standing:
            db.delete(number)
        else:
            number.article_id = survivor.id
    db.flush()


def _move_shelf(db: Session, rows: list[ArticleLocation], *, survivor: Article) -> None:
    standing = set(
        db.scalars(select(ArticleLocation.parts_location_id).where(ArticleLocation.article_id == survivor.id))
    )
    for row in rows:
        if row.parts_location_id in standing:
            db.delete(row)
        else:
            row.article_id = survivor.id
            standing.add(row.parts_location_id)
    if standing:
        survivor.kind = ArticleKind.STOCK
    db.flush()


def _closes_a_circle(db: Session, article: Article) -> bool:
    try:
        article_links.check_successor(db, article)
    except UnprocessableEntityError:
        return True
    return False


def _move_successors(
    db: Session, locked: dict[uuid.UUID, Article], *, merged: Article, survivor: Article, actor_id: uuid.UUID | None
) -> None:
    """Articles merged into the merged one before now name the one that stays. An article the
    merged one replaced is replaced by the one that stays — unless that closes a circle of
    successors (the one that stays is itself replaced, directly or further on, by that article):
    then its link goes, because the one that stays keeps its own fields (ruling 205). Where the
    one that stays has no successor, the merged one's becomes its, unless that closes a circle.
    Every article whose successor changed gets a version and an audit entry (`successor_merged`);
    one re-pointed by `merged_into` gets the audit entry `merged_into_moved` and no version (a
    merged article is changed no more)."""

    if survivor.replaced_by_article_id == merged.id:
        survivor.replaced_by_article_id = None
    if survivor.replaced_by_article_id is None and merged.replaced_by_article_id not in (None, survivor.id):
        survivor.replaced_by_article_id = merged.replaced_by_article_id
        db.flush()
        if _closes_a_circle(db, survivor):
            survivor.replaced_by_article_id = None
    db.flush()
    for article in sorted(locked.values(), key=lambda row: row.id):
        if article.id in (merged.id, survivor.id):
            continue
        if article.merged_into_article_id == merged.id:
            article.merged_into_article_id = survivor.id
            rebuild_search_text(db, article)
            record_audit_event(
                db,
                entity_type=articles.ENTITY_TYPE,
                entity_id=article.id,
                tenant_id=article.tenant_id,
                action="merged_into_moved",
                actor_id=actor_id,
                before={"mergedIntoArticleId": str(merged.id)},
                after={"mergedIntoArticleId": str(survivor.id)},
            )
        if article.replaced_by_article_id == merged.id:
            before = articles._audit(db, article)
            article.replaced_by_article_id = survivor.id
            db.flush()
            if _closes_a_circle(db, article):
                article.replaced_by_article_id = None
            db.flush()
            article.version += 1
            article.updated_by = actor_id
            record_audit_event(
                db,
                entity_type=articles.ENTITY_TYPE,
                entity_id=article.id,
                tenant_id=article.tenant_id,
                action="successor_merged",
                actor_id=actor_id,
                before=before,
                after=articles._audit(db, article),
            )
    db.flush()


__all__ = ["ARTICLE_MERGED_EVENT", "merge_articles"]
