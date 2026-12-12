"""The article as a line of an order takes it (KAN-964 PR-4; Aftersales build slice 2, sections
3.1 and 3.3, ruling 69, decisions 103 to 106; ADR-257, ADR-273, ADR-162).

What Aftersales asks of Parts when an article is put on a job — and nothing else: Parts never
reads the order (decision 92), and the order reads Parts only through `parts.public`, which
hands out these plain values, never a mapped class.

- **`article_for_line`**: one article of the Betrieb as a line takes it at one location (the
  order's) — our number, the name, the unit and whether it takes decimals, «in the house»
  (ruling 192), whether it is kept on the shelf, the sales price proposed **now** in the order of
  decision 105 with its source and how it is kept (net or with VAT, P7), and the purchase price
  in force there, net (the line's cost per unit, decisions 103 and 104; ruling 192). None for
  an id that is not an article of the Betrieb (rule 7: never confirming another's).
- **`search_articles`**: the line dialog's search (decision 141, check 101's rule): the active
  articles, never a merged one, every word of the query found, by number; each as
  `article_for_line` gives it. A query without a word finds nothing.
- **`article_labels`**: the number and name of articles, for the nightly refresh of the order's
  copies (rule 2's three-column pattern).
- **`articles_for_package`** (KAN-964 PR-6; slice 2, section 3.10): an article as the service
  catalogue keeps it — number, name, unit and whether it takes decimals, active or not. No
  location and no price: a package is Betrieb-wide and its article is priced on the job, at the
  order's location, with the price of that day (check 151). None for an id that is not an article
  of the Betrieb.
- **`search_articles_for_package`**: the catalogue screen's search, as `search_articles` finds,
  each as `articles_for_package` gives it.
- **`active_articles_by_number`**: the Betrieb's active articles by our number, for the
  catalogue's copy from a sister Betrieb (an article is the Betrieb's own; the number names it).

The proposal is `article_prices.propose_sales_price` — the one place decision 105's order lives;
«for a part taken over from a supplier the list price comes first» (ruling 19) is AS2-03's,
which builds that dialog. A price read here is the price of that moment: a new price on the
article later changes no line (decision 107, check 106).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.money import PriceEntry
from app.parts.models.article import Article, ArticleKind, fold_number
from app.parts.models.article_location import ArticlePrice, PriceKind
from app.parts.models.master_data import ArticleGroup, Unit
from app.parts.services import article_prices, article_search
from app.parts.services.locations import location_row

# The dialog shows a short list; a longer one is a sharper query.
SEARCH_LIMIT = 25


@dataclass(frozen=True)
class ArticleForLine:
    """An article as a line of an order takes it, at one location. Plain values only (ADR-162)."""

    article_id: uuid.UUID
    number: str
    name: str
    unit_name: str
    unit_takes_decimals: bool
    article_group_name: str
    # Section 3.7 (ruling 85; the dialog says it, decision 184): the group's tick.
    may_add_without_asking: bool
    # Ruling 192: «in the house, is not ordered» — never ordered, never «arrived».
    in_house: bool
    kept_on_shelf: bool
    is_active: bool
    # Decision 122: «new, not checked».
    is_unchecked: bool
    # Decision 105: the price proposed now, its source (`PriceSource`'s value) and how it is kept
    # (net or with VAT); all three None: no price, the advisor types.
    proposed_price: Decimal | None
    price_source: str | None
    price_entered: PriceEntry | None
    # The purchase price in force at the location, always net: the line's cost per unit
    # (decisions 103, 104; ruling 192). None: no purchase price — «cost missing».
    purchase_price: Decimal | None


@dataclass(frozen=True)
class ArticleForPackage:
    """An article as a service-catalogue package keeps it. Plain values only (ADR-162)."""

    article_id: uuid.UUID
    number: str
    name: str
    unit_name: str
    unit_takes_decimals: bool
    is_active: bool


@dataclass(frozen=True)
class ArticleLabel:
    number: str
    name: str


def _prices_at(
    db: Session, article_ids: Sequence[uuid.UUID], parts_location_id: uuid.UUID | None
) -> dict[tuple[uuid.UUID, PriceKind], ArticlePrice]:
    """The price in force per article and kind at one Parts location, in one read."""

    if parts_location_id is None or not article_ids:
        return {}
    latest: dict[tuple[uuid.UUID, PriceKind], ArticlePrice] = {}
    rows = db.scalars(
        select(ArticlePrice)
        .where(ArticlePrice.article_id.in_(list(article_ids)), ArticlePrice.parts_location_id == parts_location_id)
        .order_by(ArticlePrice.sequence.desc())
    )
    for row in rows:
        latest.setdefault((row.article_id, row.kind), row)
    return latest


def _for_lines(
    db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID, articles: Sequence[Article]
) -> list[ArticleForLine]:
    if not articles:
        return []
    location = location_row(db, dealership_id=dealership_id, location_id=location_id)
    prices = _prices_at(db, [a.id for a in articles], location.id if location is not None else None)
    units = {
        row.id: row
        for row in db.scalars(select(Unit).where(Unit.id.in_({a.unit_id for a in articles})))
    }
    groups = {
        row.id: row
        for row in db.scalars(select(ArticleGroup).where(ArticleGroup.id.in_({a.article_group_id for a in articles})))
    }
    out = []
    for article in articles:
        unit, group = units[article.unit_id], groups[article.article_group_id]
        purchase = prices.get((article.id, PriceKind.PURCHASE))
        proposal = article_prices.propose_sales_price(
            manual=prices.get((article.id, PriceKind.MANUAL)),
            list_price=prices.get((article.id, PriceKind.LIST)),
            purchase=purchase,
            markup_percent=group.markup_percent,
        )
        out.append(
            ArticleForLine(
                article_id=article.id,
                number=article.number,
                name=article.name,
                unit_name=unit.name,
                unit_takes_decimals=unit.takes_decimals,
                article_group_name=group.name,
                may_add_without_asking=group.may_add_without_asking,
                in_house=article.in_house,
                kept_on_shelf=article.kind is ArticleKind.STOCK,
                is_active=article.is_active and article.merged_into_article_id is None,
                is_unchecked=article.is_unchecked,
                proposed_price=proposal.amount if proposal is not None else None,
                price_source=proposal.source.value if proposal is not None else None,
                price_entered=proposal.entered if proposal is not None else None,
                purchase_price=purchase.amount if purchase is not None else None,
            )
        )
    return out


def article_for_line(
    db: Session, *, dealership_id: uuid.UUID, article_id: uuid.UUID, location_id: uuid.UUID
) -> ArticleForLine | None:
    article = db.scalar(select(Article).where(Article.tenant_id == dealership_id, Article.id == article_id))
    if article is None:
        return None
    (found,) = _for_lines(db, dealership_id=dealership_id, location_id=location_id, articles=[article])
    return found


def search_articles(
    db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID, q: str | None, limit: int = SEARCH_LIMIT
) -> list[ArticleForLine]:
    clauses = article_search.search_clauses(db, dealership_id=dealership_id, q=q)
    if not clauses:
        return []
    articles = list(
        db.scalars(
            select(Article)
            .where(
                Article.tenant_id == dealership_id,
                Article.is_active.is_(True),
                Article.merged_into_article_id.is_(None),
                *clauses,
            )
            .order_by(Article.number, Article.id)
            .limit(max(1, min(limit, SEARCH_LIMIT)))
        )
    )
    return _for_lines(db, dealership_id=dealership_id, location_id=location_id, articles=articles)


def article_labels(
    db: Session, *, dealership_id: uuid.UUID, article_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, ArticleLabel]:
    ids = list(set(article_ids))
    if not ids:
        return {}
    return {
        article_id: ArticleLabel(number=number, name=name)
        for article_id, number, name in db.execute(
            select(Article.id, Article.number, Article.name).where(
                Article.tenant_id == dealership_id, Article.id.in_(ids)
            )
        )
    }


def articles_for_package(
    db: Session, *, dealership_id: uuid.UUID, article_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, ArticleForPackage]:
    """The Betrieb's articles among `article_ids` as a package keeps them, in one read; an id that
    is not an article of the Betrieb is absent."""

    ids = list(set(article_ids))
    if not ids:
        return {}
    articles = list(db.scalars(select(Article).where(Article.tenant_id == dealership_id, Article.id.in_(ids))))
    units = {
        row.id: row for row in db.scalars(select(Unit).where(Unit.id.in_({a.unit_id for a in articles})))
    } if articles else {}
    return {
        article.id: ArticleForPackage(
            article_id=article.id,
            number=article.number,
            name=article.name,
            unit_name=units[article.unit_id].name,
            unit_takes_decimals=units[article.unit_id].takes_decimals,
            is_active=article.is_active and article.merged_into_article_id is None,
        )
        for article in articles
    }


def search_articles_for_package(
    db: Session, *, dealership_id: uuid.UUID, q: str | None, limit: int = SEARCH_LIMIT
) -> list[ArticleForPackage]:
    """The catalogue's article search (decision 141's rule, as `search_articles`): the active,
    unmerged articles every word of `q` is found in, by number — without a location or a price."""

    clauses = article_search.search_clauses(db, dealership_id=dealership_id, q=q)
    if not clauses:
        return []
    ids = list(
        db.scalars(
            select(Article.id)
            .where(
                Article.tenant_id == dealership_id,
                Article.is_active.is_(True),
                Article.merged_into_article_id.is_(None),
                *clauses,
            )
            .order_by(Article.number, Article.id)
            .limit(max(1, min(limit, SEARCH_LIMIT)))
        )
    )
    found = articles_for_package(db, dealership_id=dealership_id, article_ids=ids)
    return [found[article_id] for article_id in ids]


def active_articles_by_number(
    db: Session, *, dealership_id: uuid.UUID, numbers: Iterable[str]
) -> dict[str, uuid.UUID]:
    """The Betrieb's active, unmerged articles whose number is one of `numbers` — matched as the
    Betrieb's numbers are kept unique, on `number_key` (no case, dashes, spaces; decision 204) —
    keyed by the number as asked."""

    by_key: dict[str, list[str]] = {}
    for number in set(numbers):
        by_key.setdefault(fold_number(number), []).append(number)
    if not by_key:
        return {}
    found: dict[str, uuid.UUID] = {}
    for article_id, key in db.execute(
        select(Article.id, Article.number_key).where(
            Article.tenant_id == dealership_id,
            Article.number_key.in_(sorted(by_key)),
            Article.is_active.is_(True),
            Article.merged_into_article_id.is_(None),
        )
    ):
        for number in by_key[key]:
            found[number] = article_id
    return found


__all__ = [
    "SEARCH_LIMIT",
    "ArticleForLine",
    "ArticleForPackage",
    "ArticleLabel",
    "active_articles_by_number",
    "article_for_line",
    "article_labels",
    "articles_for_package",
    "search_articles",
    "search_articles_for_package",
]
