"""A location's public page, resolved from the code in its address (KAN-1504; ADR-519; slice 10, O-1, O-2).

The first place where a stranger without a login reaches Nexotec. Rule 7 takes the tenant from the
token; an unauthenticated request has none, so ADR-519 rules the exception: its tenant comes only from
one server-side lookup of the page's code — this one (later also of a hashed visitor-link token,
AS10-03) — and from nothing the caller names. Platform owns the code because the next public page
(Sales, ruling 295) needs the same address per location (O-2).

`resolve_public_page` answers the page's Betrieb and location, or None for every refusal alike: a
malformed code (judged before any query), an unknown one, a location set inactive, a Betrieb that is
not open — being set up, suspended or offboarded (only an `active` dealer Betrieb trades; the
activation gate and the archive gate judge a session the same way) — or one that does not hold the
module `aftersales` at `now` (ruling 349: online booking is part of Aftersales). The caller answers
every None with the same «not found», so no branch says which reason applied.

Whether online booking is switched on for the location is Aftersales' setting (AS10-04) and is not
judged here: a page that is off is «closed», not «not found» (section 3.1).
"""

import dataclasses
import datetime as dt
import re
import uuid

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.permissions import ModuleCode
from app.platform.organisation.models.dealership import PUBLIC_PAGE_CODE_LENGTH, Dealership, DealershipStatus, Location
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from app.platform.organisation.services.dealer_dealerships import dealer_dealerships_only

# The shape `new_public_page_code` makes: the URL-safe base64 alphabet, exactly 22 characters.
_CODE_SHAPE = re.compile(rf"[A-Za-z0-9_-]{{{PUBLIC_PAGE_CODE_LENGTH}}}")


@dataclasses.dataclass(frozen=True)
class PublicPage:
    """Whose public page a code names: plain values, never a mapped row (ADR-162)."""

    dealership_id: uuid.UUID
    location_id: uuid.UUID


def is_public_page_code(code: str) -> bool:
    """Whether `code` has the shape of a page code — judged on the whole value, before any query."""

    return _CODE_SHAPE.fullmatch(code) is not None


def resolve_public_page(db: Session, code: str, *, now: dt.datetime) -> PublicPage | None:
    """The page `code` names, or None for every refusal (the module docstring lists them). One query,
    by the code alone; `now` is the moment the module's licence is judged at."""

    if not is_public_page_code(code):
        return None
    row = db.execute(
        select(Location.tenant_id, Location.id)
        .join(Dealership, Dealership.id == Location.tenant_id)
        .join(ModuleEntitlement, ModuleEntitlement.dealership_id == Dealership.id)
        .where(
            Location.public_page_code == code,
            Location.is_active.is_(True),
            Dealership.status == DealershipStatus.ACTIVE,
            dealer_dealerships_only(),
            ModuleEntitlement.module == ModuleCode.AFTERSALES,
            ModuleEntitlement.valid_from <= now,
            or_(ModuleEntitlement.valid_to.is_(None), ModuleEntitlement.valid_to > now),
        )
    ).first()
    if row is None:
        return None
    dealership_id, location_id = row
    return PublicPage(dealership_id=dealership_id, location_id=location_id)
