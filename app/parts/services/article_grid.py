"""The articles list (KAN-963; slice 2, T2) on the list-query layer (`app.core.list_query`;
ADR-179, `.claude/rules/ui-grid.md`: every column sorts and filters server-side).

The registry holds the fields a row of the list carries. Every persisted column of `Article`
is a registry column or on `ARTICLE_EXCLUDED_COLUMNS` with the reason it is not one (ADR-060;
`tests/parts/test_kan963_article_grid.py` holds the two lists to the model, so a new column
fails until someone decides). The article group and the unit are shown by their names, read
where they live (`Article.article_group_name`, `Article.unit_name`).

The chips narrow the list; the search (decision 141) is `article_search`. A row also carries
the marks in `ROW_MARKS`: worked out per location and setting, they are no column of the
article, so the grid neither sorts nor filters by them — their chip narrows the list instead.
«List price old» (decision 122, P3) is here; stock, held and free, «under minimum» and «check
stock» arrive with what they count (KAN-965). The article number is an identifier and keeps byte order;
word columns sort under `nexotec_text_sort` (ADR-190).
"""

from __future__ import annotations

import uuid

from sqlalchemy import ColumnElement, Select, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.list_query import ColumnSpec, GridSchemaRead, ListQuery, Registry, grid_schema, run_list_query
from app.core.pagination import count_capped
from app.parts.models.article import Article, ArticleKind, ArticleSupplierNumber
from app.parts.models.article_location import ArticleLocation
from app.parts.models.supplier import Supplier
from app.parts.services.article_prices import list_price_old_clause
from app.parts.services.article_search import search_clauses

_GROUP_NAME = Article.article_group_name  # type: ignore[attr-defined]
_UNIT_NAME = Article.unit_name  # type: ignore[attr-defined]
_SUCCESSOR_NUMBER = Article.replaced_by_number  # type: ignore[attr-defined]

_L = "parts.articles.columns."

ARTICLE_COLUMNS: Registry = (
    ColumnSpec("number", Article.number, "text", _L + "number", default_visible=True),
    ColumnSpec("name", Article.name, "text", _L + "name", default_visible=True),
    ColumnSpec("articleGroupName", _GROUP_NAME, "text", _L + "articleGroup", default_visible=True),
    ColumnSpec(
        "kind",
        Article.kind,
        "enum",
        _L + "kind",
        default_visible=True,
        enum=ArticleKind,
        enum_label_prefix="parts.article.kind",
    ),
    # One click away, hidden by default.
    ColumnSpec("unitName", _UNIT_NAME, "text", _L + "unit"),
    ColumnSpec("manufacturer", Article.manufacturer, "text", _L + "manufacturer"),
    ColumnSpec("manufacturerNumber", Article.manufacturer_number, "text", _L + "manufacturerNumber"),
    ColumnSpec("isActive", Article.is_active, "boolean", _L + "isActive"),
    ColumnSpec("isUnchecked", Article.is_unchecked, "boolean", _L + "isUnchecked"),
    ColumnSpec("inHouse", Article.in_house, "boolean", _L + "inHouse"),
    ColumnSpec("purchaseUnitName", Article.purchase_unit_name, "text", _L + "purchaseUnitName"),
    ColumnSpec("purchaseUnitContent", Article.purchase_unit_content, "number", _L + "purchaseUnitContent"),
    ColumnSpec("replacedByNumber", _SUCCESSOR_NUMBER, "text", _L + "replacedByNumber"),
    ColumnSpec("createdAt", Article.created_at, "datetime", _L + "createdAt"),
    ColumnSpec("updatedAt", Article.updated_at, "datetime", _L + "updatedAt"),
)

ARTICLE_EXCLUDED_COLUMNS: dict[str, str] = {
    "id": "the row's identity; the list opens the article by it",
    "tenant_id": "the list's scope (rule 7), the same for every row",
    "version": "If-Match bookkeeping, no business fact",
    "number_key": "the number as two numbers are compared (decision 204); shown by `number`",
    "article_group_id": "the group's id; shown by `articleGroupName`",
    "unit_id": "the unit's id; shown by `unitName`",
    "manufacturer_key": "the manufacturer as the double is compared (decision 94); shown by `manufacturer`",
    "manufacturer_number_key": "the manufacturer's number as it is compared; shown by `manufacturerNumber`",
    "search_text": "the folded text the search reads (decision 141); every part of it is a column or the search's",
    "created_by": "a user id with no label column; the article's history names who created it",
    "updated_by": "a user id with no label column; the article's history names who changed it",
    "replaced_by_article_id": "the successor's id; shown by `replacedByNumber`, the article's read names it whole",
    "merged_into_article_id": "a merged article is no longer listed (ruling 205); its read names the one it went into",
}

DEFAULT_ARTICLE_SORT = (("number", "asc"),)

# «Alle» is no chip. The marks of T2 that exist before stock.
CHIPS = ("without_stock", "unchecked", "inactive", "list_price_old")

# A row's marks that are no column (the module's docstring): API name → its chip.
ROW_MARKS: dict[str, str] = {"isListPriceOld": "list_price_old"}


def article_grid_schema() -> GridSchemaRead:
    """The served schema of the articles list, as `parts.public` hands it to the type
    generator (scripts/generate_openapi_schema.py; ADR-047)."""

    return grid_schema(ARTICLE_COLUMNS)


def _chip_clause(db: Session, *, dealership_id: uuid.UUID, chip: str | None) -> list[ColumnElement[bool]]:
    """What a chip narrows the Betrieb's listed articles to; «Alle» (`None`) narrows nothing."""

    if chip == "without_stock":
        return [Article.kind == ArticleKind.WITHOUT_STOCK]
    if chip == "unchecked":
        return [Article.is_unchecked.is_(True)]
    if chip == "inactive":
        return [Article.is_active.is_(False)]
    if chip == "list_price_old":
        return [list_price_old_clause(db, dealership_id=dealership_id)]
    return []


def _listed(dealership_id: uuid.UUID) -> Select:
    # A merged article is no longer listed: its number finds the one it was merged into.
    return select(Article).where(Article.tenant_id == dealership_id, Article.merged_into_article_id.is_(None))


def chip_counts(db: Session, *, dealership_id: uuid.UUID) -> dict[str | None, tuple[int, bool]]:
    """KAN-1076: per chip of T2 («Alle» is `None`), how many of the Betrieb's listed articles it
    holds and whether that is an estimate — each counted as the list counts its total
    (`count_capped`: exact below the threshold, the threshold and «estimate» above it), so the
    work is bounded however large the Betrieb's article list."""

    threshold = get_settings().count_exact_threshold
    return {
        chip: count_capped(
            db,
            _listed(dealership_id).where(*_chip_clause(db, dealership_id=dealership_id, chip=chip)),
            threshold=threshold,
        )
        for chip in (None, *CHIPS)
    }


def list_articles(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    chip: str | None,
    q: str | None,
    query: ListQuery,
    supplier_contact_id: uuid.UUID | None = None,
) -> tuple[list[Article], str | None, int, bool]:
    """A page of the Betrieb's articles: the chip, the search and a supplier (T15's articles: a
    number of his, or preferred at a location) narrow it, `query` filters and sorts over
    `ARTICLE_COLUMNS`."""

    # A merged article is no longer listed: its number finds the one it was merged into.
    stmt: Select = select(Article).where(Article.merged_into_article_id.is_(None))
    stmt = stmt.where(*_chip_clause(db, dealership_id=dealership_id, chip=chip))
    stmt = stmt.where(*search_clauses(db, dealership_id=dealership_id, q=q))
    if supplier_contact_id is not None:
        his = select(Supplier.id).where(Supplier.tenant_id == dealership_id, Supplier.contact_id == supplier_contact_id)
        stmt = stmt.where(
            Article.id.in_(select(ArticleSupplierNumber.article_id).where(ArticleSupplierNumber.supplier_id.in_(his)))
            | Article.id.in_(select(ArticleLocation.article_id).where(ArticleLocation.preferred_supplier_id.in_(his)))
        )
    return run_list_query(
        db,
        stmt,
        model=Article,
        scope=[Article.tenant_id == dealership_id],
        query=query,
        count_threshold=get_settings().count_exact_threshold,
    )


__all__ = [
    "ARTICLE_COLUMNS",
    "ARTICLE_EXCLUDED_COLUMNS",
    "CHIPS",
    "DEFAULT_ARTICLE_SORT",
    "ROW_MARKS",
    "article_grid_schema",
    "chip_counts",
    "list_articles",
]
