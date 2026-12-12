"""An article's links to other articles (KAN-963; slice 2, section 3.1, decision 121; check 196;
ADR-267 (6), (o), (p)).

- **«Replaced by»** (`Article.replaced_by_article_id`): one link from an old article to the one
  that replaces it. Section 3.1: «the search finds the old number, offers the successor and
  says how many of the old one are still on hand» — the read names the successor; how many
  are on hand needs the shelf's stock (KAN-965, KAN-1007). A successor is another article of the
  Betrieb that was not merged away; a chain of successors never leads back to the article (422
  `parts_successor_cycle`).
- **Alternatives** (`parts_article_alternative`): «linked both ways and offered when the article
  is not free» — a pair is stored once (the lower id first) and read from either side; when an
  article is «not free» needs stock (KAN-965, KAN-1007). A save names the pairs it makes and the
  pairs it takes away, never a whole list: the other article's version does not move when a
  pair is made with it, so a list read before that would take the new pair away unseen (the
  review of KAN-963 PR 13). The pair belongs to the article whose save names it: that article's
  version moves and its audit entry lists the pairs; the other article's own fields do not
  change, so its version stays, and it gets an audit entry of its own (`alternative_linked` /
  `alternative_unlinked`).
- «Neither changes a line by itself» (decision 121): nothing here touches an order.

Every caller holds the Betrieb's master-data lock (`articles._lock_for_write`): every article
write in a Betrieb does, so two saves cannot link or unlink the same pair at once, and a
merge cannot take an article away under a save that names it.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.errors import UnprocessableEntityError
from app.parts.models.article import Article, ArticleAlternative

ENTITY_TYPE = "parts_article"
# How far a chain of successors is followed before it counts as a circle the data should not hold.
_CHAIN_LIMIT = 1000


@dataclass(frozen=True)
class ArticleRef:
    article_id: uuid.UUID
    number: str
    name: str
    is_active: bool


def _refuse(reason: str, message: str, **details: Any) -> UnprocessableEntityError:
    return UnprocessableEntityError(message, details={"reason": reason, **details})


def _live(db: Session, dealership_id: uuid.UUID, article_ids: Iterable[uuid.UUID]) -> set[uuid.UUID]:
    """Those of `article_ids` that are articles of this Betrieb and were not merged away."""

    ids = set(article_ids)
    if not ids:
        return set()
    return set(
        db.scalars(
            select(Article.id).where(
                Article.tenant_id == dealership_id, Article.id.in_(ids), Article.merged_into_article_id.is_(None)
            )
        )
    )


def refs(db: Session, article_ids: Iterable[uuid.UUID]) -> list[ArticleRef]:
    """The articles named, by number."""

    ids = set(article_ids)
    if not ids:
        return []
    rows = db.execute(
        select(Article.id, Article.number, Article.name, Article.is_active)
        .where(Article.id.in_(ids))
        .order_by(Article.number, Article.id)
    )
    return [ArticleRef(article_id=row.id, number=row.number, name=row.name, is_active=row.is_active) for row in rows]


# --- «replaced by» ------------------------------------------------------------------------------


def check_successor(db: Session, article: Article) -> None:
    """The successor `article` names now: another live article of its Betrieb, and no chain of
    successors from it leads back to `article`."""

    successor_id = article.replaced_by_article_id
    if successor_id is None:
        return
    field = "replacedByArticleId"
    if successor_id == article.id:
        raise _refuse("parts_successor_itself", "An article does not replace itself.", field=field)
    if successor_id not in _live(db, article.tenant_id, [successor_id]):
        raise _refuse("parts_successor_unknown", "The successor is not an article of this business.", field=field)
    seen: set[uuid.UUID] = set()
    current: uuid.UUID | None = successor_id
    while current is not None and len(seen) < _CHAIN_LIMIT:
        if current == article.id:
            raise _refuse(
                "parts_successor_cycle",
                "The successor is already replaced, directly or further on, by this article.",
                field=field,
            )
        seen.add(current)
        current = db.scalar(select(Article.replaced_by_article_id).where(Article.id == current))
        if current in seen:
            break


# --- alternatives -------------------------------------------------------------------------------


def _pair(a: uuid.UUID, b: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
    return (a, b) if a < b else (b, a)


def alternative_ids(db: Session, article_id: uuid.UUID) -> set[uuid.UUID]:
    rows = db.execute(
        select(ArticleAlternative.article_id, ArticleAlternative.other_article_id).where(
            or_(ArticleAlternative.article_id == article_id, ArticleAlternative.other_article_id == article_id)
        )
    )
    return {other if one == article_id else one for one, other in rows}


@dataclass(frozen=True)
class AlternativesChange:
    """The pairs a save makes (`add`) and takes away (`remove`); a name twice counts once."""

    add: tuple[uuid.UUID, ...] = ()
    remove: tuple[uuid.UUID, ...] = ()


def change_alternatives(
    db: Session, article: Article, change: AlternativesChange, *, actor_id: uuid.UUID | None
) -> tuple[set[uuid.UUID], set[uuid.UUID]]:
    """Makes and takes away the pairs `change` names. Returns the articles linked and unlinked.
    An article to add is another live article of the Betrieb (422 otherwise); one named both to
    add and to remove is refused. A pair that stands already, or one taken away that does not
    stand, changes nothing."""

    add_ids = list(dict.fromkeys(change.add))
    remove_ids = list(dict.fromkeys(change.remove))
    for index, other_id in enumerate(remove_ids):
        if other_id in add_ids:
            raise _refuse(
                "parts_alternative_add_and_remove",
                "An article is named both to add and to remove as an alternative.",
                field=f"removeAlternativeIds.{index}",
            )
    for index, other_id in enumerate(add_ids):
        if other_id == article.id:
            raise _refuse(
                "parts_alternative_itself",
                "An article is no alternative to itself.",
                field=f"addAlternativeIds.{index}",
            )
    live = _live(db, article.tenant_id, add_ids)
    for index, other_id in enumerate(add_ids):
        if other_id not in live:
            raise _refuse(
                "parts_alternative_unknown",
                "The alternative is not an article of this business.",
                field=f"addAlternativeIds.{index}",
            )
    standing = alternative_ids(db, article.id)
    added, removed = set(add_ids) - standing, set(remove_ids) & standing
    for other_id in sorted(removed):
        low, high = _pair(article.id, other_id)
        db.execute(
            delete(ArticleAlternative).where(
                ArticleAlternative.article_id == low, ArticleAlternative.other_article_id == high
            )
        )
    for other_id in sorted(added):
        low, high = _pair(article.id, other_id)
        db.add(
            ArticleAlternative(tenant_id=article.tenant_id, article_id=low, other_article_id=high, created_by=actor_id)
        )
    db.flush()
    return added, removed


def audit_the_other_side(
    db: Session, article: Article, *, linked: set[uuid.UUID], unlinked: set[uuid.UUID], actor_id: uuid.UUID | None
) -> None:
    """An audit entry on each article that gained or lost `article` as its alternative."""

    for action, others in (("alternative_linked", linked), ("alternative_unlinked", unlinked)):
        for other_id in sorted(others):
            record_audit_event(
                db,
                entity_type=ENTITY_TYPE,
                entity_id=other_id,
                tenant_id=article.tenant_id,
                action=action,
                actor_id=actor_id,
                after={"alternativeArticleId": str(article.id)},
            )


def move_alternatives(db: Session, *, from_article: Article, to_article: Article, actor_id: uuid.UUID | None) -> None:
    """A merge (ruling 205): the merged article's pairs become the survivor's — a pair with the
    survivor itself and one the survivor has already are dropped. Each third article gets the
    audit entries a save would give it: unlinked from the merged one, linked to the survivor."""

    moving = alternative_ids(db, from_article.id)
    standing = alternative_ids(db, to_article.id)
    db.execute(
        delete(ArticleAlternative).where(
            or_(
                ArticleAlternative.article_id == from_article.id, ArticleAlternative.other_article_id == from_article.id
            )
        )
    )
    linked = moving - standing - {to_article.id}
    for other_id in sorted(linked):
        low, high = _pair(to_article.id, other_id)
        db.add(
            ArticleAlternative(
                tenant_id=to_article.tenant_id, article_id=low, other_article_id=high, created_by=actor_id
            )
        )
    db.flush()
    audit_the_other_side(db, from_article, linked=set(), unlinked=moving - {to_article.id}, actor_id=actor_id)
    audit_the_other_side(db, to_article, linked=linked, unlinked=set(), actor_id=actor_id)


__all__ = [
    "AlternativesChange",
    "ArticleRef",
    "alternative_ids",
    "audit_the_other_side",
    "change_alternatives",
    "check_successor",
    "move_alternatives",
    "refs",
]
