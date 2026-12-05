"""What in Parts points at a supplier's row (KAN-963; ADR-267 (1)).

`parts_supplier` is the only Parts table holding a contact's id; every other table names a
supplier by a foreign key to that row. When two contacts merge and the Betrieb has a row for
each, the duplicate's row is folded into the survivor's and deleted
(`suppliers.repoint_merged_supplier`) — first everything that points at it moves here. A
table that gains a foreign key to `parts_supplier` joins `move_to_survivor`.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.parts.models.article import Article, ArticleSupplierNumber
from app.parts.services.article_search import rebuild_search_text


def move_to_survivor(db: Session, *, from_supplier_id: uuid.UUID, to_supplier_id: uuid.UUID) -> int:
    """Re-point every reference from one supplier row to the other; returns how many moved or
    were dropped. An article that has a number for both keeps the survivor's — one number per
    article and supplier: the other is dropped, the article's search text rebuilt without it,
    its version raised and the loss audited (`contact_merged`). Flushes.

    Locks in the order an article's own save takes them — the article, then its numbers — so
    the two cannot wait on each other. The caller holds both contacts' locks: no save can name
    either supplier anew meanwhile."""

    of_the_duplicate = ArticleSupplierNumber.supplier_id == from_supplier_id
    article_ids = sorted(set(db.scalars(select(ArticleSupplierNumber.article_id).where(of_the_duplicate))))
    if not article_ids:
        return 0
    articles = {
        article.id: article
        for article in db.scalars(
            select(Article)
            .where(Article.id.in_(article_ids))
            .order_by(Article.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    # Read again: a save that held an article first may have taken its number away.
    numbers = list(db.scalars(select(ArticleSupplierNumber).where(of_the_duplicate).order_by(ArticleSupplierNumber.id)))
    already = set(
        db.scalars(
            select(ArticleSupplierNumber.article_id).where(
                ArticleSupplierNumber.supplier_id == to_supplier_id,
                ArticleSupplierNumber.article_id.in_(article_ids),
            )
        )
    )
    dropped: list[tuple[Article, str]] = []
    for number in numbers:
        if number.article_id in already:
            dropped.append((articles[number.article_id], number.number))
            db.delete(number)
        else:
            number.supplier_id = to_supplier_id
    db.flush()
    for article, number_text in dropped:
        rebuild_search_text(db, article)
        article.version += 1
        record_audit_event(
            db,
            entity_type="parts_article",
            entity_id=article.id,
            tenant_id=article.tenant_id,
            action="contact_merged",
            actor_id=None,
            before={"supplierId": str(from_supplier_id), "supplierNumber": number_text},
            after={"mergedIntoSupplierId": str(to_supplier_id)},
        )
    db.flush()
    return len(numbers)
