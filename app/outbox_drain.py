"""KAN-952 (Anto, 2026-12-03, option 1): «drain on demand». Staging runs no
outbox worker (ADR-081 option D), so its pending events are delivered once,
before a test session: by `python -m app.worker --drain` or by a platform
admin's `POST /v1/platform/outbox/drain` (app/api/v1/outbox_drain.py, the
shell notice's «Ereignisse zustellen»). Consumers only: no daily job runs,
and nothing keeps running afterwards (ADR-263).

A composition root beside `app.worker`, whose consumers it runs.
"""

import dataclasses
import logging

from sqlalchemy.orm import Session, sessionmaker

from app.core.outbox_transport import InProcessTransport
from app.core.outbox_worker import poll_once
from app.integration.public import register_mail_grant_revokers
from app.inventory.consumers import send_due_marketplace_feeds
from app.worker import register_handlers, register_process_registries

logger = logging.getLogger("app.worker")

DRAIN_MAX_ROUNDS = 100


@dataclasses.dataclass(frozen=True)
class DrainResult:
    rounds: int
    claimed: int
    published: int
    retried: int
    dead: int
    # The last round still claimed messages: more are due than the rounds allowed.
    more_pending: bool


def drain_pending_events(session_factory: sessionmaker[Session], *, max_rounds: int = DRAIN_MAX_ROUNDS) -> DrainResult:
    """KAN-952: deliver every outbox message due now, once, and stop — the
    worker's poll cycle (`poll_once`, one batch per round, each its own
    transaction) run until a round claims nothing, at most `max_rounds`.
    The consumers are the worker's own (`register_handlers`), so a drained
    event lands exactly as on an environment with a worker: idempotent by
    event id, a failure retried with backoff (not again in this drain) and
    dead-lettered after its last attempt. No daily job runs. The caller's
    process must already hold the registries the consumers read (ownership,
    exports, status, message types, settings): the web app fills them at
    start, `main()`'s `--drain` fills them as `run` does."""

    transport = InProcessTransport(session_factory)
    register_handlers(transport)
    # KAN-215 (ADR-118): a drained platform.connected_account.revoked ends the grant as the worker would.
    register_mail_grant_revokers(session_factory)
    rounds = claimed = published = retried = dead = 0
    last_claimed = 0
    while rounds < max_rounds:
        db = session_factory()
        try:
            result = poll_once(db, transport)
        finally:
            db.close()
        rounds += 1
        last_claimed = result.claimed
        claimed += result.claimed
        published += result.published
        retried += result.retried
        dead += result.dead
        if result.claimed == 0:
            break
    # KAN-1032 (ADR-307): the change consumers only record a feed as due; the drain delivers
    # everything once and stops, so it sends every recorded feed now, window or not.
    # A failure of the pass is logged, never a failed drain: the outbox above is already drained,
    # and a claimed row goes out again once its claim runs out (as in the worker's loop).
    try:
        feeds = send_due_marketplace_feeds(session_factory, flush=True)
    except Exception:
        logger.exception("marketplace feed pass failed")
        feeds = 0
    drained = DrainResult(
        rounds=rounds, claimed=claimed, published=published, retried=retried, dead=dead,
        more_pending=rounds >= max_rounds and last_claimed > 0,
    )
    logger.info("outbox drained", extra={**dataclasses.asdict(drained), "marketplaceFeeds": feeds})
    return drained


def drain_command(session_factory: sessionmaker[Session]) -> str:
    """`python -m app.worker --drain` (KAN-952): fill the registries as `run`
    does, drain once, and say what happened in one line."""

    register_process_registries()
    drained = drain_pending_events(session_factory)
    return (
        f"outbox drained: {drained.claimed} claimed, {drained.published} published, "
        f"{drained.retried} to retry, {drained.dead} dead-lettered"
        + (" — more are due: run it again" if drained.more_pending else "")
    )
