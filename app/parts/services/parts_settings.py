"""Parts' settings P1 to P7 (KAN-963; Aftersales build slice 2, section 5; «Core data model
and settings» 8.2; rulings 175 and 189; ADR-214, ADR-258) and their readers.

- **P7** `parts.prices_entered`: the Betrieb keeps an article's list price and its price set
  by hand net or with VAT (ruling 189: «one switch, as for labour rates»). Nexotec cannot
  choose it for the Betrieb, so «not set» refuses — no list price and no price by hand can be
  entered without it — and it is an item of the setup checklist. A purchase price is always
  net and needs no P7.
- **P1** `parts.order_shelf_name`: what the location calls its order shelf. Quiet: the screen
  says «Auftragsregal» in its own language (a text is never shipped as a value, D-A-06).
- **P2** `parts.not_fitted_days`: days after which an arrived part counts as «not fitted».
  Quiet: nothing is listed.
- **P3** `parts.list_price_old_months`: months after which a list price counts as old
  (decision 122). Quiet: never marked.
- **P4** `parts.date_ahead_days`: how far ahead a date may lie, for every date field of
  Aftersales and Parts (decision 210). Quiet: a real date that is not past is enough.
- **P5** `parts.far_above_factor`: the factor from which a quantity is asked once more
  (decision 210). Quiet: nothing is «far above» by the factor — «a delivery above what is open
  is always asked» (section 5) whatever P5 says; that rule is the delivery's (KAN-967, KAN-1008).
- **P6** `parts.cancellation_unanswered_hours`: hours after which an open cancellation at the
  supplier counts as unanswered (decision 217). Quiet: never marked.

**The keys are `parts.*`, the module is `aftersales`** (ADR-258; rulings 190 and 195): the
area Parts works for every Betrieb with Aftersales, and the switch «Parts» only adds the shelf
and the organised parts store. A setting declared with the module `parts` would be 404 for a
Betrieb that can put a part on an order.

Each may differ per location (ruling 175). «Core data model and settings» 8.2 gives P1 the
scope «per location only»; the store has no such slot, so the Betrieb's own P1 names the order
shelf of every location that has not named its own — a deviation, said in the hand-over.

Nexotec ships no figure: every number is the Betrieb's. The bounds below refuse a value that
cannot be meant; that a factor keeps two decimals and the others none is the declaration's
own choice of how fine a number is typed. Declared here, where they are read, and registered by the
composition root `app/setting_registry.py` through `parts.public.register_settings`. P7, P3,
P4 and P5 are read by this ticket's article and field rules; P1 and P2 by the tickets that
build the order shelf and the list «parts without an order» (KAN-1006), P6 by the one
that builds the cancellation at the supplier (KAN-1008) — their readers ship here with the
declaration (`test_setting_keys_declared_and_read.py`).
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.errors import ConflictError
from app.core.money import PriceEntry
from app.platform.public import (
    SettingDeclaration,
    SettingKind,
    TextValue,
    WhenNotSet,
    read_setting,
    register_setting,
)

PRICES_ENTERED_KEY = "parts.prices_entered"
ORDER_SHELF_NAME_KEY = "parts.order_shelf_name"
NOT_FITTED_DAYS_KEY = "parts.not_fitted_days"
LIST_PRICE_OLD_MONTHS_KEY = "parts.list_price_old_months"
DATE_AHEAD_DAYS_KEY = "parts.date_ahead_days"
FAR_ABOVE_FACTOR_KEY = "parts.far_above_factor"
CANCELLATION_UNANSWERED_HOURS_KEY = "parts.cancellation_unanswered_hours"

# The module every Parts setting belongs to (ADR-258) — never `parts`.
_MODULE = "aftersales"

PRICES_ENTERED = SettingDeclaration(
    key=PRICES_ENTERED_KEY,
    module=_MODULE,
    kind=SettingKind.CHOICE,
    when_not_set=WhenNotSet.REFUSES,
    choices=(PriceEntry.NET.value, PriceEntry.GROSS.value),
    # «On the setup checklist» (section 5), linked to /administration/settings/parts.
    checklist_item=True,
)
ORDER_SHELF_NAME = SettingDeclaration(
    key=ORDER_SHELF_NAME_KEY,
    module=_MODULE,
    kind=SettingKind.TEXT,
    when_not_set=WhenNotSet.QUIET,
)
NOT_FITTED_DAYS = SettingDeclaration(
    key=NOT_FITTED_DAYS_KEY,
    module=_MODULE,
    kind=SettingKind.NUMBER,
    when_not_set=WhenNotSet.QUIET,
    minimum=Decimal(1),
    maximum=Decimal(365),
    unit="days",
)
LIST_PRICE_OLD_MONTHS = SettingDeclaration(
    key=LIST_PRICE_OLD_MONTHS_KEY,
    module=_MODULE,
    kind=SettingKind.NUMBER,
    when_not_set=WhenNotSet.QUIET,
    minimum=Decimal(1),
    maximum=Decimal(120),
    unit="months",
)
DATE_AHEAD_DAYS = SettingDeclaration(
    key=DATE_AHEAD_DAYS_KEY,
    module=_MODULE,
    kind=SettingKind.NUMBER,
    when_not_set=WhenNotSet.QUIET,
    minimum=Decimal(1),
    maximum=Decimal(3650),
    unit="days",
)
FAR_ABOVE_FACTOR = SettingDeclaration(
    key=FAR_ABOVE_FACTOR_KEY,
    module=_MODULE,
    kind=SettingKind.NUMBER,
    when_not_set=WhenNotSet.QUIET,
    # A factor of 1 asks about every quantity above its figure; below 1 it would ask about
    # quantities that are not above it at all.
    minimum=Decimal(1),
    maximum=Decimal(1000),
    decimals=2,
)
CANCELLATION_UNANSWERED_HOURS = SettingDeclaration(
    key=CANCELLATION_UNANSWERED_HOURS_KEY,
    module=_MODULE,
    kind=SettingKind.NUMBER,
    when_not_set=WhenNotSet.QUIET,
    minimum=Decimal(1),
    maximum=Decimal(720),
    unit="hours",
)

PARTS_SETTINGS = (
    PRICES_ENTERED,
    ORDER_SHELF_NAME,
    NOT_FITTED_DAYS,
    LIST_PRICE_OLD_MONTHS,
    DATE_AHEAD_DAYS,
    FAR_ABOVE_FACTOR,
    CANCELLATION_UNANSWERED_HOURS,
)


def register_settings() -> None:
    for declaration in PARTS_SETTINGS:
        register_setting(declaration)


def _whole(value: object) -> int | None:
    return int(value) if isinstance(value, Decimal) else None


def prices_entered_or_none(db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID | None) -> PriceEntry | None:
    """P7 at this location (None: the Betrieb's own): whether list prices and prices set by
    hand are kept net or with VAT, or None while it is not set — for a read that shows the gap."""

    read = read_setting(db, dealership_id=dealership_id, location_id=location_id, key="parts.prices_entered")
    return PriceEntry(read.value) if read.is_set and isinstance(read.value, str) else None


def prices_entered(db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID | None) -> PriceEntry:
    """P7 at this location; 409 `parts_prices_entry_basis_not_set` while it is not set (ruling 189): a list
    price or a price by hand cannot be kept without knowing what the figure includes."""

    basis = prices_entered_or_none(db, dealership_id=dealership_id, location_id=location_id)
    if basis is None:
        raise ConflictError(
            "Whether article prices are kept net or with VAT is not set for this business.",
            details={"reason": "parts_prices_entry_basis_not_set", "setting": PRICES_ENTERED_KEY},
        )
    return basis


def order_shelf_name(db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID, language: str) -> str | None:
    """P1: what this location calls its order shelf, in `language` where the Betrieb gave a
    translation; None while not set — the screen then says «Auftragsregal» in its own language."""

    read = read_setting(db, dealership_id=dealership_id, location_id=location_id, key="parts.order_shelf_name")
    return read.value.in_language(language) if read.is_set and isinstance(read.value, TextValue) else None


def not_fitted_days(db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID) -> int | None:
    """P2 at this location, or None: no arrived part is listed as «not fitted»."""

    read = read_setting(db, dealership_id=dealership_id, location_id=location_id, key="parts.not_fitted_days")
    return _whole(read.value) if read.is_set else None


def list_price_old_months(db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID) -> int | None:
    """P3 at this location, or None: no list price is marked old."""

    read = read_setting(db, dealership_id=dealership_id, location_id=location_id, key="parts.list_price_old_months")
    return _whole(read.value) if read.is_set else None


def date_ahead_days(db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID | None) -> int | None:
    """P4 at this location (None: the Betrieb's own), or None: any date that is not past will do."""

    read = read_setting(db, dealership_id=dealership_id, location_id=location_id, key="parts.date_ahead_days")
    return _whole(read.value) if read.is_set else None


def far_above_factor(db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID | None) -> Decimal | None:
    """P5 at this location (None: the Betrieb's own), or None: no quantity is «far above»."""

    read = read_setting(db, dealership_id=dealership_id, location_id=location_id, key="parts.far_above_factor")
    return read.value if read.is_set and isinstance(read.value, Decimal) else None


def cancellation_unanswered_hours(db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID) -> int | None:
    """P6 at this location, or None: no open cancellation is marked unanswered."""

    read = read_setting(
        db, dealership_id=dealership_id, location_id=location_id, key="parts.cancellation_unanswered_hours"
    )
    return _whole(read.value) if read.is_set else None
