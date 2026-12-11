"""«Keep on the shelf» (KAN-963; slice 2, sections 3.1 and 3.19; ADR-258).

What the module Parts adds to the article: a **stock article**, kept at a location with its
storage place, minimum, target and preferred supplier (section 5). So this router carries
`parts` as a second gate beside `aftersales` — both must be held — and is listed as a switch
router in `test_sales_routers_carry_entitlement_gate.py`; the article itself, its prices
included, stays on `articles.py`, behind `aftersales` alone.

Every route is the Betrieb's own (tenant match; the platform tenant 404), asks the matrix row
`parts_articles` for writing (the role parts and the manager; the technician is on no row:
403), takes the article's `If-Match` where the article exists, and answers the whole article
(ADR-261 (4): the article is the aggregate).
"""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.concurrency import require_if_match
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import ModuleCode, ReadModule, require_entitlement, require_module_read, require_write
from app.db import get_db
from app.parts.api.articles import price_changes, read_article, supplier_numbers
from app.parts.api.master_data import guard
from app.parts.schemas.article import (
    PartsArticleRead,
    PartsArticleShelfWrite,
    PartsArticleStockKeeping,
    PartsStockArticleCreate,
)
from app.parts.services import article_shelf, articles

router = APIRouter(
    tags=["parts-articles"],
    route_class=IdempotentRoute,
    dependencies=[
        Depends(require_entitlement(ModuleCode.AFTERSALES)),
        Depends(require_entitlement(ModuleCode.PARTS)),
        Depends(require_module_read(ReadModule.WORKSHOP)),
    ],
)

_BASE = "/dealerships/{dealership_id}/parts"
_WRITE = require_write("parts_articles")


def _shelf(items: list[PartsArticleShelfWrite]) -> list[articles.ShelfChange]:
    return [
        articles.ShelfChange(
            location_id=item.location_id,
            fields={name: getattr(item, name) for name in article_shelf.SHELF_FIELDS if name in item.model_fields_set},
        )
        for item in items
    ]


@router.post(
    f"{_BASE}/stock-articles",
    response_model=PartsArticleRead,
    status_code=201,
    description="A new article that is kept on the shelf from the start: one location at least, each with its storage place.",
)
def create_stock_article(
    dealership_id: uuid.UUID,
    body: PartsStockArticleCreate,
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    article = articles.create_article(
        db,
        dealership_id=dealership_id,
        group_id=principal.group_id,
        actor_id=principal.user_id,
        values={name: getattr(body, name) for name in articles.FIELDS if name in PartsStockArticleCreate.model_fields},
        supplier_numbers=supplier_numbers(body),
        prices=price_changes(body.prices),
        shelf=_shelf(body.locations),
        confirm_double=body.confirm_double,
    )
    db.commit()
    db.refresh(article)
    return read_article(db, article, principal)


@router.put(
    f"{_BASE}/articles/{{article_id}}/stock-keeping",
    response_model=PartsArticleRead,
    description=(
        "«Keep on the shelf»: the article is a stock article afterwards, kept at every location named — in addition "
        "to those it is kept at already. A location named for the first time needs a storage place; a field not "
        "named is left as it is."
    ),
)
def keep_on_the_shelf(
    dealership_id: uuid.UUID,
    article_id: uuid.UUID,
    body: PartsArticleStockKeeping,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    article = articles.keep_on_the_shelf(
        db,
        dealership_id=dealership_id,
        group_id=principal.group_id,
        article_id=article_id,
        expected_version=if_match,
        actor_id=principal.user_id,
        shelf=_shelf(body.locations),
    )
    db.commit()
    db.refresh(article)
    return read_article(db, article, principal)


@router.delete(
    f"{_BASE}/articles/{{article_id}}/stock-keeping",
    response_model=PartsArticleRead,
    description="The article is without stock keeping again: it is kept at no location any more.",
)
def stop_stock_keeping(
    dealership_id: uuid.UUID,
    article_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    article = articles.take_off_the_shelf(
        db, dealership_id=dealership_id, article_id=article_id, expected_version=if_match, actor_id=principal.user_id
    )
    db.commit()
    db.refresh(article)
    return read_article(db, article, principal)


@router.delete(
    f"{_BASE}/articles/{{article_id}}/stock-keeping/{{location_id}}",
    response_model=PartsArticleRead,
    description=(
        "The article is no longer kept at this location. Kept at no other, it is without stock keeping again."
    ),
)
def stop_stock_keeping_at(
    dealership_id: uuid.UUID,
    article_id: uuid.UUID,
    location_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    article = articles.take_off_the_shelf(
        db,
        dealership_id=dealership_id,
        article_id=article_id,
        expected_version=if_match,
        actor_id=principal.user_id,
        location_id=location_id,
    )
    db.commit()
    db.refresh(article)
    return read_article(db, article, principal)
