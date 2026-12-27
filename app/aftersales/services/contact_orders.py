"""How many workshop orders a contact has at the Betrieb, open and done, and which ones (KAN-1668).

- **One function decides** what is open and what is done: `standing_of`. Every count and the list's
  `contactOrders` use it. Open is an order not yet «Rechnungsbereit», done one that is; a cancelled
  order is neither, so it is not counted. A new `ServiceOrderState` belongs into `_STANDING`;
  `test_kan1668_contact_orders.py` fails until somebody has decided it.
  It is not `service_order.OPEN_STATES`, which says whether an order may still be changed.
- **A contact's orders** (`orders_of`) are the Betrieb's on which the contact stands as ordering party,
  as invoice recipient or as driver; one on which they hold two roles is one order. Another Betrieb's
  orders are never counted, the group's included (ADR-014: the contact is the group's, the order the
  Betrieb's).
- A contact is an id here (rule 2): one no order names answers 0 and 0, whoever's it is. After a merge
  the numbers are the surviving contact's, because `aftersales.contact_merged` moves the orders.
"""

from __future__ import annotations

import enum
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import func, or_, select, union
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState


class ContactOrders(str, enum.Enum):
    OPEN = "open"
    DONE = "done"


_STANDING: dict[ServiceOrderState, ContactOrders | None] = {
    ServiceOrderState.DRAFT: ContactOrders.OPEN,
    ServiceOrderState.ACCEPTED: ContactOrders.OPEN,
    ServiceOrderState.READY_FOR_BILLING: ContactOrders.DONE,
    ServiceOrderState.CANCELLED: None,
}

# The three roles a contact can hold on an order; each column has an index of its own.
_ROLES = (ServiceOrder.contact_id, ServiceOrder.invoice_recipient_contact_id, ServiceOrder.driver_contact_id)


@dataclass(frozen=True)
class OrderCounts:
    open: int
    done: int


def standing_of(state: ServiceOrderState) -> ContactOrders | None:
    """Open, done, or None: not counted."""

    return _STANDING[state]


def states_that_are(standing: ContactOrders) -> list[ServiceOrderState]:
    return [state for state in ServiceOrderState if standing_of(state) is standing]


def orders_of(contact_id: uuid.UUID, standing: ContactOrders | None) -> list[ColumnElement[bool]]:
    """What narrows the order list to a contact's orders; without a standing to all of them, the
    cancelled ones too."""

    named = or_(*(role == contact_id for role in _ROLES))
    return [named] if standing is None else [named, ServiceOrder.state.in_(states_that_are(standing))]


def count_by_contact(
    db: Session, *, tenant_id: uuid.UUID, contact_ids: Sequence[uuid.UUID], except_order_id: uuid.UUID | None = None
) -> dict[uuid.UUID, OrderCounts]:
    """One entry per id, in the order asked. `except_order_id` leaves that order out, so an order's
    page can speak of the others."""

    scope = [ServiceOrder.tenant_id == tenant_id]
    if except_order_id is not None:
        scope.append(ServiceOrder.id != except_order_id)
    # UNION, not UNION ALL: an order that names the contact twice is one row.
    named = union(
        *(
            select(ServiceOrder.id.label("order_id"), ServiceOrder.state.label("state"), role.label("contact_id")).where(
                *scope, role.in_(contact_ids)
            )
            for role in _ROLES
        )
    ).subquery()
    counted: dict[uuid.UUID, dict[ContactOrders, int]] = {contact_id: {} for contact_id in contact_ids}
    rows = db.execute(select(named.c.contact_id, named.c.state, func.count()).group_by(named.c.contact_id, named.c.state))
    for contact_id, state, number in rows:
        standing = standing_of(ServiceOrderState(state))
        if standing is not None:
            counted[contact_id][standing] = counted[contact_id].get(standing, 0) + number
    return {
        contact_id: OrderCounts(open=by.get(ContactOrders.OPEN, 0), done=by.get(ContactOrders.DONE, 0))
        for contact_id, by in counted.items()
    }
