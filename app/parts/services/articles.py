"""The article (KAN-963; Aftersales build slice 2, section 3.1; ADR-261, ADR-267 (6)).

What this module keeps, and section 3.1's sentence for each:

- **New article, by hand**: our number, name, article group, unit; manufacturer and
  manufacturer's number; a supplier's number per supplier. Refused without an article group or
  a unit (the request names both; the dialog proposes the Betrieb's default group, rulings
  213 and 219) and for a number the Betrieb already uses — compared without
  case, dashes and spaces (decision 204; 409 `parts_article_number_taken`).
- **The double** (decision 94; check 102): an article with the same manufacturer and
  manufacturer's number exists — a 409 `parts_article_double` that names it, until the
  request confirms (`confirm_double`). A warning, never a rule: both may exist.
- **States**: active or inactive. An inactive article keeps everything; «it asks first when
  the article has stock, holds or an open purchase» arrives with those (KAN-965 on).
- **«In the house, is not ordered»** (ruling 192): a tick on an article without stock
  keeping. Every article is without stock keeping until «keep on the shelf» lands with the
  article's shelf data; the table refuses the tick on a stock article.
- **«New, not checked»** (decision 122): `create_article(…, unchecked=True)` is what the
  order calls when a part is taken over from a supplier (ruling 78; KAN-1006). The mark is
  taken away here, by whoever may change articles — never set again.
- **The purchase unit** (decisions 135, 210): a typed name and its content in stock units,
  both or neither; the content is a quantity in the stock unit (a unit without decimals takes
  a whole number) and more than one.
- **«Keep on the shelf»** (module Parts): a stock article, with a storage place per location
  (decision 93; `article_shelf.py`). The article is a stock article exactly while it has a
  shelf row; taken off the last shelf it is without stock keeping again and its shelf rows
  are gone. «The kind cannot be changed back while the article has stock, holds or an open
  purchase» (decision 204) arrives with those (KAN-965 on).
- **Prices per location** (`article_prices.py`): purchase price, list price, price set by
  hand — append-only rows; a save names the prices it sets.
- **A supplier's number**: one per article and supplier. The supplier is named by his
  contact; Parts' own row for him is made when the first article names him
  (`suppliers.ensure_supplier_row`, which also refuses a contact that is no business holding
  the role). A number that stands is never checked again: a supplier who lost the role keeps
  what names him.

Every write takes the locks of the supplier contacts it names — they come before every other
lock in Parts (`locks.py`), in one order — then the Betrieb's master-data lock, so the number
check, the double check and a group's or unit's «in use» cannot race; then the article's row,
then its numbers, shelf rows and prices (the order `supplier_references.move_to_survivor`
keeps too). The article is the aggregate: its supplier numbers, shelf rows and prices change
with its one version (`If-Match`). A save that changes
nothing writes nothing. Every write is audited; the caller checks the right and commits.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.concurrency import check_version
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.money import PriceEntry
from app.core.text_collation import TextSortKey
from app.parts.models.article import Article, ArticleKind, ArticleSupplierNumber, fold_number
from app.parts.models.article_location import ArticlePrice, PartsLocation, PriceKind
from app.parts.models.master_data import ArticleGroup, Unit
from app.parts.models.supplier import Supplier
from app.parts.services import article_links, article_prices, article_shelf, field_rules
from app.parts.services.article_links import ArticleRef
from app.parts.services.article_prices import LocationPrices, SalesPrice
from app.parts.services.article_search import rebuild_search_text
from app.parts.services.article_shelf import ShelfChange
from app.parts.services.locks import lock_master_data, lock_supplier_contacts
from app.parts.services.suppliers import ensure_supplier_row

ENTITY_TYPE = "parts_article"
# The article's own fields a request may set, in the order T4 shows them.
FIELDS = (
    "number",
    "name",
    "article_group_id",
    "unit_id",
    "manufacturer",
    "manufacturer_number",
    "in_house",
    "purchase_unit_name",
    "purchase_unit_content",
    "is_active",
    # Decision 121: the article that replaces this one (`article_links.check_successor`).
    "replaced_by_article_id",
)
_REQUIRED = frozenset({"number", "name", "article_group_id", "unit_id"})
_TICKS = frozenset({"in_house", "is_active"})
_CONTENT_SCALE = Decimal("0.001")
_PRICE_SCALE = Decimal("0.0001")


@dataclass(frozen=True)
class SupplierNumber:
    """A supplier's number for an article, as a request names it: by the supplier's contact."""

    contact_id: uuid.UUID
    number: str


@dataclass(frozen=True)
class SupplierNumberView:
    contact_id: uuid.UUID
    supplier_label: str
    number: str


@dataclass(frozen=True)
class PriceView:
    amount: Decimal
    # How a list price or a price by hand was typed; None for a purchase price (always net).
    entered: PriceEntry | None
    since: dt.datetime
    by_name: str | None


@dataclass(frozen=True)
class ShelfView:
    storage_place: str
    minimum: Decimal | None
    target: Decimal | None
    preferred_supplier_contact_id: uuid.UUID | None
    preferred_supplier_label: str | None


@dataclass(frozen=True)
class LocationView:
    """The article at one location of the Betrieb: where it is kept (a stock article) and its
    prices in force."""

    location_id: uuid.UUID
    location_label: str
    shelf: ShelfView | None
    purchase_price: PriceView | None
    list_price: PriceView | None
    manual_price: PriceView | None
    # The mark «list price old» (decision 122) at this location.
    list_price_old: bool
    # What a new line would propose here (ruling 69), or None: the advisor types.
    sales_price: SalesPrice | None


@dataclass(frozen=True)
class ArticleView:
    article: Article
    unit_takes_decimals: bool
    supplier_numbers: list[SupplierNumberView]
    locations: list[LocationView]
    replaced_by: ArticleRef | None
    alternatives: list[ArticleRef]
    merged_into: ArticleRef | None

    @property
    def is_list_price_old(self) -> bool:
        return any(location.list_price_old for location in self.locations)


def _not_found() -> NotFoundError:
    return NotFoundError("The article was not found.")


def _refuse(reason: str, message: str, **details: Any) -> UnprocessableEntityError:
    return UnprocessableEntityError(message, details={"reason": reason, **details})


def get_article_or_404(db: Session, *, dealership_id: uuid.UUID, article_id: uuid.UUID, lock: bool = False) -> Article:
    """The Betrieb's article; another Betrieb's is a 404 (rule 7)."""

    stmt = select(Article).where(Article.tenant_id == dealership_id, Article.id == article_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    article = db.scalar(stmt)
    if article is None:
        raise _not_found()
    return article


def refuse_if_merged(article: Article) -> None:
    """A merged article is no longer changed (ruling 205): its number finds the one it was
    merged into, which is the article to change."""

    if article.merged_into_article_id is not None:
        raise ConflictError(
            "This article was merged into another one; change that one.",
            details={"reason": "parts_article_merged", "mergedIntoArticleId": str(article.merged_into_article_id)},
        )


def _numbers(db: Session, article_id: uuid.UUID) -> list[tuple[ArticleSupplierNumber, Supplier]]:
    rows = db.execute(
        select(ArticleSupplierNumber, Supplier)
        .join(Supplier, Supplier.id == ArticleSupplierNumber.supplier_id)
        .where(ArticleSupplierNumber.article_id == article_id)
        .order_by(TextSortKey(Supplier.contact_label), ArticleSupplierNumber.id)
    )
    return [(number, supplier) for number, supplier in rows]


def _price_view(row: ArticlePrice | None) -> PriceView | None:
    if row is None or row.amount is None:
        return None
    return PriceView(amount=row.amount, entered=row.entered, since=row.created_at, by_name=row.created_by_name)


def _locations(db: Session, article: Article, *, now: dt.datetime | None) -> list[LocationView]:
    prices = article_prices.in_force(db, article.id)
    shelf = {item.row.parts_location_id: item for item in article_shelf.shelf_rows(db, article.id)}
    row_ids = {row_id for row_id, _kind in prices} | set(shelf)
    if not row_ids:
        return []
    rows = list(
        db.scalars(
            select(PartsLocation)
            .where(PartsLocation.id.in_(row_ids))
            .order_by(TextSortKey(PartsLocation.location_label), PartsLocation.id)
        )
    )
    cutoffs = article_prices.list_price_cutoffs(db, dealership_id=article.tenant_id, locations=rows, now=now)
    markup = db.scalar(select(ArticleGroup.markup_percent).where(ArticleGroup.id == article.article_group_id))
    views: list[LocationView] = []
    for row in rows:
        kept = shelf.get(row.id)
        purchase = prices.get((row.id, PriceKind.PURCHASE))
        list_price = prices.get((row.id, PriceKind.LIST))
        manual = prices.get((row.id, PriceKind.MANUAL))
        views.append(
            LocationView(
                location_id=row.location_id,
                location_label=row.location_label,
                shelf=None
                if kept is None
                else ShelfView(
                    storage_place=kept.row.storage_place,
                    minimum=kept.row.minimum,
                    target=kept.row.target,
                    preferred_supplier_contact_id=kept.preferred_supplier.contact_id
                    if kept.preferred_supplier
                    else None,
                    preferred_supplier_label=kept.preferred_supplier.contact_label if kept.preferred_supplier else None,
                ),
                purchase_price=_price_view(purchase),
                list_price=_price_view(list_price),
                manual_price=_price_view(manual),
                list_price_old=article_prices.is_old(list_price, cutoffs.get(row.id)),
                sales_price=article_prices.propose_sales_price(
                    manual=manual, list_price=list_price, purchase=purchase, markup_percent=markup
                ),
            )
        )
    return views


def view(db: Session, article: Article, *, now: dt.datetime | None = None) -> ArticleView:
    takes_decimals = db.scalar(select(Unit.takes_decimals).where(Unit.id == article.unit_id))
    return ArticleView(
        article=article,
        unit_takes_decimals=bool(takes_decimals),
        supplier_numbers=[
            SupplierNumberView(
                contact_id=supplier.contact_id, supplier_label=supplier.contact_label, number=number.number
            )
            for number, supplier in _numbers(db, article.id)
        ],
        locations=_locations(db, article, now=now),
        replaced_by=_ref(db, article.replaced_by_article_id),
        alternatives=article_links.refs(db, article_links.alternative_ids(db, article.id)),
        merged_into=_ref(db, article.merged_into_article_id),
    )


def _ref(db: Session, article_id: uuid.UUID | None) -> ArticleRef | None:
    found = article_links.refs(db, [article_id]) if article_id is not None else []
    return found[0] if found else None


def _audit(db: Session, article: Article) -> dict[str, Any]:
    snapshot: dict[str, Any] = {}
    for name in (*FIELDS, "kind", "is_unchecked"):
        value = getattr(article, name)
        if isinstance(value, uuid.UUID):
            value = str(value)
        elif isinstance(value, Decimal):
            # As the column keeps it, so a save of «10» over «10.000» changes nothing.
            value = str(value.quantize(_CONTENT_SCALE))
        elif isinstance(value, ArticleKind):
            value = value.value
        snapshot[_camel(name)] = value
    snapshot["alternativeArticleIds"] = sorted(str(other) for other in article_links.alternative_ids(db, article.id))
    snapshot["mergedIntoArticleId"] = str(article.merged_into_article_id) if article.merged_into_article_id else None
    snapshot["supplierNumbers"] = sorted(
        (
            {"contactId": str(supplier.contact_id), "number": number.number}
            for number, supplier in _numbers(db, article.id)
        ),
        key=lambda item: item["contactId"],
    )
    snapshot["shelf"] = sorted(
        (
            {
                "locationId": str(item.location.location_id),
                "storagePlace": item.row.storage_place,
                "minimum": _level(item.row.minimum),
                "target": _level(item.row.target),
                "preferredSupplierContactId": str(item.preferred_supplier.contact_id)
                if item.preferred_supplier
                else None,
            }
            for item in article_shelf.shelf_rows(db, article.id)
        ),
        key=lambda item: item["locationId"],
    )
    # The prices in force; `sequence` tells a price entered again from the one that stood.
    locations = _location_ids(db, article.id)
    snapshot["prices"] = sorted(
        (
            {
                "locationId": str(locations[row.parts_location_id]),
                "kind": row.kind.value,
                "amount": str(row.amount.quantize(_PRICE_SCALE)) if row.amount is not None else None,
                "entered": row.entered.value if row.entered is not None else None,
                "sequence": row.sequence,
            }
            for row in article_prices.in_force(db, article.id).values()
        ),
        key=lambda item: (item["locationId"], item["kind"]),
    )
    return snapshot


def _level(value: Decimal | None) -> str | None:
    return str(value.quantize(_CONTENT_SCALE)) if value is not None else None


def _location_ids(db: Session, article_id: uuid.UUID) -> dict[uuid.UUID, uuid.UUID]:
    """Parts' location row -> platform's location id, for the rows the article's prices name."""

    rows = db.execute(
        select(PartsLocation.id, PartsLocation.location_id).where(
            PartsLocation.id.in_(select(ArticlePrice.parts_location_id).where(ArticlePrice.article_id == article_id))
        )
    )
    return {row_id: location_id for row_id, location_id in rows}


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.title() for part in rest)


def _required(name: str) -> UnprocessableEntityError:
    return _refuse("parts_article_field_required", "This field is required.", field=_camel(name))


def _values(changes: dict[str, Any], *, creating: bool) -> dict[str, Any]:
    """The fields as they are kept: a text with its whitespace collapsed, and nothing rather
    than blank. A required field cannot be emptied; a tick sent as null is left as it is."""

    unknown = set(changes) - set(FIELDS)
    if unknown:
        raise TypeError(f"{ENTITY_TYPE} has no {sorted(unknown)}")
    cleaned: dict[str, Any] = {}
    for name in FIELDS:
        if name not in changes:
            if creating and name in _REQUIRED:
                raise _required(name)
            continue
        value = changes[name]
        if isinstance(value, str):
            value = " ".join(value.split()) or None
        if value is None:
            if name in _REQUIRED:
                raise _required(name)
            if name in _TICKS or creating:
                continue
        cleaned[name] = value
    return cleaned


def _check_number(db: Session, article: Article) -> None:
    if not fold_number(article.number):
        raise _refuse("parts_article_number_blank", "An article number has a letter or a digit.", field="number")
    other = db.execute(
        select(Article.id, Article.number, Article.merged_into_article_id).where(
            Article.tenant_id == article.tenant_id, Article.number_key == article.number_key, Article.id != article.id
        )
    ).first()
    if other is not None:
        # A merged article's number finds the one it went into (ruling 205): that one is named.
        holder = other.merged_into_article_id or other.id
        raise ConflictError(
            "The business already has an article with this number.",
            details={
                "reason": "parts_article_number_taken",
                "field": "number",
                "articleId": str(holder),
                "number": other.number,
            },
        )


def _check_master_data(db: Session, article: Article) -> Unit:
    group = db.scalar(
        select(ArticleGroup.id).where(
            ArticleGroup.tenant_id == article.tenant_id, ArticleGroup.id == article.article_group_id
        )
    )
    if group is None:
        raise _refuse(
            "parts_article_group_unknown", "The article group is not one of this business's.", field="articleGroupId"
        )
    unit = db.scalar(select(Unit).where(Unit.tenant_id == article.tenant_id, Unit.id == article.unit_id))
    if unit is None:
        raise _refuse("parts_unit_unknown", "The unit is not one of this business's.", field="unitId")
    return unit


def _check_purchase_unit(article: Article, unit: Unit) -> None:
    name, content = article.purchase_unit_name, article.purchase_unit_content
    if (name is None) != (content is None):
        raise _refuse(
            "parts_purchase_unit_incomplete",
            "A purchase unit has a name and a content, both or neither.",
            field="purchaseUnitContent" if content is None else "purchaseUnitName",
        )
    if content is None:
        return
    field_rules.check_quantity(content, takes_decimals=unit.takes_decimals, field="purchaseUnitContent")
    if content <= 1:
        raise _refuse(
            "parts_purchase_unit_content_not_above_one", "A pack is more than one unit.", field="purchaseUnitContent"
        )


def _check_double(db: Session, article: Article, *, confirmed: bool) -> None:
    if confirmed or article.manufacturer_key is None or article.manufacturer_number_key is None:
        return
    # A merged article's pair is the pair of the one it went into (ruling 205): that one is the
    # double, and is named.
    found = db.execute(
        select(Article.merged_into_article_id, Article.id)
        .where(
            Article.tenant_id == article.tenant_id,
            Article.manufacturer_number_key == article.manufacturer_number_key,
            Article.manufacturer_key == article.manufacturer_key,
            Article.id != article.id,
        )
        .order_by(Article.number_key)
    ).all()
    holders = {merged_into or own for merged_into, own in found} - {article.id}
    other = (
        db.execute(
            select(Article.id, Article.number, Article.name).where(Article.id.in_(holders)).order_by(Article.number_key)
        ).first()
        if holders
        else None
    )
    if other is not None:
        raise ConflictError(
            "An article with this manufacturer and manufacturer's number exists.",
            details={
                "reason": "parts_article_double",
                "articleId": str(other.id),
                "number": other.number,
                "name": other.name,
            },
        )


def _clean_supplier_numbers(supplier_numbers: list[SupplierNumber]) -> dict[uuid.UUID, str]:
    wanted: dict[uuid.UUID, str] = {}
    for index, item in enumerate(supplier_numbers):
        number = " ".join(item.number.split())
        if not number:
            raise _refuse(
                "parts_supplier_number_blank",
                "A supplier's number is not blank.",
                field=f"supplierNumbers.{index}.number",
            )
        if item.contact_id in wanted:
            raise _refuse(
                "parts_supplier_number_twice",
                "An article has one number per supplier.",
                field=f"supplierNumbers.{index}.supplierContactId",
            )
        wanted[item.contact_id] = number
    return wanted


def _lock_for_write(db: Session, *, dealership_id: uuid.UUID, contacts: Iterable[uuid.UUID]) -> None:
    """The locks of every supplier contact the request names — first, sorted (`locks.py`) —
    then the Betrieb's master-data lock."""

    lock_supplier_contacts(db, contacts)
    lock_master_data(db, dealership_id)


def _apply_supplier_numbers(
    db: Session, article: Article, wanted: dict[uuid.UUID, str], *, group_id: uuid.UUID, actor_id: uuid.UUID | None
) -> None:
    """Make the article's supplier numbers what `wanted` says. A supplier named anew gets his
    row here (his contact's lock is held: `ensure_supplier_row` takes it again, which waits on
    nobody); one that stands is not asked about again."""

    current = {supplier.contact_id: number for number, supplier in _numbers(db, article.id)}
    for contact_id, number in current.items():
        if contact_id not in wanted:
            db.delete(number)
        elif number.number != wanted[contact_id]:
            number.number = wanted[contact_id]
            number.updated_by = actor_id
    for index, (contact_id, text) in enumerate(wanted.items()):
        if contact_id in current:
            continue
        try:
            supplier = ensure_supplier_row(
                db, dealership_id=article.tenant_id, group_id=group_id, contact_id=contact_id, actor_id=actor_id
            )
        except NotFoundError:
            # Not the article's 404: the request names a contact the group does not have, or
            # one merged into another since the screen read it.
            raise _refuse(
                "parts_article_supplier_unknown",
                "This supplier is not a contact of the group.",
                field=f"supplierNumbers.{index}.supplierContactId",
            ) from None
        db.add(
            ArticleSupplierNumber(
                tenant_id=article.tenant_id,
                article_id=article.id,
                supplier_id=supplier.id,
                number=text,
                created_by=actor_id,
                updated_by=actor_id,
            )
        )
    db.flush()


def _check_in_house(article: Article) -> None:
    """Ruling 192: the tick is for an article without stock keeping."""

    if article.in_house and article.kind is ArticleKind.STOCK:
        raise _refuse(
            "parts_in_house_stock_article",
            "A stock article cannot be marked «in the house, is not ordered».",
            field="inHouse",
        )


def _check_levels_fit(db: Session, article: Article, unit: Unit) -> None:
    """A unit that takes no decimals cannot follow a minimum or a target that has them."""

    if unit.takes_decimals:
        return
    for item in article_shelf.shelf_rows(db, article.id):
        for level in (item.row.minimum, item.row.target):
            if level is not None and level != level.to_integral_value():
                raise _refuse("parts_quantity_not_whole", "This unit takes whole numbers only.", field="unitId")


def _contacts(supplier_numbers: Iterable[uuid.UUID], shelf: Sequence[ShelfChange] | None) -> set[uuid.UUID]:
    return set(supplier_numbers) | article_shelf.contacts_named(shelf or ())


def _needs_a_shelf() -> UnprocessableEntityError:
    return _refuse("parts_storage_place_required", "A stock article has a storage place.", field="locations")


def create_article(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    group_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    values: dict[str, Any],
    supplier_numbers: list[SupplierNumber] | None = None,
    prices: Sequence[LocationPrices] = (),
    shelf: Sequence[ShelfChange] | None = None,
    confirm_double: bool = False,
    unchecked: bool = False,
) -> Article:
    """A new article, active. With `shelf` it is a stock article kept where `shelf` says (the
    caller is behind the module Parts) — at one location at least; without, it has no stock
    keeping. `unchecked` marks it «new, not checked» (decision 122)."""

    cleaned = _values(values, creating=True)
    wanted = _clean_supplier_numbers(supplier_numbers or [])
    if shelf is not None and not shelf:
        raise _needs_a_shelf()
    _lock_for_write(db, dealership_id=dealership_id, contacts=_contacts(wanted, shelf))
    article = Article(
        tenant_id=dealership_id,
        kind=ArticleKind.STOCK if shelf is not None else ArticleKind.WITHOUT_STOCK,
        is_unchecked=unchecked,
        created_by=actor_id,
        updated_by=actor_id,
        **cleaned,
    )
    _check_number(db, article)
    unit = _check_master_data(db, article)
    _check_purchase_unit(article, unit)
    _check_in_house(article)
    _check_double(db, article, confirmed=confirm_double)
    db.add(article)
    db.flush()
    _apply_supplier_numbers(db, article, wanted, group_id=group_id, actor_id=actor_id)
    if shelf is not None:
        article_shelf.apply_shelf(db, article, unit, shelf, group_id=group_id, actor_id=actor_id)
    article_prices.set_prices(db, article, prices, actor_id=actor_id)
    rebuild_search_text(db, article)
    db.flush()
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=article.id,
        tenant_id=dealership_id,
        action="create",
        actor_id=actor_id,
        after=_audit(db, article),
    )
    return article


def _change(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    article_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
    contacts: Iterable[uuid.UUID],
    apply: Callable[[Article], None],
) -> Article:
    """One change of the aggregate: the locks in their order, the version, `apply`, and — only
    where something is different afterwards — the search text, the next version and the audit
    entry."""

    _lock_for_write(db, dealership_id=dealership_id, contacts=contacts)
    article = get_article_or_404(db, dealership_id=dealership_id, article_id=article_id, lock=True)
    check_version(article.version, expected_version, entity_name="Article")
    refuse_if_merged(article)
    before = _audit(db, article)
    apply(article)
    db.flush()
    after = _audit(db, article)
    if after == before:
        return article
    rebuild_search_text(db, article)
    article.version += 1
    article.updated_by = actor_id
    db.flush()
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=article.id,
        tenant_id=dealership_id,
        action="update",
        actor_id=actor_id,
        before=before,
        after=after,
    )
    return article


def change_article(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    group_id: uuid.UUID,
    article_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
    changes: dict[str, Any],
    supplier_numbers: list[SupplierNumber] | None = None,
    prices: Sequence[LocationPrices] = (),
    confirm_double: bool = False,
    checked: bool = False,
    refresh_prices: bool = False,
    alternatives: article_links.AlternativesChange | None = None,
) -> Article:
    """Applies the fields in `changes` (the PATCH's fields set); `supplier_numbers`, when given,
    is the article's whole list afterwards; `alternatives` the pairs made and taken away; `prices`
    are the prices the request names.
    `checked` takes «new, not checked» away. `refresh_prices` enters a price again though it
    stands (a part taken over from a supplier again, KAN-964)."""

    cleaned = _values(changes, creating=False)
    wanted = _clean_supplier_numbers(supplier_numbers) if supplier_numbers is not None else None

    def apply(article: Article) -> None:
        identity = (article.manufacturer_key, article.manufacturer_number_key)
        unit_before = article.unit_id
        for name, value in cleaned.items():
            if getattr(article, name) != value:
                setattr(article, name, value)
        if checked:
            article.is_unchecked = False
        _check_number(db, article)
        unit = _check_master_data(db, article)
        _check_purchase_unit(article, unit)
        _check_in_house(article)
        if article.unit_id != unit_before:
            _check_levels_fit(db, article, unit)
        if (article.manufacturer_key, article.manufacturer_number_key) != identity:
            _check_double(db, article, confirmed=confirm_double)
        if "replaced_by_article_id" in cleaned:
            article_links.check_successor(db, article)
        if alternatives is not None:
            linked, unlinked = article_links.change_alternatives(db, article, alternatives, actor_id=actor_id)
            article_links.audit_the_other_side(db, article, linked=linked, unlinked=unlinked, actor_id=actor_id)
        if wanted is not None:
            _apply_supplier_numbers(db, article, wanted, group_id=group_id, actor_id=actor_id)
        article_prices.set_prices(db, article, prices, actor_id=actor_id, refresh=refresh_prices)

    return _change(
        db,
        dealership_id=dealership_id,
        article_id=article_id,
        expected_version=expected_version,
        actor_id=actor_id,
        contacts=wanted or (),
        apply=apply,
    )


def confirm_list_price(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    article_id: uuid.UUID,
    location_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
) -> Article:
    """«Listenpreis bestätigen» (ruling 220): the location's list price stands, re-dated — a new
    price row, so a new version of the article and an audit entry."""

    def apply(article: Article) -> None:
        article_prices.confirm_list_price(db, article, location_id=location_id, actor_id=actor_id)

    return _change(
        db,
        dealership_id=dealership_id,
        article_id=article_id,
        expected_version=expected_version,
        actor_id=actor_id,
        contacts=(),
        apply=apply,
    )


def keep_on_the_shelf(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    group_id: uuid.UUID,
    article_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
    shelf: Sequence[ShelfChange],
) -> Article:
    """«Keep on the shelf» (module Parts): the article is a stock article afterwards, kept at
    every location `shelf` names — a location named for the first time needs a storage place,
    one the article is kept at already keeps what `shelf` does not name (check 197). An
    article that is not kept anywhere yet needs one location at least."""

    def apply(article: Article) -> None:
        unit = _check_master_data(db, article)
        article.kind = ArticleKind.STOCK
        _check_in_house(article)
        article_shelf.apply_shelf(db, article, unit, shelf, group_id=group_id, actor_id=actor_id)
        if not article_shelf.shelf_rows(db, article.id):
            raise _needs_a_shelf()

    return _change(
        db,
        dealership_id=dealership_id,
        article_id=article_id,
        expected_version=expected_version,
        actor_id=actor_id,
        contacts=article_shelf.contacts_named(shelf),
        apply=apply,
    )


def take_off_the_shelf(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    article_id: uuid.UUID,
    expected_version: int,
    actor_id: uuid.UUID | None,
    location_id: uuid.UUID | None = None,
) -> Article:
    """The article is no longer kept at `location_id` (None: anywhere). Kept nowhere, it is
    without stock keeping again. Nothing can stand in the way yet: stock, holds and open
    purchases — which refuse this (decision 204) — arrive with KAN-965 on."""

    def apply(article: Article) -> None:
        if article_shelf.remove_shelf(db, article, location_id=location_id) == 0:
            article.kind = ArticleKind.WITHOUT_STOCK

    return _change(
        db,
        dealership_id=dealership_id,
        article_id=article_id,
        expected_version=expected_version,
        actor_id=actor_id,
        contacts=(),
        apply=apply,
    )


__all__ = [
    "ENTITY_TYPE",
    "FIELDS",
    "ArticleView",
    "LocationPrices",
    "LocationView",
    "PriceView",
    "ShelfChange",
    "ShelfView",
    "SupplierNumber",
    "SupplierNumberView",
    "change_article",
    "create_article",
    "get_article_or_404",
    "keep_on_the_shelf",
    "take_off_the_shelf",
    "view",
]
