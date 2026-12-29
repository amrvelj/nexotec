"""KAN-1588: a contract holds its stock car from its creation on. A test about a car that is free
although a pending contract names it needs a contract from before that rule; it is made here."""

import uuid

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.inventory.public import release
from app.sales.models.contract import SalesContract
from app.sales.services.valuation_carry import own_session_factory


def from_before_the_rule(db: Session, contract: SalesContract) -> SalesContract:
    """The contract as the application before KAN-1588 left it: its car named, nothing reserved."""

    contract_id, tenant_id, reservation_id = contract.id, contract.tenant_id, contract.reservation_id
    assert reservation_id is not None
    db.commit()
    with own_session_factory(db, None)() as side:
        release(side, tenant_id=tenant_id, reservation_id=reservation_id, idempotency_key=f"test:{uuid.uuid4()}")
    db.execute(update(SalesContract).where(SalesContract.id == contract_id).values(reservation_id=None))
    db.commit()
    db.expire_all()
    return contract
