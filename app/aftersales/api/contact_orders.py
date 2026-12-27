"""How many workshop orders a contact has (KAN-1668). Behind the `aftersales` module switch (404 for a
Betrieb without it) and the matrix row `service_orders`, as the list the numbers open; the Betrieb is
the token's. Included before the order's router: `/service-orders/{order_id}` would take the path.
"""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.aftersales.schemas.contact_orders import ContactOrderCounts
from app.aftersales.services.contact_orders import count_by_contact
from app.core.auth import Principal
from app.core.permissions import ModuleCode, ReadModule, require_entitlement, require_module_read, require_read
from app.db import get_db

MOST_CONTACTS = 50

router = APIRouter(
    tags=["aftersales"],
    dependencies=[Depends(require_entitlement(ModuleCode.AFTERSALES)), Depends(require_module_read(ReadModule.WORKSHOP))],
)


@router.get(
    "/service-orders/contact-counts",
    response_model=list[ContactOrderCounts],
    description=(
        "KAN-1668: for each contact, how many of the Betrieb's workshop orders naming it as ordering party, invoice "
        "recipient or driver are open (not yet «Rechnungsbereit») and how many are done (from «Rechnungsbereit» on). "
        "An order naming it twice counts once, a cancelled one not at all. A contact no order names answers 0 and 0. "
        "`contactId` of `GET /v1/service-orders` lists the same orders."
    ),
)
def get_contact_order_counts(
    contact_id: list[uuid.UUID] = Query(alias="contactId", min_length=1, max_length=MOST_CONTACTS),
    except_order_id: uuid.UUID | None = Query(
        default=None, alias="exceptOrderId", description="An order left out, so its page can speak of the others."
    ),
    principal: Principal = Depends(require_read("service_orders")),
    db: Session = Depends(get_db),
):
    counts = count_by_contact(
        db, tenant_id=principal.tenant_id, contact_ids=contact_id, except_order_id=except_order_id
    )
    return [ContactOrderCounts(contact_id=each, open=found.open, done=found.done) for each, found in counts.items()]
