"""The API shapes of what Parts keeps about a supplier (KAN-963; slice 2, section 3.2; T14, T15)."""

import uuid
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AfterValidator, ConfigDict, Field, validate_email

from app.core.schemas import CamelModel
from app.parts.models.supplier import (
    ACCOUNT_NUMBER_LENGTH,
    NOTE_LENGTH,
    ORDER_EMAIL_LENGTH,
    PERIOD_DAYS_MAXIMUM,
    SHOP_URL_LENGTH,
)


def _a_shop_address(value: str) -> str:
    """An absolute http(s) address (ADR-267 (5)): the screen opens it in a new tab, so nothing
    else — `javascript:` least of all — is kept. Blank clears the field (the service)."""

    cleaned = value.strip()
    if not cleaned:
        return cleaned
    if any(character.isspace() or not character.isprintable() for character in cleaned):
        raise ValueError("an address has no spaces or control characters.")
    try:
        parts = urlsplit(cleaned)
        host = parts.hostname
    except ValueError:
        raise ValueError("this is not an address.") from None
    if parts.scheme.lower() not in ("http", "https") or not host:
        raise ValueError("the shop's address starts with http:// or https://.")
    return cleaned


def _an_order_email(value: str) -> str:
    """One e-mail address, validated as the product's other e-mail fields are. Blank clears."""

    cleaned = value.strip()
    if not cleaned:
        return cleaned
    return validate_email(cleaned)[1]


ShopUrl = Annotated[str, Field(max_length=SHOP_URL_LENGTH), AfterValidator(_a_shop_address)]
OrderEmail = Annotated[str, Field(max_length=ORDER_EMAIL_LENGTH), AfterValidator(_an_order_email)]
PeriodDays = Annotated[int, Field(ge=1, le=PERIOD_DAYS_MAXIMUM)]
Note = Annotated[str, Field(max_length=NOTE_LENGTH)]


class PartsSupplierRead(CamelModel):
    # The contact's id: a supplier is addressed by it (Parts' own row may not exist yet).
    contact_id: uuid.UUID
    # The contact's name, as Contact has it now.
    name: str
    # A business contact holding the role «supplier» today (ruling 199). False: the contact
    # lost the role — what Parts kept is shown, and nothing is saved.
    is_supplier: bool
    account_number: str | None
    shop_url: str | None
    order_email: str | None
    # «Übliche Lieferzeit und Touren» and «Bestellen bis»: free text.
    delivery_note: str | None
    order_by: str | None
    return_days: int | None
    old_parts_return_days: int | None
    # 0 while Parts keeps nothing about the supplier: the If-Match of the first save.
    version: int


class PartsSupplierList(CamelModel):
    items: list[PartsSupplierRead]


class PartsSupplierUpdate(CamelModel):
    """The fields named are saved; null or blank clears one."""

    # An unknown field is a schema 422, never silently dropped.
    model_config = ConfigDict(extra="forbid")

    account_number: Annotated[str, Field(max_length=ACCOUNT_NUMBER_LENGTH)] | None = None
    shop_url: ShopUrl | None = None
    order_email: OrderEmail | None = None
    delivery_note: Note | None = None
    order_by: Note | None = None
    return_days: PeriodDays | None = None
    old_parts_return_days: PeriodDays | None = None
