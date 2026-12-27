"""The article (KAN-963; slice 2, section 3.1; T2, T3, T4).

Every route sits behind the router-level `aftersales` gate and no other (ADR-258: the article
belongs to every Betrieb with Aftersales — section 3.19's left column; what only the module
Parts adds, «keep on the shelf» first, arrives on a router of its own), is the Betrieb's own
(tenant match; the platform tenant 404) and depends on the matrix row `parts_articles`: the
desk, the parts store and the auditor read, the role parts and the manager write. The
technician is not on the row (section 3.19): 403.

The list is the grid standard (`services/article_grid.py`): `chip`, `q`, `filter`, `sort`,
`limit`, `cursor`, and its columns at `…/grid-schema`. The search is decision 141's.

**Per location** (section 3.1): the prices (purchase price, list price, price by hand; a save
names the ones it sets — `prices`) and, for a stock article, where it is kept. The purchase
price travels in one nested block that is null for a reader without «see purchase prices and
cost» (`parts_purchase_prices`, section 3.19; checks 152, 153). «Listenpreis bestätigen»
(ruling 220) records the list price in force again with today's date.
"""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.concurrency import require_if_match
from app.core.config import get_settings
from app.core.errors import BadRequestError
from app.core.idempotent_route import IdempotentRoute
from app.core.list_query import GridSchemaRead, parse_list_query
from app.core.permissions import (
    ModuleCode,
    ReadModule,
    holds_entitlement,
    may_read,
    read_settings_of,
    require_entitlement,
    require_module_read,
    require_read,
    require_write,
)
from app.db import get_db
from app.parts.api.master_data import guard
from app.parts.models.article import Article
from app.parts.models.article_location import PartsLocation, PriceKind
from app.parts.schemas.article import (
    PartsArticleChipCount,
    PartsArticleChipCounts,
    PartsArticleCreate,
    PartsArticleListPriceConfirmation,
    PartsArticleLocationRead,
    PartsArticleMerge,
    PartsArticlePage,
    PartsArticlePriceHistoryRow,
    PartsArticlePriceRead,
    PartsArticlePricesWrite,
    PartsArticlePurchaseRead,
    PartsArticleRead,
    PartsArticleRefRead,
    PartsArticleSalesPriceRead,
    PartsArticleShelfRead,
    PartsArticleSummary,
    PartsArticleSupplierNumberRead,
    PartsArticleUpdate,
    PartsPriceEntryRead,
)
from app.parts.services import article_grid, article_links, article_merge, article_prices, articles, parts_settings
from app.parts.services.article_links import ArticleRef
from app.parts.services.locations import check_location

router = APIRouter(
    tags=["parts-articles"],
    route_class=IdempotentRoute,
    dependencies=[Depends(require_entitlement(ModuleCode.AFTERSALES)), Depends(require_module_read(ReadModule.WORKSHOP))],
)

settings = get_settings()

_BASE = "/dealerships/{dealership_id}/parts/articles"
_READ = require_read("parts_articles")
_WRITE = require_write("parts_articles")
# «List price old» is worked out per location and setting, not a column of the article.
_SUMMARY_FIELDS = tuple(name for name in PartsArticleSummary.model_fields if name != "is_list_price_old")


def _summary_values(article: Article, *, is_list_price_old: bool) -> dict:
    return {name: getattr(article, name) for name in _SUMMARY_FIELDS} | {"is_list_price_old": is_list_price_old}


def _price(view: articles.PriceView | None) -> PartsArticlePriceRead | None:
    if view is None:
        return None
    return PartsArticlePriceRead(amount=view.amount, entered=view.entered, since=view.since, by_name=view.by_name)


def _sales_price(price: article_prices.SalesPrice | None, *, sees_purchase: bool) -> PartsArticleSalesPriceRead | None:
    """The proposed sales price as this reader may see it. One worked out from the purchase price
    and the group's markup is cost (check 153: «no purchase price and no cost») — with the
    markup, which the same reader can read, it gives the purchase price back — so a reader
    without `parts_purchase_prices` gets none."""

    if price is None or (price.source is article_prices.PriceSource.PURCHASE_MARKUP and not sees_purchase):
        return None
    return PartsArticleSalesPriceRead(amount=price.amount, source=price.source, entered=price.entered, since=price.since)


def _ref(item: ArticleRef | None) -> PartsArticleRefRead | None:
    if item is None:
        return None
    return PartsArticleRefRead(article_id=item.article_id, number=item.number, name=item.name, is_active=item.is_active)


def read_article(db: Session, article: Article, principal: Principal) -> PartsArticleRead:
    """The article as this reader may see it: its purchase prices, and a sales price worked out
    from one, only with `parts_purchase_prices`."""

    sees_purchase = may_read(
        "parts_purchase_prices",
        roles=principal.roles,
        is_dealer_manager=principal.is_dealer_manager,
        settings=read_settings_of(db, principal),
    )
    view = articles.view(db, article)
    return PartsArticleRead(
        **_summary_values(article, is_list_price_old=view.is_list_price_old),
        article_group_id=article.article_group_id,
        unit_id=article.unit_id,
        unit_takes_decimals=view.unit_takes_decimals,
        supplier_numbers=[
            PartsArticleSupplierNumberRead(
                supplier_contact_id=number.contact_id, supplier_name=number.supplier_label, number=number.number
            )
            for number in view.supplier_numbers
        ],
        replaced_by=_ref(view.replaced_by),
        alternatives=[ref for item in view.alternatives if (ref := _ref(item)) is not None],
        merged_into=_ref(view.merged_into),
        locations=[
            PartsArticleLocationRead(
                location_id=location.location_id,
                location_name=location.location_label,
                shelf=None
                if location.shelf is None
                else PartsArticleShelfRead(
                    storage_place=location.shelf.storage_place,
                    minimum=location.shelf.minimum,
                    target=location.shelf.target,
                    preferred_supplier_contact_id=location.shelf.preferred_supplier_contact_id,
                    preferred_supplier_name=location.shelf.preferred_supplier_label,
                ),
                purchase=PartsArticlePurchaseRead(price=_price(location.purchase_price)) if sees_purchase else None,
                list_price=_price(location.list_price),
                manual_price=_price(location.manual_price),
                list_price_old=location.list_price_old,
                sales_price=_sales_price(location.sales_price, sees_purchase=sees_purchase),
            )
            for location in view.locations
        ],
        version=article.version,
    )


def supplier_numbers(body: PartsArticleCreate | PartsArticleUpdate) -> list[articles.SupplierNumber] | None:
    if body.supplier_numbers is None:
        return None
    return [
        articles.SupplierNumber(contact_id=item.supplier_contact_id, number=item.number)
        for item in body.supplier_numbers
    ]


_PRICE_FIELDS = {"purchase_price": PriceKind.PURCHASE, "list_price": PriceKind.LIST, "manual_price": PriceKind.MANUAL}


def price_changes(items: list[PartsArticlePricesWrite]) -> list[article_prices.LocationPrices]:
    """The prices each item names: a price named is set (null takes it away), one not named is
    left as it is."""

    return [
        article_prices.LocationPrices(
            location_id=item.location_id,
            prices={kind: getattr(item, name) for name, kind in _PRICE_FIELDS.items() if name in item.model_fields_set},
            entered=item.entered,
            entered_per_kind={
                kind: said
                for kind, said in ((PriceKind.LIST, item.list_price_entered), (PriceKind.MANUAL, item.manual_price_entered))
                if said is not None
            },
        )
        for item in items
    ]


@router.get(
    f"{_BASE}/grid-schema",
    response_model=GridSchemaRead,
    description=(
        "The articles list's column registry: every field, its type, the conditions `filter` takes on it, whether "
        "it sorts, its label key, whether the grid shows it by default and (an enum) its options."
    ),
)
def get_article_grid_schema(
    dealership_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)
):
    guard(db, dealership_id, principal)
    return article_grid.article_grid_schema()


@router.get(
    f"{_BASE}/chip-counts",
    response_model=PartsArticleChipCounts,
    description=(
        "KAN-1076: how many of the Betrieb's articles each chip of T2 holds («Alle» and the four marks), whatever "
        "the search and filters. Each count is exact below the count threshold and «at least» above it, as the "
        "list's `total`."
    ),
)
def get_article_chip_counts(
    dealership_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)
):
    guard(db, dealership_id, principal)
    counts = article_grid.chip_counts(db, dealership_id=dealership_id)

    def _count(chip: str | None) -> PartsArticleChipCount:
        count, is_estimate = counts[chip]
        return PartsArticleChipCount(count=count, is_estimate=is_estimate)

    return PartsArticleChipCounts(
        all=_count(None),
        without_stock=_count("without_stock"),
        unchecked=_count("unchecked"),
        inactive=_count("inactive"),
        list_price_old=_count("list_price_old"),
    )


@router.get(
    "/dealerships/{dealership_id}/parts/price-entry",
    response_model=PartsPriceEntryRead,
    description=(
        "Whether list prices and prices by hand are kept net or with VAT (P7) at `locationId`, else for the Betrieb — "
        "what the article dialog needs of the parts settings, whose own routes are the Betriebs-Admin's (KAN-914). "
        "A location that is not the Betrieb's is 422 `unknown_location`."
    ),
)
def get_price_entry(
    dealership_id: uuid.UUID,
    location_id: uuid.UUID | None = Query(default=None, alias="locationId"),
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    if location_id is not None:
        check_location(db, dealership_id=dealership_id, location_id=location_id, field="locationId")
    return PartsPriceEntryRead(
        entered=parts_settings.prices_entered(db, dealership_id=dealership_id, location_id=location_id)
    )


@router.get(_BASE, response_model=PartsArticlePage)
def list_articles(
    dealership_id: uuid.UUID,
    chip: str | None = Query(default=None, description="without_stock|unchecked|inactive|list_price_old"),
    filter: list[str] | None = Query(
        default=None,
        description=(
            "One predicate per parameter, `field:operator[:value]`, repeatable (ANDed). Fields, operators and enum "
            "values come from `…/parts/articles/grid-schema`; anything else is 422."
        ),
    ),
    q: str | None = Query(
        default=None,
        max_length=200,
        description=(
            "Decision 141: our number, the name, the manufacturer's number, every supplier's number and the article "
            "group. Case, spaces, dots and dashes are ignored; ü, ä and ö also match ue, ae and oe; every word must "
            "be found, in any order."
        ),
    ),
    sort: str | None = Query(default=None, description="Any grid-schema field that sorts, e.g. 'name:asc'"),
    supplier_contact_id: uuid.UUID | None = Query(
        default=None,
        alias="supplierContactId",
        description=(
            "A supplier's articles (T15): those with a number of this supplier contact, or that prefer him at a "
            "location. A contact the Betrieb keeps nothing about lists nothing."
        ),
    ),
    limit: int = Query(default=settings.pagination_default_limit, ge=1, le=settings.pagination_max_limit),
    cursor: str | None = Query(default=None),
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    if chip is not None and chip not in article_grid.CHIPS:
        raise BadRequestError(f"Unknown chip '{chip}'.", details={"chips": list(article_grid.CHIPS)})
    query = parse_list_query(
        article_grid.ARTICLE_COLUMNS,
        filters=filter,
        sort=sort,
        default_sort=article_grid.DEFAULT_ARTICLE_SORT,
        limit=limit,
        cursor=cursor,
    )
    rows, next_cursor, total, total_is_estimate = article_grid.list_articles(
        db, dealership_id=dealership_id, chip=chip, q=q, query=query, supplier_contact_id=supplier_contact_id
    )
    old = article_prices.articles_with_an_old_list_price(
        db, dealership_id=dealership_id, article_ids=[row.id for row in rows]
    )
    return PartsArticlePage(
        items=[PartsArticleSummary(**_summary_values(row, is_list_price_old=row.id in old)) for row in rows],
        next_cursor=next_cursor,
        total=total,
        total_is_estimate=total_is_estimate,
    )


@router.post(_BASE, response_model=PartsArticleRead, status_code=201)
def create_article(
    dealership_id: uuid.UUID,
    body: PartsArticleCreate,
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    article = articles.create_article(
        db,
        dealership_id=dealership_id,
        group_id=principal.group_id,
        actor_id=principal.user_id,
        values={name: getattr(body, name) for name in articles.FIELDS if name in PartsArticleCreate.model_fields},
        supplier_numbers=supplier_numbers(body),
        prices=price_changes(body.prices),
        confirm_double=body.confirm_double,
    )
    db.commit()
    db.refresh(article)
    return read_article(db, article, principal)


@router.get(f"{_BASE}/{{article_id}}", response_model=PartsArticleRead)
def get_article(
    dealership_id: uuid.UUID, article_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)
):
    guard(db, dealership_id, principal)
    return read_article(db, articles.get_article_or_404(db, dealership_id=dealership_id, article_id=article_id), principal)


@router.patch(f"{_BASE}/{{article_id}}", response_model=PartsArticleRead)
def change_article(
    dealership_id: uuid.UUID,
    article_id: uuid.UUID,
    body: PartsArticleUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    article = articles.change_article(
        db,
        dealership_id=dealership_id,
        group_id=principal.group_id,
        article_id=article_id,
        expected_version=if_match,
        actor_id=principal.user_id,
        changes={name: getattr(body, name) for name in body.model_fields_set if name in articles.FIELDS},
        supplier_numbers=supplier_numbers(body),
        prices=price_changes(body.prices),
        confirm_double=body.confirm_double,
        checked=body.checked,
        alternatives=(
            article_links.AlternativesChange(add=tuple(body.add_alternative_ids), remove=tuple(body.remove_alternative_ids))
            if body.add_alternative_ids or body.remove_alternative_ids
            else None
        ),
    )
    db.commit()
    db.refresh(article)
    return read_article(db, article, principal)


@router.get(
    f"{_BASE}/{{article_id}}/price-history",
    response_model=list[PartsArticlePriceHistoryRow],
    description=(
        "Every price of the article as it was entered, newest first, with the rows of every article merged into it "
        "(ruling 205). Purchase prices only for a reader who may see purchase prices."
    ),
)
def get_price_history(
    dealership_id: uuid.UUID,
    article_id: uuid.UUID,
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    article = articles.get_article_or_404(db, dealership_id=dealership_id, article_id=article_id)
    sees_purchase = may_read(
        "parts_purchase_prices",
        roles=principal.roles,
        is_dealer_manager=principal.is_dealer_manager,
        settings=read_settings_of(db, principal),
    )
    rows = article_prices.price_history(db, article)
    locations = {row.id: row for row in db.scalars(select(PartsLocation).where(PartsLocation.id.in_({r.parts_location_id for r in rows})))}
    others = {
        row.id: row.number
        for row in db.execute(select(Article.id, Article.number).where(Article.id.in_({r.article_id for r in rows} - {article.id})))
    }
    return [
        PartsArticlePriceHistoryRow(
            location_id=locations[row.parts_location_id].location_id,
            location_name=locations[row.parts_location_id].location_label,
            kind=row.kind,
            amount=row.amount,
            entered=row.entered,
            since=row.created_at,
            by_name=row.created_by_name,
            from_article_id=row.article_id if row.article_id != article.id else None,
            from_article_number=others.get(row.article_id),
        )
        for row in rows
        if sees_purchase or row.kind is not PriceKind.PURCHASE
    ]


@router.post(
    f"{_BASE}/{{article_id}}/merge",
    response_model=PartsArticleRead,
    description=(
        "Ruling 205: the article named in the body is merged into the one the path names, which stays (If-Match: its "
        "version; `articleVersion`: the other's). Refused while the two have different units, and — moving a shelf is "
        "shelf work — while the other is kept on a shelf and the Betrieb does not hold the module Parts "
        "(`parts_article_merge_needs_parts`)."
    ),
)
def merge_articles(
    dealership_id: uuid.UUID,
    article_id: uuid.UUID,
    body: PartsArticleMerge,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    article = article_merge.merge_articles(
        db,
        dealership_id=dealership_id,
        survivor_id=article_id,
        survivor_version=if_match,
        merged_id=body.article_id,
        merged_version=body.article_version,
        actor_id=principal.user_id,
        parts_module=holds_entitlement(db, principal, ModuleCode.PARTS),
    )
    db.commit()
    db.refresh(article)
    return read_article(db, article, principal)


@router.post(f"{_BASE}/{{article_id}}/list-price-confirmation", response_model=PartsArticleRead)
def confirm_list_price(
    dealership_id: uuid.UUID,
    article_id: uuid.UUID,
    body: PartsArticleListPriceConfirmation,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """«Listenpreis bestätigen» (ruling 220): the list price in force at the location is still
    right — recorded again with today's date and the user's name, so «list price old» goes. The
    article gets a new version. 422 `parts_list_price_missing` where the location has none."""

    guard(db, dealership_id, principal)
    article = articles.confirm_list_price(
        db,
        dealership_id=dealership_id,
        article_id=article_id,
        location_id=body.location_id,
        expected_version=if_match,
        actor_id=principal.user_id,
    )
    db.commit()
    db.refresh(article)
    return read_article(db, article, principal)
