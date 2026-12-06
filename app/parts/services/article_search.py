"""The article search (KAN-963; slice 2, section 3.1, decision 141; ADR-261 (5); check 101).

The search covers our number, the name, the manufacturer's number, every supplier's number,
for a stock article its storage place at every location, and the numbers of every article
merged into it (ruling 205). Case, spaces, dots and dashes are ignored; «ü», «ä» and «ö» also match «ue», «ae» and
«oe»; words can come in any order. It also finds by article group (section 3.1, «A stock
article»).

How: every searchable field is folded to one word (`fold_search`) and the words are kept, joined
by a space, in `parts_article.search_text`; whoever writes an article, one of its supplier
numbers or a storage place rebuilds it here. A query is split at its spaces, each word folded, and **every** word
must be found — in the text (a plain `LIKE`, ADR-261 (5)) or in the name of the article's
group. Because a field is one word once folded, «5w30» finds «5W-30» and «oel filter» finds
«Ölfilter».
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.orm import Session

from app.parts.models.article import Article, ArticleSupplierNumber, fold_search
from app.parts.models.article_location import ArticleLocation
from app.parts.models.master_data import ArticleGroup

# A query of more words than this is cut: each word is a LIKE of its own.
WORD_LIMIT = 8


def search_text_of(article: Article, supplier_numbers: Iterable[str], storage_places: Iterable[str] = ()) -> str:
    fields = [
        article.number,
        article.name,
        article.manufacturer_number or "",
        *sorted(supplier_numbers),
        *sorted(set(storage_places)),
    ]
    return " ".join(word for word in (fold_search(field) for field in fields) if word)


def rebuild_search_text(db: Session, article: Article) -> None:
    """Set `article.search_text` from the article, its supplier numbers and its storage places
    as they are in this session (the caller has flushed its changes). A derived text: no
    version bump."""

    db.flush()
    numbers = db.scalars(select(ArticleSupplierNumber.number).where(ArticleSupplierNumber.article_id == article.id))
    places = db.scalars(select(ArticleLocation.storage_place).where(ArticleLocation.article_id == article.id))
    # Ruling 205: the number of an article merged into this one keeps finding this one.
    merged = [
        number
        for row in db.execute(
            select(Article.number, Article.manufacturer_number).where(Article.merged_into_article_id == article.id)
        )
        for number in row
        if number
    ]
    article.search_text = search_text_of(article, [*numbers, *merged], places)


def query_words(q: str | None) -> list[str]:
    words = [fold_search(word) for word in (q or "").split()]
    return [word for word in words if word][:WORD_LIMIT]


def search_clauses(db: Session, *, dealership_id: uuid.UUID, q: str | None) -> list[ColumnElement[bool]]:
    """One clause per word of `q`; no word, no clause."""

    words = query_words(q)
    if not words:
        return []
    groups = [
        (group_id, fold_search(name))
        for group_id, name in db.execute(
            select(ArticleGroup.id, ArticleGroup.name).where(ArticleGroup.tenant_id == dealership_id)
        )
    ]
    clauses: list[ColumnElement[bool]] = []
    for word in words:
        in_text = Article.search_text.contains(word, autoescape=True)
        group_ids = [group_id for group_id, name in groups if word in name]
        clauses.append(or_(in_text, Article.article_group_id.in_(group_ids)) if group_ids else in_text)
    return clauses
