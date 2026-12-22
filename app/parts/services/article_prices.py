"""An article's prices (KAN-963; Aftersales build slice 2, section 3.1; ADR-261 (2), (3)).

«Prices per location are set: purchase price, list price, price set by hand. A new line takes
the new price. No line that exists changes» (decision 107; check 106).

- **Append-only.** A new price is a new row with the next `sequence`, the time and the name of
  whoever entered it; no row is changed or deleted, and the price in force is the latest of
  its article, location and kind. «No such price from here on» is a row without an amount.
- **A price typed again as it stands writes nothing** — a save of the whole dialog must not
  make every price look new, or «list price old» would never show. `refresh=True` writes the
  row all the same: a part taken over from a supplier again refreshes list price and purchase
  price «with date and name» (section 3.1; the order calls it, KAN-964).
- **Net or with VAT** (P7, ruling 189): a purchase price is always net. A list price and a
  price set by hand are kept on P7's basis at the location — «inkl. MWST» while the Betrieb
  has not set it (KAN-1268). The user types each of them either way (Anto, 2026-12-21, «A»):
  the request says, per price, which side was typed (`listPriceEntered`, `manualPriceEntered`,
  else `entered` for both), and a price typed on the other side than P7 is converted to P7's
  side with the Betrieb's VAT rate by the core money calculation, exact and rounded once to the
  Rappen, half up (`core.money.Price`, `to_rappen`) — never relabelled; without a VAT rate the
  Betrieb's that cannot be done (409 `parts_vat_rate_not_set`). The row keeps the basis it was
  stored on, so changing P7 later changes no price.
- **The sales price a new line proposes** (ruling 69, decisions 105 and 106; checks 103, 104):
  the price set by hand; else the list price; else the purchase price plus the markup of the
  article group, rounded to the Rappen; else none. `propose_sales_price` is the one place that
  order lives; the line (KAN-964) calls it and adds «for a part taken over from a supplier the
  list price comes first» (ruling 19), which is the line's own.
- **«List price old»** (decision 122): the list price in force was entered more than P3 months
  ago at its location — older than the day that many calendar months back in Europe/Zurich.
  No P3: no list price is old. The user says an old list price is still right with
  «Listenpreis bestätigen» (ruling 220: `confirm_list_price`); saving the dialog with the price
  unchanged changes nothing.

The caller holds the article's row lock (`articles.py`): rows of one article are written one
after the other, which is what makes `sequence` an order.
"""

from __future__ import annotations

import calendar
import datetime as dt
import enum
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction

from sqlalchemy import ColumnElement, and_, exists, false, or_, select
from sqlalchemy.orm import Session, aliased

from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.money import Price, PriceEntry, to_rappen
from app.core.relative_dates import start_of_day, today_in_session_zone
from app.parts.models.article import Article
from app.parts.models.article_location import ArticlePrice, PartsLocation, PriceKind
from app.parts.models.supplier import LABEL_LENGTH
from app.parts.services import field_rules, parts_settings
from app.parts.services.locations import check_location, ensure_location_row, location_row
from app.platform.public import get_active_user_acting_in, get_dealership_or_404, get_user_display_labels

# The request's name of each kind's field, for a refusal that points at it.
FIELD_OF = {PriceKind.PURCHASE: "purchasePrice", PriceKind.LIST: "listPrice", PriceKind.MANUAL: "manualPrice"}


class PriceSource(str, enum.Enum):
    """Where a proposed sales price comes from (ruling 18: the line names its source)."""

    MANUAL = "manual"
    LIST = "list"
    PURCHASE_MARKUP = "purchase_markup"


@dataclass(frozen=True)
class LocationPrices:
    """The prices a request names for one location: only the kinds it names; an amount of None
    takes that price away. `entered` is what the screen showed for a list price or a price by
    hand."""

    location_id: uuid.UUID
    prices: Mapping[PriceKind, Decimal | None] = field(default_factory=dict)
    entered: PriceEntry | None = None
    # KAN-1268: the side one price was typed on, where the request says it for that price alone;
    # a kind not named here takes `entered`.
    entered_per_kind: Mapping[PriceKind, PriceEntry] = field(default_factory=dict)

    def entered_for(self, kind: PriceKind) -> PriceEntry | None:
        return self.entered_per_kind.get(kind, self.entered)


@dataclass(frozen=True)
class SalesPrice:
    amount: Decimal
    source: PriceSource
    # Whether `amount` is net or with VAT: as typed for a price by hand and a list price,
    # always net for a purchase price with its markup.
    entered: PriceEntry
    # Since when the price it comes from stands.
    since: dt.datetime


def in_force(db: Session, article_id: uuid.UUID) -> dict[tuple[uuid.UUID, PriceKind], ArticlePrice]:
    """The latest row per (Parts' location row, kind) of the article — a row without an amount
    included: the caller reads «no price» from it."""

    latest: dict[tuple[uuid.UUID, PriceKind], ArticlePrice] = {}
    rows = db.scalars(
        select(ArticlePrice).where(ArticlePrice.article_id == article_id).order_by(ArticlePrice.sequence.desc())
    )
    for row in rows:
        latest.setdefault((row.parts_location_id, row.kind), row)
    return latest


def price_history(db: Session, article: Article) -> list[ArticlePrice]:
    """Every price row of the article, and of every article merged into it (ruling 205: the
    other's price history moves over — read, never moved: the rows are append-only), newest
    first. Only the article's own rows are ever in force."""

    merged = select(Article.id).where(Article.merged_into_article_id == article.id)
    return list(
        db.scalars(
            select(ArticlePrice)
            .where((ArticlePrice.article_id == article.id) | ArticlePrice.article_id.in_(merged))
            .order_by(ArticlePrice.created_at.desc(), ArticlePrice.sequence.desc(), ArticlePrice.id.desc())
        )
    )


def actor_name(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID | None) -> str | None:
    """The name a price row freezes: the user as the Betrieb knows them; someone acting without
    working in it (Nexotec staff in a support session) by their account's name."""

    if user_id is None:
        return None
    user = get_active_user_acting_in(db, dealership_id=dealership_id, user_id=user_id)
    if user is not None:
        return user.label[:LABEL_LENGTH]
    shown = get_user_display_labels(db, {user_id}).get(user_id)
    return shown.label[:LABEL_LENGTH] if shown is not None else None


def _on_basis(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    location_id: uuid.UUID,
    amount: Decimal,
    said: PriceEntry | None,
    field_name: str,
) -> tuple[Decimal, PriceEntry]:
    """A list price or a price by hand as it is kept at this location: on P7's basis, the typed
    amount as typed where it was typed on that side, else the other side worked out exactly and
    rounded once to the Rappen (KAN-1268)."""

    basis = parts_settings.prices_entered(db, dealership_id=dealership_id, location_id=location_id)
    if said is None:
        raise UnprocessableEntityError(
            "Say whether the price was typed net or with VAT.",
            details={"reason": "parts_price_entry_basis_required", "field": field_name},
        )
    if said is basis:
        return amount, basis
    vat_rate = get_dealership_or_404(db, dealership_id).vat_rate
    if vat_rate is None:
        raise ConflictError(
            "The business has no VAT rate, so a price typed on the other side cannot be worked out.",
            details={"reason": "parts_vat_rate_not_set", "field": field_name},
        )
    typed = Price(amount=amount, entered=said, vat_rate=vat_rate)
    kept = to_rappen(typed.net if basis is PriceEntry.NET else typed.gross)
    # The figure kept obeys the one rule for a price as the typed one did (no column overflow).
    return field_rules.check_price(kept, field=field_name), basis


def set_prices(
    db: Session,
    article: Article,
    changes: Sequence[LocationPrices],
    *,
    actor_id: uuid.UUID | None,
    refresh: bool = False,
    prefix: str = "prices",
) -> None:
    """Append a row for every price in `changes` that differs from the one in force — with
    `refresh`, also for one that stands. The n-th item's refusals point at `{prefix}.{n}.…`.
    Flushes."""

    current = in_force(db, article.id)
    name: str | None = None
    named = False
    seen: set[uuid.UUID] = set()
    for index, change in enumerate(changes):
        at = f"{prefix}.{index}"
        if change.location_id in seen:
            raise UnprocessableEntityError(
                "A request names a location once.",
                details={"reason": "parts_location_twice", "field": f"{at}.locationId"},
            )
        seen.add(change.location_id)
        location = location_row(db, dealership_id=article.tenant_id, location_id=change.location_id)
        if location is None:
            check_location(db, dealership_id=article.tenant_id, location_id=change.location_id, field=f"{at}.locationId")
        for kind in PriceKind:
            if kind not in change.prices:
                continue
            field_name = f"{at}.{FIELD_OF[kind]}"
            typed = change.prices[kind]
            amount = None if typed is None else field_rules.check_price(typed, field=field_name)
            entered: PriceEntry | None = None
            if kind is not PriceKind.PURCHASE and amount is not None:
                amount, entered = _on_basis(
                    db,
                    dealership_id=article.tenant_id,
                    location_id=change.location_id,
                    amount=amount,
                    said=change.entered_for(kind),
                    field_name=field_name,
                )
            standing = current.get((location.id, kind)) if location is not None else None
            if standing is None and amount is None:
                # Nothing to take away.
                continue
            if (
                standing is not None
                and standing.amount == amount
                and standing.entered is entered
                and (not refresh or amount is None)
            ):
                continue
            if location is None:
                location = ensure_location_row(
                    db,
                    dealership_id=article.tenant_id,
                    location_id=change.location_id,
                    actor_id=actor_id,
                    field=f"{at}.locationId",
                )
            if not named:
                name, named = actor_name(db, dealership_id=article.tenant_id, user_id=actor_id), True
            db.add(
                ArticlePrice(
                    tenant_id=article.tenant_id,
                    article_id=article.id,
                    parts_location_id=location.id,
                    kind=kind,
                    sequence=standing.sequence + 1 if standing is not None else 1,
                    amount=amount,
                    entered=entered,
                    created_by=actor_id,
                    created_by_name=name,
                )
            )
    db.flush()


def confirm_list_price(
    db: Session, article: Article, *, location_id: uuid.UUID, actor_id: uuid.UUID | None
) -> None:
    """«Listenpreis bestätigen» (ruling 220): the list price in force at the location is entered
    again — the same amount, kept the same way (net or with VAT, as it was typed), with today's
    date and the user's name — so «list price old» goes. 422 `parts_list_price_missing` where the
    location has no list price. Flushes."""

    location = location_row(db, dealership_id=article.tenant_id, location_id=location_id)
    standing = in_force(db, article.id).get((location.id, PriceKind.LIST)) if location is not None else None
    if location is None or standing is None or standing.amount is None:
        raise UnprocessableEntityError(
            "This location has no list price to confirm.",
            details={"reason": "parts_list_price_missing", "field": "locationId"},
        )
    db.add(
        ArticlePrice(
            tenant_id=article.tenant_id,
            article_id=article.id,
            parts_location_id=location.id,
            kind=PriceKind.LIST,
            sequence=standing.sequence + 1,
            amount=standing.amount,
            entered=standing.entered,
            created_by=actor_id,
            created_by_name=actor_name(db, dealership_id=article.tenant_id, user_id=actor_id),
        )
    )
    db.flush()


def propose_sales_price(
    *,
    manual: ArticlePrice | None,
    list_price: ArticlePrice | None,
    purchase: ArticlePrice | None,
    markup_percent: Decimal | None,
) -> SalesPrice | None:
    """The sales price a new line proposes, from the prices in force at one location and the
    markup of the article's group; None: the price field stays empty and the advisor types."""

    if manual is not None and manual.amount is not None and manual.entered is not None:
        return SalesPrice(manual.amount, PriceSource.MANUAL, manual.entered, manual.created_at)
    if list_price is not None and list_price.amount is not None and list_price.entered is not None:
        return SalesPrice(list_price.amount, PriceSource.LIST, list_price.entered, list_price.created_at)
    if purchase is not None and purchase.amount is not None and markup_percent is not None:
        # Decision 106: on the net purchase price, to the Rappen.
        with_markup = Fraction(purchase.amount) * (100 + Fraction(markup_percent)) / 100
        return SalesPrice(to_rappen(with_markup), PriceSource.PURCHASE_MARKUP, PriceEntry.NET, purchase.created_at)
    return None


def _months_before(day: dt.date, months: int) -> dt.date:
    total = day.year * 12 + (day.month - 1) - months
    year, month = divmod(total, 12)
    return dt.date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def list_price_cutoffs(
    db: Session, *, dealership_id: uuid.UUID, locations: Iterable[PartsLocation], now: dt.datetime | None = None
) -> dict[uuid.UUID, dt.datetime]:
    """Per Parts location row with P3 set: the moment before which a list price is old."""

    today, _zone = today_in_session_zone(now)
    cutoffs: dict[uuid.UUID, dt.datetime] = {}
    for location in locations:
        months = parts_settings.list_price_old_months(db, dealership_id=dealership_id, location_id=location.location_id)
        if months is not None:
            cutoffs[location.id] = start_of_day(_months_before(today, months))
    return cutoffs


def is_old(list_price: ArticlePrice | None, cutoff: dt.datetime | None) -> bool:
    if list_price is None or list_price.amount is None or cutoff is None:
        return False
    since = list_price.created_at
    if since.tzinfo is None:
        since = since.replace(tzinfo=dt.UTC)
    return since < cutoff


def list_price_old_clause(
    db: Session, *, dealership_id: uuid.UUID, now: dt.datetime | None = None
) -> ColumnElement[bool]:
    """Articles that carry the mark «list price old» at one of the Betrieb's locations."""

    locations = db.scalars(select(PartsLocation).where(PartsLocation.tenant_id == dealership_id))
    cutoffs = list_price_cutoffs(db, dealership_id=dealership_id, locations=locations, now=now)
    if not cutoffs:
        return false()
    standing, later = aliased(ArticlePrice), aliased(ArticlePrice)
    return exists().where(
        standing.article_id == Article.id,
        standing.kind == PriceKind.LIST,
        standing.amount.is_not(None),
        or_(
            *(
                and_(standing.parts_location_id == location_id, standing.created_at < cutoff)
                for location_id, cutoff in cutoffs.items()
            )
        ),
        ~exists().where(
            later.article_id == standing.article_id,
            later.parts_location_id == standing.parts_location_id,
            later.kind == standing.kind,
            later.sequence > standing.sequence,
        ),
    )


def articles_with_an_old_list_price(
    db: Session, *, dealership_id: uuid.UUID, article_ids: Iterable[uuid.UUID], now: dt.datetime | None = None
) -> set[uuid.UUID]:
    ids = list(article_ids)
    if not ids:
        return set()
    clause = list_price_old_clause(db, dealership_id=dealership_id, now=now)
    return set(db.scalars(select(Article.id).where(Article.id.in_(ids), clause)))
