"""KAN-952 (Anto, 2026-12-03, option 1): «drain on demand». Staging runs no
outbox worker (ADR-081 option D), so no event is ever delivered there and a
flow across modules cannot be tested. Before a test session a platform admin
delivers the pending events once: this route runs `app.worker`'s own
consumers over what is due, in the web process, and returns. Nothing keeps
running and no daily job runs; while the session clicks, nothing more is
delivered until the next drain.

It lives at the composition root because it needs the worker's composed
consumers (`app.outbox_drain`, over `app.worker.register_handlers`), which name every context. It is
refused in production, where the worker runs and delivers by itself.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session, sessionmaker

from app.core.auth import Principal, require_access_role
from app.core.deployment_environment import DeploymentEnvironment, current_deployment_environment
from app.core.errors import ForbiddenError
from app.core.idempotent_route import IdempotentRoute
from app.core.schemas import CamelModel
from app.db import get_session_factory
from app.outbox_drain import drain_pending_events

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
    principal: Principal = Depends(require_access_role()),  # platform_admin only
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
):
    """Deliver every pending outbox event that is due, once (KAN-952). A
    failing consumer is retried with backoff on a later drain and
    dead-lettered after its last attempt, exactly as the worker does."""

    if current_deployment_environment() is DeploymentEnvironment.PRODUCTION:
        raise ForbiddenError(
            "Production runs the outbox worker; events are delivered there without a drain.",
            details={"reason": "outbox_drain_not_in_production"},
        )
    drained = drain_pending_events(session_factory)
    return OutboxDrainRead(
        rounds=drained.rounds,
        claimed=drained.claimed,
        published=drained.published,
        retried=drained.retried,
        dead_lettered=drained.dead,
        more_pending=drained.more_pending,
    )
