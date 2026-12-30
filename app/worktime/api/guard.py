"""What every worktime route checks beside its role."""

import uuid

from fastapi import Depends, Path
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.errors import NotFoundError
from app.core.permissions import reaches_work_of
from app.core.tenancy import require_tenant_match
from app.db import get_db
from app.platform.public import is_platform_dealership

BASE = "/dealerships/{dealership_id}/worktime"


def guard(db: Session, dealership_id: uuid.UUID, principal: Principal) -> None:
    """The Betrieb's own and a dealer Betrieb, else 404."""

    require_tenant_match(dealership_id, principal)
    if is_platform_dealership(db, dealership_id):
        raise NotFoundError("Not found.")


def refuse_staff_at_work(
    dealership_id: uuid.UUID = Path(),
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
) -> None:
    """The gate of a router that tells of people, absences or presences: `guard`, and 404 for a Nexotec
    account outside a support session (`reaches_work_of`). These routes are behind no module, so no
    module gate asks it for them. `APIRouter(dependencies=[Depends(refuse_staff_at_work)])`; which routers
    carry it: `tests/architecture/test_worktime_people_routes_refuse_staff.py`."""

    guard(db, dealership_id, principal)
    if not reaches_work_of(principal, dealership_id):
        raise NotFoundError("Not found.")
