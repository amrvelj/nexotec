"""KAN-1912 (ADR-427, ADR-263): staging runs no worker, so the due rows of KAN-1592 would never
run there. The on-demand drain runs one due-work pass after the consumers, with `now` the drain's
moment; a pass that fails is logged and the drain still reports what it drained, as the
marketplace feed pass does (KAN-1032)."""

import datetime as dt
import logging
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app import outbox_drain, worker
from app.core.base import utcnow
from app.core.due_work import clear_due_handlers, register_due_handler, schedule_due
from app.core.due_work_model import DueState, DueWork
from app.core.outbox import OutboxEvent, publish

PROBE = "test.kan1912.pinged"


@pytest.fixture(autouse=True)
def _clean_registry():
    clear_due_handlers()
    yield
    clear_due_handlers()


@pytest.fixture
def factory(engine) -> sessionmaker:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def consumer_writes_a_due_row(monkeypatch):
    """The worker's consumers, plus one of the test's own that writes a due row in the
    consumer's transaction, due at once: the shape the first Aftersales handler will have."""

    real = worker.register_handlers

    def _register(transport):
        real(transport)

        def _schedule(db, message):
            schedule_due(db, handler="demo.reminder", key=f"from-{message.id}", due_at=utcnow())

        transport.register(PROBE, consumer_name="test.kan1912.scheduler", handler=_schedule)

    monkeypatch.setattr(outbox_drain, "register_handlers", _register)


def _schedule(factory, *, key: str, due_at: dt.datetime) -> None:
    with factory() as db:
        schedule_due(db, handler="demo.reminder", key=key, due_at=due_at)
        db.commit()


def _state(factory, key: str) -> DueState:
    with factory() as db:
        return db.scalars(select(DueWork.state).where(DueWork.key == key)).one()


def _publish(factory) -> None:
    with factory() as db:
        publish(
            db,
            OutboxEvent(
                event_type=PROBE, tenant_id=None, producer="test", aggregate_type="probe",
                aggregate_id=uuid.uuid4(), payload={"n": 1},
            ),
        )
        db.commit()


def test_the_drain_runs_the_rows_due_by_its_moment_and_leaves_the_later_ones(factory):
    seen: list[str] = []
    register_due_handler("demo.reminder", lambda db, item: seen.append(item.key))
    _schedule(factory, key="due", due_at=utcnow() - dt.timedelta(minutes=5))
    _schedule(factory, key="later", due_at=utcnow() + dt.timedelta(hours=1))

    drained = outbox_drain.drain_pending_events(factory)

    assert seen == ["due"]
    assert _state(factory, "due") == DueState.DONE
    assert _state(factory, "later") == DueState.PENDING
    assert (drained.claimed, drained.more_pending) == (0, False)


def test_a_row_a_consumer_wrote_during_the_drain_runs_in_the_same_drain(factory, consumer_writes_a_due_row):
    seen: list[str] = []
    register_due_handler("demo.reminder", lambda db, item: seen.append(item.key))
    _publish(factory)

    drained = outbox_drain.drain_pending_events(factory)

    assert (drained.claimed, drained.published) == (1, 1)
    assert len(seen) == 1 and seen[0].startswith("from-"), "the pass runs after the consumers"


def test_a_failing_pass_is_logged_and_the_drain_still_reports_what_it_drained(
    factory, consumer_writes_a_due_row, monkeypatch, caplog
):
    def _broken(*args, **kwargs):
        raise RuntimeError("database gone")

    monkeypatch.setattr(outbox_drain, "run_due_work", _broken)
    _publish(factory)

    with caplog.at_level(logging.ERROR, logger="app.worker"):
        drained = outbox_drain.drain_pending_events(factory)

    assert (drained.claimed, drained.published, drained.dead) == (1, 1, 0)
    failures = [r for r in caplog.records if r.message == "due work pass of the drain failed"]
    assert len(failures) == 1 and failures[0].levelno == logging.ERROR and failures[0].exc_info


def test_a_failing_row_is_left_to_retry_and_the_drain_reports_the_pass(factory, caplog):
    def _refuse(db, item):
        raise RuntimeError("refused")

    register_due_handler("demo.reminder", _refuse)
    _schedule(factory, key="refused", due_at=utcnow() - dt.timedelta(minutes=1))

    with caplog.at_level(logging.INFO, logger="app.worker"):
        outbox_drain.drain_pending_events(factory)

    assert _state(factory, "refused") == DueState.PENDING, "retried after its pause, by a later drain"
    drained_line = [r for r in caplog.records if r.message == "outbox drained"]
    assert drained_line[-1].dueWork == {"done": 0, "retried": 1, "dead": 0, "failed": False}
