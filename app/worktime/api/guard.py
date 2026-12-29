"""What every worktime route checks beside its role."""

import uuid

from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.errors import NotFoundError
from app.core.tenancy import require_tenant_match
from app.platform.public import is_platform_dealership

BASE = "/dealerships/{dealership_id}/worktime"


def guard(db: Session, dealership_id: uuid.UUID, principal: Principal) -> None:
    """The Betrieb's own and a dealer Betrieb, else 404."""

    require_tenant_match(dealership_id, principal)
    if is_platform_dealership(db, dealership_id):
        raise NotFoundError("Not found.")
