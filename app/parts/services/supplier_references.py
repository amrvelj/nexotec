"""What in Parts points at a supplier's row (KAN-963; ADR-267 (1)).

`parts_supplier` is the only Parts table holding a contact's id; every other table names a
supplier by a foreign key to that row. When two contacts merge and the Betrieb has a row for
each, the duplicate's row is folded into the survivor's and deleted
(`suppliers.repoint_merged_supplier`) — first everything that points at it moves here. A
table that gains a foreign key to `parts_supplier` joins `move_to_survivor` and, where its
rows are locked by other writers, `lock_what_points_at`. `REPOINTED` names every column that
points at `parts_supplier`; `test_kan1006_supplier_merge.py` fails on a foreign key it omits.

A purchase order (KAN-1006) follows its supplier to the survivor: the same supplier under its
surviving contact. A document already sent to the supplier keeps what it printed (ADR-275 (3)).
No other writer waits for a purchase order's row without the contact's lock, which the consumer
holds, so its rows are moved by one statement.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import select, union, update
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.parts.models.article import Article, ArticleSupplierNumber
from app.parts.models.article_location import ArticleLocation
from app.parts.models.purchase import PurchaseOrder
from app.parts.services.article_search import rebuild_search_text

# Every column of Parts that points at `parts_supplier`, each moved by `move_to_survivor`.
REPOINTED: frozenset[tuple[str, str]] = frozenset(
    {
        ("parts_article_supplier_number", "supplier_id"),
        ("parts_article_location", "preferred_supplier_id"),
        ("parts_purchase_order", "supplier_id"),
    }
)


def _articles_pointing_at(supplier_ids: list[uuid.UUID]):
    """The ids of the articles that name one of these supplier rows: by a supplier number or
    as the preferred supplier of a location."""

    return union(
        select(ArticleSupplierNumber.article_id).where(ArticleSupplierNumber.supplier_id.in_(supplier_ids)),
        select(ArticleLocation.article_id).where(ArticleLocation.preferred_supplier_id.in_(supplier_ids)),
    )


def lock_what_points_at(db: Session, supplier_ids: Iterable[uuid.UUID]) -> None:
    """Lock every article that names one of these supplier rows (a supplier number or a
    preferred supplier) — all of them at once, in the order of their ids, whatever Betrieb they are in. The consumer of a contact
    merge calls it, with the rows it will fold, before it folds the first: folding Betrieb by
    Betrieb, it would take one Betrieb's articles and then ask for another's, and the consumer
    of another merge doing the same in another order would wait on it for good
    (`test_kan963_article_races.py`)."""

    ids = sorted(set(supplier_ids))
    if not ids:
        return
    db.execute(
        select(Article.id).where(Article.id.in_(_articles_pointing_at(ids))).order_by(Article.id).with_for_update()
    )


def move_to_survivor(db: Session, *, from_supplier_id: uuid.UUID, to_supplier_id: uuid.UUID) -> int:
    """Re-point every reference from one supplier row to the other; returns how many moved or
    were dropped. An article that has a number for both keeps the survivor's — one number per
    article and supplier: the other is dropped, the article's search text rebuilt without it,
    its version raised and the loss audited (`contact_merged`). A location whose preferred
    supplier was the duplicate prefers the survivor: the same supplier, now under its surviving
    contact, so nothing is lost and the version stays. Flushes.

    Locks in the order an article's own save takes them — the article, then its numbers — so
    the two cannot wait on each other. The caller holds both contacts' locks — no save can name
    either supplier anew meanwhile — and, folding more than one row, has taken every article
    up front (`lock_what_points_at`); the lock here then waits for nothing."""

    orders = db.execute(
        update(PurchaseOrder)
        .where(PurchaseOrder.supplier_id == from_supplier_id)
        .values(supplier_id=to_supplier_id, version=PurchaseOrder.version + 1)
        .execution_options(synchronize_session="fetch")
    )
    moved_orders = int(orders.rowcount or 0)  # type: ignore[attr-defined]
    of_the_duplicate = ArticleSupplierNumber.supplier_id == from_supplier_id
    article_ids = sorted(set(db.scalars(_articles_pointing_at([from_supplier_id]))))
    if not article_ids:
        db.flush()
        return moved_orders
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
    preferred = db.execute(
        update(ArticleLocation)
        .where(ArticleLocation.preferred_supplier_id == from_supplier_id)
        .values(preferred_supplier_id=to_supplier_id)
        .execution_options(synchronize_session="fetch")
    )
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
    return moved_orders + len(numbers) + int(preferred.rowcount or 0)  # type: ignore[attr-defined]
