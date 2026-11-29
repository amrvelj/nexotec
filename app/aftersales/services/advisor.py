"""The workshop order's responsible advisor (KAN-866; slice section 3.2 and
3.8, decision 18, check 20 «the advisor is told»).

`advisor_user_id` is who the order belongs to at the desk — the creator by
default, a colleague after a change on the order or a hand-over, nobody once a
leaver's open orders went to the unassigned queue (D-A-35). It follows Sales'
responsible seller (`.claude/rules/sales.md`, «The responsible seller») rule
for rule:

- The advisor must act in the order's Betrieb and be active or invited —
  `platform.public.get_active_user_acting_in`, platform's one rule for whoever
  is responsible for an open record (the seller's and the contact advisor's
  too). A creator who does not act there (platform staff, say) leaves the
  order without one.
- `created_by` stays who typed the order (A-RULE-5).
- The label beside the id is rule 2's copy of the user's name, read when the
  advisor is set; `aftersales.order_labels` refreshes it nightly
  (`order_references.refresh_order_labels`), a deactivated user's kept.
- Changing it is a change of the order's people (table 3.1, last row): open
  orders only, If-Match, the role `aftersales` (ruling 180: every decision at
  the desk is open to it).

The advisor is told when a decline, a delete or a stop of a job releases its
planner bookings (`booking_releases.decide` states the fact; platform's
consumer raises the notification, ADR-172) — never about their own change.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.aftersales.models.service_order import ServiceOrder
from app.core.base import utcnow
from app.core.errors import UnprocessableEntityError
from app.platform.public import ActingUser, get_active_user_acting_in

LABEL_LENGTH = 200

NO_ADVISOR: dict[str, Any] = {"advisor_user_id": None, "advisor_label": None, "advisor_label_refreshed_at": None}


def _acting(db: Session, *, tenant_id: uuid.UUID, user_id: uuid.UUID | None) -> ActingUser | None:
    if user_id is None:
        return None
    return get_active_user_acting_in(db, dealership_id=tenant_id, user_id=user_id)


def default_advisor(db: Session, *, tenant_id: uuid.UUID, actor_id: uuid.UUID | None) -> dict[str, Any]:
    """The columns a new order starts with: its creator, when they act in the Betrieb."""

    user = _acting(db, tenant_id=tenant_id, user_id=actor_id)
    if user is None:
        return dict(NO_ADVISOR)
    return {"advisor_user_id": user.id, "advisor_label": user.label[:LABEL_LENGTH], "advisor_label_refreshed_at": utcnow()}


def resolve_advisor_change(db: Session, *, tenant_id: uuid.UUID, advisor_user_id: uuid.UUID | None) -> dict[str, Any]:
    """An advisor set on the order: someone who acts in this Betrieb and holds or
    awaits access (422 otherwise, never naming who they are elsewhere); null
    leaves the order without one."""

    if advisor_user_id is None:
        return dict(NO_ADVISOR)
    user = _acting(db, tenant_id=tenant_id, user_id=advisor_user_id)
    if user is None:
        raise UnprocessableEntityError(
            "advisorUserId is not an active user of your business.",
            details={"reason": "service_order_advisor_not_acting", "advisorUserId": str(advisor_user_id)},
        )
    return {
        "advisor_user_id": advisor_user_id,
        "advisor_label": user.label[:LABEL_LENGTH],
        "advisor_label_refreshed_at": utcnow(),
    }


def apply_advisor(order: ServiceOrder, advisor: dict[str, Any]) -> None:
    order.advisor_user_id = advisor["advisor_user_id"]
    order.advisor_label = advisor["advisor_label"]
    order.advisor_label_refreshed_at = advisor["advisor_label_refreshed_at"]
