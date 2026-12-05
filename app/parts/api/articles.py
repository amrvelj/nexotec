"""The article (KAN-963; slice 2, section 3.1; T2, T3, T4).

Every route sits behind the router-level `aftersales` gate and no other (ADR-258: the article
belongs to every Betrieb with Aftersales — section 3.19's left column; what only the module
Parts adds, «keep on the shelf» first, arrives on a router of its own), is the Betrieb's own
(tenant match; the platform tenant 404) and depends on the matrix row `parts_articles`: the
desk, the parts store and the auditor read, the role parts and the manager write. The
technician is not on the row (section 3.19): 403.

The list is the grid standard (`services/article_grid.py`): `chip`, `q`, `filter`, `sort`,
`limit`, `cursor`, and its columns at `…/grid-schema`. The search is decision 141's.
"""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.concurrency import require_if_match
from app.core.config import get_settings
from app.core.errors import BadRequestError
from app.core.idempotent_route import IdempotentRoute
from app.core.list_query import GridSchemaRead, parse_list_query
from app.core.permissions import ModuleCode, require_entitlement, require_read, require_write
from app.db import get_db
from app.parts.api.master_data import guard
from app.parts.models.article import Article
from app.parts.schemas.article import (
    PartsArticleCreate,
    PartsArticlePage,
    PartsArticleRead,
    PartsArticleSummary,
    PartsArticleSupplierNumberRead,
    PartsArticleUpdate,
)
from app.parts.services import article_grid, articles

router = APIRouter(
    tags=["parts-articles"],
    route_class=IdempotentRoute,
    dependencies=[Depends(require_entitlement(ModuleCode.AFTERSALES))],
)

settings = get_settings()

_BASE = "/dealerships/{dealership_id}/parts/articles"
_READ = require_read("parts_articles")
_WRITE = require_write("parts_articles")
_SUMMARY_FIELDS = tuple(PartsArticleSummary.model_fields)


def _summary_values(article: Article) -> dict:
    return {name: getattr(article, name) for name in _SUMMARY_FIELDS}


def _read(db: Session, article: Article) -> PartsArticleRead:
    view = articles.view(db, article)
    return PartsArticleRead(
        **_summary_values(article),
        article_group_id=article.article_group_id,
        unit_id=article.unit_id,
        unit_takes_decimals=view.unit_takes_decimals,
        supplier_numbers=[
            PartsArticleSupplierNumberRead(
                supplier_contact_id=number.contact_id, supplier_name=number.supplier_label, number=number.number
            )
            for number in view.supplier_numbers
        ],
        version=article.version,
    )


def _supplier_numbers(body: PartsArticleCreate | PartsArticleUpdate) -> list[articles.SupplierNumber] | None:
    if body.supplier_numbers is None:
        return None
    return [
        articles.SupplierNumber(contact_id=item.supplier_contact_id, number=item.number)
        for item in body.supplier_numbers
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


@router.get(_BASE, response_model=PartsArticlePage)
def list_articles(
    dealership_id: uuid.UUID,
    chip: str | None = Query(default=None, description="without_stock|unchecked|inactive"),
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
        db, dealership_id=dealership_id, chip=chip, q=q, query=query
    )
    return PartsArticlePage(
        items=[PartsArticleSummary(**_summary_values(row)) for row in rows],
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
        supplier_numbers=_supplier_numbers(body),
        confirm_double=body.confirm_double,
    )
    db.commit()
    db.refresh(article)
    return _read(db, article)


@router.get(f"{_BASE}/{{article_id}}", response_model=PartsArticleRead)
def get_article(
    dealership_id: uuid.UUID, article_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)
):
    guard(db, dealership_id, principal)
    return _read(db, articles.get_article_or_404(db, dealership_id=dealership_id, article_id=article_id))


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
        supplier_numbers=_supplier_numbers(body),
        confirm_double=body.confirm_double,
        checked=body.checked,
    )
    db.commit()
    db.refresh(article)
    return _read(db, article)
