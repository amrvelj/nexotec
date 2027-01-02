"""Work that falls due at a moment: due rows picked up by the worker (KAN-1592, ADR-427).

A context that must act at a time of day (a reminder at 18:00 the day before an appointment, a
message once an answer has waited 48 hours) writes a due row **inside its own transaction**
(`schedule_due`), so the row exists exactly when the business change committed — never a dual
write. A change of plan withdraws it by its key (`withdraw_due`) or moves it (`schedule_due`
again with the same key). The worker's loop (`app/worker.py`) calls `run_due_work` once per cycle:
it picks up the pending rows whose moment has come and runs the handler the owning context
registered for them (`register_due_handler`, composed in `app/due_handler_registry.py`, which the worker
and the web app both call at start-up: the drain on demand runs a due pass in the web process; KAN-1921).

The rules a handler lives by (ADR-427, amendment of 27.12.2026):

- **One small piece of work per row, within a time budget.** The budget is the handler's
  (`budget=`): on Postgres each statement of the handler is cut off at it (`statement_timeout`),
  and a handler that runs longer is logged. The loop stops picking new rows once its own cycle
  budget is spent; the rest wait for the next cycle.
- **It re-checks its condition before it acts.** The row says only that the moment came; whether
  the reminder is still wanted (the appointment may have moved) is the handler's own read, in the
  same transaction as its work.
- **Done once.** The worker locks the row (`FOR UPDATE SKIP LOCKED`), runs the handler in a
  savepoint of that transaction and marks the row done before it commits: two workers never both
  handle a row, and a row is never marked done twice. A handler may still be *started* twice — a
  worker killed after a handler sent a mail but before the commit — so a handler with an effect
  outside the database makes that effect safe to repeat.
- **A failing row never blocks the rows behind it.** It is retried after a growing pause (1 min,
  then 2 min; the doubling is capped at 1 h should `MAX_ATTEMPTS` ever grow); the third failure moves it to the dead-letter list (`state = dead`) with
  an ERROR line, which Sentry turns into an alarm (rule 10). Meanwhile the rows behind it run. A
  handler's failure is counted after its savepoint went back, the row still locked, so no other
  worker runs it before its pause. A failure after the handler (marking the row done, the commit)
  counts as the handler's: its work goes back with it and the attempt is counted in a transaction
  of its own. Not enforced: a handler that hangs outside the database (a call without a timeout)
  holds the loop, since the budget cuts only its SQL.

Monitored (rule 10): the worker's heartbeat records `dms.due_work.lag_seconds` (how late the
oldest pending row is) and `dms.due_work.dead_count`; each handled row logs how late it ran.

Core imports no bounded context: a handler is a callable, an item plain data.
"""

import dataclasses
import datetime as dt
import logging
import time
import uuid
from collections.abc import Callable

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, sessionmaker

from app.core.base import utcnow
from app.core.correlation import correlation_scope
from app.core.due_work_model import DueState, DueWork, WorkerHeartbeat
from app.core.uuid7 import uuid7

logger = logging.getLogger("app.core.due_work")

MAX_ATTEMPTS = 3
RETRY_PAUSE_FIRST = dt.timedelta(minutes=1)
RETRY_PAUSE_CAP = dt.timedelta(hours=1)
DEFAULT_HANDLER_BUDGET = dt.timedelta(seconds=10)
# How long one cycle of the worker may spend on due rows before it leaves the rest to the next.
CYCLE_BUDGET = dt.timedelta(seconds=20)
BATCH_SIZE = 50
_ERROR_LENGTH = 2000


@dataclasses.dataclass(frozen=True)
class DueItem:
    """What a handler is told about its row: plain values, never the mapped row."""

    id: uuid.UUID
    handler_name: str
    key: str
    dealership_id: uuid.UUID | None
    due_at: dt.datetime
    # How many attempts failed before this one.
    attempts: int


DueHandler = Callable[[Session, DueItem], None]


@dataclasses.dataclass(frozen=True)
class _Registration:
    handler: DueHandler
    budget: dt.timedelta


_REGISTRY: dict[str, _Registration] = {}


@dataclasses.dataclass
class DueRunResult:
    done: list[str] = dataclasses.field(default_factory=list)
    retried: list[str] = dataclasses.field(default_factory=list)
    dead: list[str] = dataclasses.field(default_factory=list)


class DueWorkAlreadyDone(Exception):
    """`schedule_due` for a key whose work was already done or dead-lettered: the caller means
    new work and needs a new key."""


def register_due_handler(name: str, handler: DueHandler, *, budget: dt.timedelta = DEFAULT_HANDLER_BUDGET) -> None:
    """Registers the handler for rows of `name`. Registering a name again replaces it (a reload in
    tests). The handler runs on the worker's session inside a savepoint; it must not commit."""

    _REGISTRY[name] = _Registration(handler=handler, budget=budget)


def registered_handler_names() -> list[str]:
    return sorted(_REGISTRY)


def clear_due_handlers() -> None:
    """Test-only: forget every registration (module-global, like the daily jobs')."""

    _REGISTRY.clear()


def schedule_due(
    db: Session,
    *,
    handler: str,
    key: str,
    due_at: dt.datetime,
    dealership_id: uuid.UUID | None = None,
) -> None:
    """Writes the due row in the caller's transaction (flushed, never committed here). The same
    `(handler, key)` again moves its pending or withdrawn row to the new moment, attempts reset;
    for work already done or dead-lettered it raises `DueWorkAlreadyDone`."""

    if due_at.tzinfo is None:
        raise ValueError("due_at must carry its time zone")
    row = db.scalars(
        select(DueWork).where(DueWork.handler_name == handler, DueWork.key == key).with_for_update()
    ).first()
    if row is None:
        db.add(
            DueWork(
                handler_name=handler,
                key=key,
                dealership_id=dealership_id,
                due_at=due_at,
                next_attempt_at=due_at,
                state=DueState.PENDING,
                attempts=0,
            )
        )
    else:
        if row.state in (DueState.DONE, DueState.DEAD):
            raise DueWorkAlreadyDone(f"{handler}:{key} is {row.state.value}")
        row.state = DueState.PENDING
        row.due_at = due_at
        row.next_attempt_at = due_at
        row.attempts = 0
        row.last_error = None
        row.dealership_id = dealership_id
    db.flush()


def withdraw_due(db: Session, *, handler: str, key: str) -> bool:
    """Takes pending work back in the caller's transaction: it is never handled. True when a
    pending row was withdrawn; False when there was none (never scheduled, already done or dead)."""

    row = db.scalars(
        select(DueWork)
        .where(DueWork.handler_name == handler, DueWork.key == key, DueWork.state == DueState.PENDING)
        .with_for_update()
    ).first()
    if row is None:
        return False
    row.state = DueState.WITHDRAWN
    db.flush()
    return True


def _pause_after(failed_attempts: int) -> dt.timedelta:
    pause = RETRY_PAUSE_FIRST
    for _ in range(failed_attempts - 1):
        pause = min(pause * 2, RETRY_PAUSE_CAP)
    return pause


def _set_statement_timeout(db: Session, budget: dt.timedelta | None) -> None:
    """The handler's budget on each of its statements (Postgres); `None` gives the session back its
    own limit, so the harness's bookkeeping after the handler never runs under the handler's."""

    if db.get_bind().dialect.name != "postgresql":
        return
    if budget is None:
        db.execute(text("SET LOCAL statement_timeout TO DEFAULT"))
    else:
        db.execute(text(f"SET LOCAL statement_timeout = {max(1, int(budget.total_seconds() * 1000))}"))


def _count_failure(db: Session, row: DueWork, now: dt.datetime, exc: BaseException, result: DueRunResult) -> None:
    """One failed attempt on a row the caller holds locked: retried after a growing pause, the last
    one dead-lettered with an ERROR line. Commits the caller's transaction."""

    label = f"{row.handler_name}:{row.key}"
    row.attempts += 1
    row.last_error = f"{type(exc).__name__}: {exc}"[:_ERROR_LENGTH]
    extra: dict[str, object] = {
        "handler": row.handler_name,
        "dueKey": row.key,
        "dueWorkId": str(row.id),
        "attempts": row.attempts,
    }
    if row.attempts >= MAX_ATTEMPTS:
        row.state = DueState.DEAD
        db.commit()
        logger.error("due work dead-lettered after its last attempt", exc_info=exc, extra=extra)
        result.dead.append(label)
    else:
        pause = _pause_after(row.attempts)
        # From the cycle's own clock, the one that found the row due.
        row.next_attempt_at = now + pause
        db.commit()
        logger.warning(
            "due work failed, will retry",
            exc_info=exc,
            extra={**extra, "retryInSeconds": pause.total_seconds()},
        )
        result.retried.append(label)


def _record_failure_after_the_handler(
    session_factory: sessionmaker, row_id: uuid.UUID, now: dt.datetime, exc: BaseException, result: DueRunResult
) -> None:
    """The handler succeeded but marking its row done (or the commit) failed: that transaction is
    gone, the handler's work with it, so the attempt is counted in a new one, the row read again
    under its lock and only while it is still due by this cycle's clock (another worker that took it
    meanwhile counts its own attempt)."""

    with session_factory() as db:
        row = db.scalars(
            select(DueWork)
            .where(DueWork.id == row_id, DueWork.state == DueState.PENDING, DueWork.next_attempt_at <= now)
            .with_for_update(skip_locked=True)
        ).first()
        if row is None:
            db.rollback()
            return
        _count_failure(db, row, now, exc, result)


def _handle_one(session_factory: sessionmaker, row_id: uuid.UUID, now: dt.datetime, result: DueRunResult) -> None:
    with session_factory() as db:
        row = db.scalars(
            select(DueWork)
            .where(DueWork.id == row_id, DueWork.state == DueState.PENDING, DueWork.next_attempt_at <= now)
            .with_for_update(skip_locked=True)
        ).first()
        if row is None:  # another worker holds it, or it was handled or withdrawn meanwhile
            db.rollback()
            return
        label = f"{row.handler_name}:{row.key}"
        item = DueItem(
            id=row.id,
            handler_name=row.handler_name,
            key=row.key,
            dealership_id=row.dealership_id,
            due_at=row.due_at,
            attempts=row.attempts,
        )
        registration = _REGISTRY.get(row.handler_name)
        started = time.monotonic()
        try:
            if registration is None:
                raise LookupError(f"no due handler registered for {row.handler_name!r}")
            with db.begin_nested():
                _set_statement_timeout(db, registration.budget)
                registration.handler(db, item)
        except Exception as exc:  # noqa: BLE001 - any failure of a handler is the harness's to count
            # The savepoint took the handler's work (and its SET LOCAL) back; the row is still ours,
            # locked, so the attempt is counted in this same transaction.
            _count_failure(db, row, now, exc, result)
            return
        took = time.monotonic() - started
        try:
            # The savepoint's release keeps a SET LOCAL: the marking is not the handler's to time.
            _set_statement_timeout(db, None)
            finished = utcnow()
            row.state = DueState.DONE
            row.attempts += 1
            row.done_at = finished
            row.last_error = None
            db.commit()
        except Exception as exc:  # noqa: BLE001 - a failed marking is counted as the handler's attempt
            # The handler's work and the done-marking go back together: the row is not done.
            db.rollback()
            _record_failure_after_the_handler(session_factory, row_id, now, exc, result)
            return
        result.done.append(label)
        logger.info(
            "due work done",
            extra={
                "handler": item.handler_name,
                "dueKey": item.key,
                "lateSeconds": max(0.0, (finished - item.due_at).total_seconds()),
                "tookSeconds": took,
            },
        )
        if took > registration.budget.total_seconds():
            logger.warning(
                "due handler ran over its budget",
                extra={
                    "handler": item.handler_name,
                    "tookSeconds": took,
                    "budgetSeconds": registration.budget.total_seconds(),
                },
            )


def run_due_work(
    session_factory: sessionmaker,
    *,
    now: dt.datetime | None = None,
    limit: int = BATCH_SIZE,
    cycle_budget: dt.timedelta = CYCLE_BUDGET,
) -> DueRunResult:
    """One cycle: the pending rows whose next attempt has come, oldest first, each in its own
    transaction (module docstring). Returns what was done, retried and dead-lettered."""

    now = now or utcnow()
    result = DueRunResult()
    with session_factory() as db:
        ids = list(
            db.scalars(
                select(DueWork.id)
                .where(DueWork.state == DueState.PENDING, DueWork.next_attempt_at <= now)
                .order_by(DueWork.next_attempt_at, DueWork.id)
                .limit(limit)
            )
        )
    started = time.monotonic()
    for row_id in ids:
        if time.monotonic() - started >= cycle_budget.total_seconds():
            break
        with correlation_scope():
            try:
                _handle_one(session_factory, row_id, now, result)
            except Exception:
                # Even the failure's own bookkeeping failed (the database went away): this row
                # stays pending as it was, and the rows behind it still get their turn.
                logger.exception("due work row could not be handled", extra={"dueWorkId": str(row_id)})
    return result


def oldest_due_lag_seconds(db: Session, *, now: dt.datetime | None = None) -> float | None:
    """How late the oldest pending row is (its due moment to now); None when nothing is overdue."""

    oldest = db.scalar(
        select(func.min(DueWork.due_at)).where(DueWork.state == DueState.PENDING, DueWork.due_at <= (now or utcnow()))
    )
    if oldest is None:
        return None
    return max(0.0, ((now or utcnow()) - oldest).total_seconds())


def dead_due_work_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(DueWork).where(DueWork.state == DueState.DEAD)) or 0


# --- The worker's heartbeat -------------------------------------------------------------------

WORKER_PROCESS = "worker"
# A heartbeat older than this means the worker does not run (it beats every 30 s).
HEARTBEAT_STALE_AFTER = dt.timedelta(minutes=5)


def record_worker_heartbeat(db: Session, *, now: dt.datetime | None = None, process: str = WORKER_PROCESS) -> None:
    """The worker says it is alive (flushed; the caller commits)."""

    now = now or utcnow()
    # One statement, so two workers starting on a fresh database cannot both insert the row.
    insert = postgresql_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    statement = insert(WorkerHeartbeat).values(id=uuid7(), process=process, beat_at=now)
    db.execute(statement.on_conflict_do_update(index_elements=["process"], set_={"beat_at": now}))
    db.flush()


@dataclasses.dataclass(frozen=True)
class WorkerState:
    running: bool
    last_beat_at: dt.datetime | None


def worker_state(db: Session, *, now: dt.datetime | None = None, process: str = WORKER_PROCESS) -> WorkerState:
    """Whether the worker runs in this environment: it beat within `HEARTBEAT_STALE_AFTER`."""

    beat_at = db.scalar(select(WorkerHeartbeat.beat_at).where(WorkerHeartbeat.process == process))
    if beat_at is None:
        return WorkerState(running=False, last_beat_at=None)
    return WorkerState(running=(now or utcnow()) - beat_at <= HEARTBEAT_STALE_AFTER, last_beat_at=beat_at)
