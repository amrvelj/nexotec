"""KAN-952 (Anto, 2026-12-03, option 1): «drain on demand». Staging runs no
outbox worker (ADR-081 option D), so no event is ever delivered there and a
flow across modules cannot be tested. Before a test session a platform admin
delivers the pending events once: this route runs `app.worker`'s own
consumers over what is due, in the web process, then one pass over the
marketplace feeds recorded as due (KAN-1032) and one over the due rows whose
moment has come (KAN-1912; their handlers registered at the web app's start,
`app/due_handler_registry.py`, KAN-1921), and returns. Nothing keeps running
and no daily job runs; while the session clicks, nothing more is delivered
until the next drain.

Since KAN-962 PR-6 (Anto's D2 = A, ADR-310 as amended) the manager of an
active Betrieb marked as Nexotec's own test one may drain too, so a session
with no person present can deliver what its flow needs. Who may is platform's
rule (`platform.public.on_demand_delivery`), which the session's
`mayDeliverEventsOnDemand` asks as well. The delivery is the same for both:
every Betrieb's due events.

It lives at the composition root because it needs the worker's composed
consumers (`app.outbox_drain`, over `app.worker.register_handlers`), which name every context. It is
refused in production, where the worker runs and delivers by itself.
"""

import logging

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session, sessionmaker

from app.core.auth import Principal, get_current_principal
from app.core.errors import ForbiddenError
from app.core.idempotent_route import IdempotentRoute
from app.core.schemas import CamelModel
from app.db import get_session_factory
from app.outbox_drain import drain_pending_events
from app.platform.public import OnDemandDelivery, on_demand_delivery

logger = logging.getLogger(__name__)

router = APIRouter(tags=["platform-operations"], route_class=IdempotentRoute)


class OutboxDrainRead(CamelModel):
    rounds: int
    claimed: int
    published: int
    retried: int
    dead_lettered: int
    more_pending: bool


@router.post("/platform/outbox/drain", response_model=OutboxDrainRead)
def drain_outbox(
    principal: Principal = Depends(get_current_principal),
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
):
    """Deliver every pending outbox event that is due, once (KAN-952). A
    failing consumer is retried with backoff on a later drain and
    dead-lettered after its last attempt, exactly as the worker does. A
    platform admin, or the test Betrieb's manager (KAN-962 PR-6)."""

    # Asked on a session of its own, closed before the drain opens its own per round.
    with session_factory() as db:
        verdict = on_demand_delivery(
            db, dealership_id=principal.tenant_id, roles=principal.roles, is_dealer_manager=principal.is_dealer_manager
        )
    if verdict is OnDemandDelivery.NOT_PERMITTED:
        raise ForbiddenError("None of this principal's roles are permitted to perform this action.")
    if verdict is OnDemandDelivery.NOT_IN_PRODUCTION:
        raise ForbiddenError(
            "Production runs the outbox worker; events are delivered there without a drain.",
            details={"reason": "outbox_drain_not_in_production"},
        )
    drained = drain_pending_events(session_factory)
    # A dealer user may now start this platform-wide step: who did, and what it delivered (ids and
    # counts only). A drain that raises is in the request's own log line and its error.
    logger.info(
        "events delivered on demand",
        extra={
            "userId": str(principal.user_id),
            "dealershipId": str(principal.tenant_id),
            "claimed": drained.claimed,
            "published": drained.published,
        },
    )
    return OutboxDrainRead(
        rounds=drained.rounds,
        claimed=drained.claimed,
        published=drained.published,
        retried=drained.retried,
        dead_lettered=drained.dead,
        more_pending=drained.more_pending,
    )
