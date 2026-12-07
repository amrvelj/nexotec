"""KAN-963 test support for Parts: a Betrieb with (or without) Aftersales and the switch
«Parts», and a token as a session mints it."""

import uuid

from sqlalchemy.orm import Session

from app.core.auth import AccessRole, create_access_token
from app.core.permissions import ModuleCode
from app.platform.organisation.models.dealership import Dealership
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from app.platform.organisation.services.entitlement import list_active_modules
from tests import setup_checklist_support as s
from tests.identity_support import create_dealership
from tests.token_support import dealer_group_of

AFTERSALES = (ModuleCode.AFTERSALES,)
WITH_PARTS = (ModuleCode.AFTERSALES, ModuleCode.PARTS)


def betrieb(client, db: Session, *, modules: tuple[ModuleCode, ...] = AFTERSALES) -> uuid.UUID:
    dealership_id = uuid.UUID(create_dealership(client))
    for module in modules:
        db.add(ModuleEntitlement(dealership_id=dealership_id, module=module))
    db.commit()
    return dealership_id


def headers(
    client,
    db: Session,
    dealership_id: uuid.UUID,
    *,
    roles: frozenset[AccessRole] = frozenset(),
    manager: bool = False,
    user: dict | None = None,
) -> dict[str, str]:
    """A token as a session mints it: the Betrieb's real modules and their version. `user`
    names someone who exists already (or nobody: the platform tenant homes staff only)."""

    user = user or s.manager(client, db, dealership_id, isDealerManager=manager)
    db.expire_all()
    dealership = db.get(Dealership, dealership_id)
    token = create_access_token(
        user_id=uuid.UUID(user["id"]),
        tenant_id=dealership_id,
        group_id=dealer_group_of(dealership_id),
        roles=frozenset(roles),
        is_dealer_manager=manager,
        entitlements=list_active_modules(db, dealership_id) if dealership is not None else None,
        entitlements_version=dealership.entitlements_version if dealership is not None else 0,
    )
    return {"Authorization": f"Bearer {token}"}


def base(dealership_id: uuid.UUID) -> str:
    return f"/v1/dealerships/{dealership_id}/parts"
