"""A reset of Nexotec's own test Betrieb, asked for by its Geschäftsführer (KAN-962 PR-7; ADR-310
as amended; Anto's D1 = A).

`POST /platform/test-dealership/reset` - the manager of a trading Betrieb marked as Nexotec's test
one asks for the reset of his own Betrieb (the token's), never in production; 202 with the open
request, the same one while it is open. The seed carries it out at its next run, on staging at the
next deploy (`services/dealership_reset.py`). No screen offers it: a session with no person present
asks at the end of its run (KAN-962 PR-8).
"""

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.idempotent_route import IdempotentRoute
from app.core.schemas import CamelModel
from app.db import get_db
from app.platform.administration.services import dealership_reset

router = APIRouter(tags=["platform-operations"], route_class=IdempotentRoute)


class TestDealershipResetRead(CamelModel):
    # Not a test class: pytest collects classes named Test* from the modules it imports.
    __test__ = False

    id: uuid.UUID
    dealership_id: uuid.UUID
    requested_at: dt.datetime
    requested_by: uuid.UUID
    # Null while the request is open: the seed stamps it when it archives the Betrieb.
    archived_at: dt.datetime | None


@router.post(
    "/platform/test-dealership/reset", response_model=TestDealershipResetRead, status_code=status.HTTP_202_ACCEPTED
)
def request_test_dealership_reset(
    principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)
):
    """Ask for a reset of Nexotec's own test business (KAN-962 D1 = A): its manager, outside
    production. The seed archives the business at its next run and makes a new one with the same
    sign-ins; until then everything works as before. 403 for anyone else, and in production."""

    request = dealership_reset.request_reset(
        db,
        dealership_id=principal.tenant_id,
        user_id=principal.user_id,
        is_dealer_manager=principal.is_dealer_manager,
    )
    db.commit()
    return TestDealershipResetRead.model_validate(request, from_attributes=True)
