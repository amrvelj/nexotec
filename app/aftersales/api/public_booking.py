"""Online booking's public routes (KAN-1504; ADR-519; slice 10, O-1, O-2, O-13).

The first routes of Nexotec a stranger without a login calls. Every one of them:

- lives under `/v1/public/booking/{pageCode}`, owned by Aftersales (O-2). The session guard and the
  archive gate treat `/v1/public/` as front door (`platform/identity/session_guard.py`): a staff
  cookie or bearer the visitor's browser carries is neither judged nor touched;
- carries no principal and no module gate: there is no token to read a tenant or an entitlement
  from. The tenant comes from one server-side lookup of the page's code
  (`platform.public.resolve_public_page`), which also judges the location, the Betrieb and the
  module `aftersales` (ruling 349) — a ruled exception to rule 7 (ADR-519);
- takes no id of a Betrieb, a location, a resource or a service, in its path, query or body
  (`tests/architecture/test_public_routes_have_no_principal.py`, check 1152);
- answers every refusal with the one «not found» — a malformed code, an unknown one, a location set
  inactive, a Betrieb not open or without the module: the same status, code and body (check 1102);
- is never cached and sends no referrer.

The limits against misuse (AS10-02, ADR-423) and the page's own read (AS10-05) come with their tickets.
"""

from fastapi import APIRouter, Depends, Path, Response
from sqlalchemy.orm import Session

from app.aftersales.schemas.public_booking import PublicBookingPageProbe
from app.core.base import utcnow
from app.core.errors import NotFoundError
from app.db import get_db
from app.platform.public import resolve_public_page

router = APIRouter(prefix="/public/booking", tags=["public-booking"])

# Never kept by a proxy or the browser, never a referrer to the garage's website or anyone else.
_PUBLIC_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


@router.get(
    "/{pageCode}",
    response_model=PublicBookingPageProbe,
    description=(
        "KAN-1504: whether the booking page of this code may be shown. Unauthenticated; the code alone names "
        "the location. Every refusal is the same 404."
    ),
)
def probe_public_booking_page(
    response: Response,
    page_code: str = Path(alias="pageCode"),
    db: Session = Depends(get_db),
) -> PublicBookingPageProbe:
    if resolve_public_page(db, page_code, now=utcnow()) is None:
        raise NotFoundError("Not found.")
    response.headers.update(_PUBLIC_HEADERS)
    return PublicBookingPageProbe(page_code=page_code)
