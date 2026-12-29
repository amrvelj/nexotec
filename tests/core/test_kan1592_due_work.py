"""KAN-1592 (ADR-427): work that falls due at a moment — due rows picked up by the worker.

The exit criteria, one test each (Postgres is the lane of record; the race test is Postgres only):
a row due in the past is handled within one loop, one due in the future is not · two workers
handle one row once · a withdrawn row is never handled · a handler that fails three times lands on
the dead-letter list with the alarm raised · (the core imports no context: import-linter). And the
amendment of 27.12.2026: a failing row is retried after a growing pause and never blocks the rows
behind it; the worker writes a heartbeat that other code (Nexotec's status page) reads.
"""

import datetime as dt
import logging
import threading
import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app.core import due_work
from app.core.due_work import (
    HEARTBEAT_STALE_AFTER,
    MAX_ATTEMPTS,
    RETRY_PAUSE_FIRST,
    DueItem,
    DueWorkAlreadyDone,
    clear_due_handlers,
    dead_due_work_count,
    oldest_due_lag_seconds,
    record_worker_heartbeat,
    register_due_handler,
    run_due_work,
    schedule_due,
    withdraw_due,
    worker_state,
)
from app.core.due_work_model import DueState, DueWork
from tests.identity_support import platform_admin_headers
from tests.membership_support import create_dealership, create_user, manager_of
from tests.postgres_only import POSTGRES_SQL, ROW_LOCKS
from tests.race_support import hold_until_released, wait_until_a_backend_waits_on_a_lock

NOW = dt.datetime(2026, 12, 29, 17, 0, tzinfo=dt.UTC)


@pytest.fixture(autouse=True)
def _clean_registry():
    clear_due_handlers()
    yield
    clear_due_handlers()


@pytest.fixture
def factory(engine) -> sessionmaker:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _schedule(factory, *, handler="demo.reminder", key="k1", due_at=NOW, dealership_id=None):
    with factory() as db:
        schedule_due(db, handler=handler, key=key, due_at=due_at, dealership_id=dealership_id)
        db.commit()


def _row(factory, key="k1", handler="demo.reminder") -> DueWork:
    with factory() as db:
        return db.scalars(select(DueWork).where(DueWork.handler_name == handler, DueWork.key == key)).one()


def test_a_row_due_in_the_past_is_handled_within_one_loop_and_one_in_the_future_is_not(factory):
    seen: list[DueItem] = []
    register_due_handler("demo.reminder", lambda db, item: seen.append(item))
    dealership_id = uuid.uuid4()
    _schedule(factory, key="past", due_at=NOW - dt.timedelta(minutes=1), dealership_id=dealership_id)
    _schedule(factory, key="future", due_at=NOW + dt.timedelta(minutes=1))

    result = run_due_work(factory, now=NOW)

    assert result.done == ["demo.reminder:past"]
    assert [(item.key, item.dealership_id, item.attempts) for item in seen] == [("past", dealership_id, 0)]
    past = _row(factory, "past")
    assert (past.state, past.attempts, past.done_at is not None) == (DueState.DONE, 1, True)
    assert _row(factory, "future").state == DueState.PENDING
    # A done row is never handled again.
    assert run_due_work(factory, now=NOW).done == []
    assert len(seen) == 1


def test_the_handler_works_in_the_workers_transaction(factory):
    """What a handler writes commits with the row marked done — and only then."""

    def handler(db, item):
        db.add(DueWork(handler_name="demo.side", key=item.key, due_at=NOW, next_attempt_at=NOW + dt.timedelta(days=1)))

    register_due_handler("demo.reminder", handler)
    _schedule(factory)
    run_due_work(factory, now=NOW)

    assert _row(factory, "k1", handler="demo.side").state == DueState.PENDING


def test_a_withdrawn_row_is_never_handled(factory):
    seen: list[str] = []
    register_due_handler("demo.reminder", lambda db, item: seen.append(item.key))
    _schedule(factory, due_at=NOW - dt.timedelta(minutes=5))
    with factory() as db:
        assert withdraw_due(db, handler="demo.reminder", key="k1") is True
        db.commit()
    with factory() as db:
        assert withdraw_due(db, handler="demo.reminder", key="k1") is False  # nothing pending is left

    assert run_due_work(factory, now=NOW + dt.timedelta(days=1)).done == []
    assert seen == []
    assert _row(factory).state == DueState.WITHDRAWN


def test_scheduling_the_same_key_again_moves_the_row_and_a_done_one_is_refused(factory):
    register_due_handler("demo.reminder", lambda db, item: None)
    _schedule(factory, due_at=NOW + dt.timedelta(hours=1))
    _schedule(factory, due_at=NOW - dt.timedelta(minutes=1))  # the appointment moved earlier

    with factory() as db:
        assert db.scalars(select(DueWork).where(DueWork.key == "k1")).all().__len__() == 1
    assert run_due_work(factory, now=NOW).done == ["demo.reminder:k1"]
    with factory() as db, pytest.raises(DueWorkAlreadyDone):
        schedule_due(db, handler="demo.reminder", key="k1", due_at=NOW)


def test_a_withdrawn_row_scheduled_again_is_pending_again(factory):
    register_due_handler("demo.reminder", lambda db, item: None)
    _schedule(factory)
    with factory() as db:
        withdraw_due(db, handler="demo.reminder", key="k1")
        db.commit()
    _schedule(factory)

    assert run_due_work(factory, now=NOW).done == ["demo.reminder:k1"]


def test_a_failing_row_is_retried_after_a_growing_pause_and_never_blocks_the_rows_behind_it(factory, caplog):
    calls: list[str] = []

    def failing(db, item):
        calls.append(item.key)
        raise RuntimeError("mail server said no")

    register_due_handler("demo.failing", failing)
    register_due_handler("demo.reminder", lambda db, item: calls.append(item.key))
    _schedule(factory, handler="demo.failing", key="first", due_at=NOW - dt.timedelta(minutes=2))
    _schedule(factory, key="behind", due_at=NOW - dt.timedelta(minutes=1))

    with caplog.at_level(logging.WARNING, logger="app.core.due_work"):
        result = run_due_work(factory, now=NOW)

    assert result.retried == ["demo.failing:first"]
    assert result.done == ["demo.reminder:behind"]  # the row behind ran in the same cycle
    first = _row(factory, "first", handler="demo.failing")
    assert (first.state, first.attempts) == (DueState.PENDING, 1)
    assert first.last_error == "RuntimeError: mail server said no"
    first_pause = first.next_attempt_at - NOW
    assert first_pause == RETRY_PAUSE_FIRST
    # The first failure warns; it is not yet the alarm.
    assert [r.levelno for r in caplog.records if r.name == "app.core.due_work"] == [logging.WARNING]

    # Not before its pause has passed …
    assert run_due_work(factory, now=NOW).retried == []
    # … and the second pause is longer than the first.
    retry_moment = first.next_attempt_at + dt.timedelta(seconds=1)
    run_due_work(factory, now=retry_moment)
    second = _row(factory, "first", handler="demo.failing")
    assert second.attempts == 2
    assert second.next_attempt_at - retry_moment == 2 * RETRY_PAUSE_FIRST


def test_a_handler_that_fails_three_times_lands_on_the_dead_letter_list_and_alarms(factory, caplog):
    attempts: list[int] = []

    def failing(db, item):
        attempts.append(item.attempts)
        raise RuntimeError("still no")

    register_due_handler("demo.reminder", failing)
    _schedule(factory)
    moment = NOW
    with caplog.at_level(logging.WARNING, logger="app.core.due_work"):
        for _ in range(MAX_ATTEMPTS):
            run_due_work(factory, now=moment)
            moment = _row(factory).next_attempt_at + dt.timedelta(seconds=1)

    row = _row(factory)
    assert attempts == [0, 1, 2]
    assert (row.state, row.attempts) == (DueState.DEAD, 3)
    with factory() as db:
        assert dead_due_work_count(db) == 1
    alarms = [r for r in caplog.records if r.name == "app.core.due_work" and r.levelno == logging.ERROR]
    assert [r.getMessage() for r in alarms] == ["due work dead-lettered after its last attempt"]
    assert alarms[0].handler == "demo.reminder"
    # A dead row is never picked up again.
    assert run_due_work(factory, now=moment + dt.timedelta(days=1)).dead == []
    assert attempts == [0, 1, 2]


def test_a_row_without_a_registered_handler_fails_and_is_retried(factory):
    _schedule(factory, handler="demo.unknown")

    assert run_due_work(factory, now=NOW).retried == ["demo.unknown:k1"]
    assert "no due handler registered" in _row(factory, handler="demo.unknown").last_error


def test_a_database_error_in_the_handler_rolls_back_only_its_own_work(factory):
    """The savepoint: the row is still marked for a retry although the handler broke its statement."""

    def broken(db, item):
        db.add(DueWork(handler_name="demo.side", key="x", due_at=NOW, next_attempt_at=NOW))
        db.flush()
        db.add(DueWork(handler_name="demo.side", key="x", due_at=NOW, next_attempt_at=NOW))  # unique key twice
        db.flush()

    register_due_handler("demo.reminder", broken)
    _schedule(factory)

    assert run_due_work(factory, now=NOW).retried == ["demo.reminder:k1"]
    with factory() as db:
        assert db.scalars(select(DueWork).where(DueWork.handler_name == "demo.side")).all() == []


@ROW_LOCKS
def test_two_workers_at_the_same_moment_handle_one_row_once(factory, engine):

    reached = threading.Event()
    release = threading.Event()
    calls: list[str] = []
    errors: list[BaseException] = []

    def slow(db, item):
        calls.append(threading.current_thread().name)
        reached.set()
        hold_until_released(release)

    register_due_handler("demo.reminder", slow)
    _schedule(factory)

    def first_worker():
        try:
            run_due_work(factory, now=NOW)
        except BaseException as exc:  # noqa: BLE001 - reported by the test
            errors.append(exc)

    worker = threading.Thread(target=first_worker, name="worker-1")
    worker.start()
    try:
        assert reached.wait(timeout=60), "the first worker never reached the handler"
        # The second worker, while the first holds the row: it skips it, it does not wait.
        second = run_due_work(factory, now=NOW)
        assert (second.done, second.retried, second.dead) == ([], [], [])
    finally:
        release.set()
        worker.join(timeout=60)
    assert errors == []
    assert calls == ["worker-1"]
    row = _row(factory)
    assert (row.state, row.attempts) == (DueState.DONE, 1)
    assert run_due_work(factory, now=NOW).done == []


def test_the_loop_stops_taking_rows_once_its_cycle_budget_is_spent(factory):
    seen: list[str] = []
    register_due_handler("demo.reminder", lambda db, item: seen.append(item.key))
    for n in range(3):
        _schedule(factory, key=f"k{n}", due_at=NOW - dt.timedelta(minutes=3 - n))

    assert run_due_work(factory, now=NOW, cycle_budget=dt.timedelta(0)).done == []
    assert run_due_work(factory, now=NOW, limit=2).done == ["demo.reminder:k0", "demo.reminder:k1"]
    assert run_due_work(factory, now=NOW).done == ["demo.reminder:k2"]


def test_a_handler_over_its_budget_is_logged(factory, caplog, monkeypatch):
    register_due_handler("demo.reminder", lambda db, item: None, budget=dt.timedelta(0))
    _schedule(factory)
    with caplog.at_level(logging.WARNING, logger="app.core.due_work"):
        run_due_work(factory, now=NOW)

    assert "due handler ran over its budget" in [r.getMessage() for r in caplog.records]


def test_a_naive_moment_is_refused(factory):
    with factory() as db, pytest.raises(ValueError):
        schedule_due(db, handler="demo.reminder", key="k1", due_at=NOW.replace(tzinfo=None))


def test_the_lag_is_how_late_the_oldest_pending_row_is(factory):
    with factory() as db:
        assert oldest_due_lag_seconds(db, now=NOW) is None
    _schedule(factory, key="late", due_at=NOW - dt.timedelta(minutes=10))
    _schedule(factory, key="future", due_at=NOW + dt.timedelta(minutes=10))
    with factory() as db:
        assert oldest_due_lag_seconds(db, now=NOW) == 600.0


# --- Review of 29.12.2026: what fails after the handler, the loop's wiring ---------------------


def test_a_failure_after_the_handler_counts_as_an_attempt_and_never_blocks_the_rows_behind_it(factory, monkeypatch):
    """Marking the row done (or the commit) fails after the handler succeeded: the handler's work
    goes back with it, the attempt is counted and retried, and the next row still runs."""

    from app.core.due_work_model import WorkerHeartbeat

    def write_something(db, item):  # the handler's own work, which must go back with the marking
        db.add(WorkerHeartbeat(process=f"probe-{item.key}", beat_at=NOW))
        db.flush()

    register_due_handler("demo.reminder", write_something)
    _schedule(factory, key="first", due_at=NOW - dt.timedelta(minutes=2))
    _schedule(factory, key="second", due_at=NOW - dt.timedelta(minutes=1))
    calls = {"n": 0}
    real_utcnow = due_work.utcnow

    def failing_once():
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("the marking failed")
        return real_utcnow()

    monkeypatch.setattr(due_work, "utcnow", failing_once)
    result = run_due_work(factory, now=NOW)

    assert (result.retried, result.done) == (["demo.reminder:first"], ["demo.reminder:second"])
    first = _row(factory, "first")
    assert (first.state, first.attempts, first.next_attempt_at) == (DueState.PENDING, 1, NOW + RETRY_PAUSE_FIRST)
    assert "the marking failed" in (first.last_error or "")
    with factory() as db:
        probes = set(db.scalars(select(WorkerHeartbeat.process)))
    assert probes == {"probe-second"}  # the first row's work went back with its marking


@ROW_LOCKS
def test_a_failing_handler_is_counted_under_its_lock_so_no_other_worker_reruns_it_before_its_pause(factory):
    """A handler raises: its attempt is counted while the row is still locked. Were the lock let go
    first (a rollback, then a count in a new session), a second worker at that moment would run the
    handler again at once, past its pause; here any session opened beyond the cycle's own two (the
    listing and the row) starts that second worker."""

    calls: list[str] = []

    def failing(db, item):
        calls.append(item.key)
        raise RuntimeError("provider down")

    register_due_handler("demo.reminder", failing)
    _schedule(factory, key="k", due_at=NOW - dt.timedelta(minutes=1))
    opened = {"n": 0}

    def watching_factory():
        opened["n"] += 1
        if opened["n"] == 3:
            run_due_work(factory, now=NOW)  # the second worker, at the worst moment
        return factory()

    run_due_work(watching_factory, now=NOW)
    run_due_work(factory, now=NOW)  # and once more after the cycle, by the same clock

    assert calls == ["k"]
    assert _row(factory, "k").attempts == 1


def test_a_failed_marking_is_not_counted_twice_once_another_worker_moved_the_row(factory):
    """Between the rollback of a failed marking and its count, another worker may take the row and
    count its own attempt (moving its next attempt on): this cycle then counts nothing more."""

    _schedule(factory, due_at=NOW - dt.timedelta(minutes=1))
    row_id = _row(factory).id
    with factory() as db:  # the other worker's count, meanwhile
        db.get(DueWork, row_id).next_attempt_at = NOW + RETRY_PAUSE_FIRST
        db.commit()
    result = due_work.DueRunResult()

    due_work._record_failure_after_the_handler(factory, row_id, NOW, RuntimeError("the marking failed"), result)

    assert (result.retried, result.dead) == ([], [])
    assert _row(factory).attempts == 0


@POSTGRES_SQL
def test_the_handlers_time_budget_does_not_govern_the_harnesss_own_bookkeeping(factory, monkeypatch):
    sessions: list = []
    register_due_handler("demo.reminder", lambda db, item: sessions.append(db), budget=dt.timedelta(milliseconds=7))
    _schedule(factory)
    seen: list[str] = []
    real_utcnow = due_work.utcnow

    def reading_the_limit():  # called right before the row is marked done
        seen.append(sessions[0].execute(text("SHOW statement_timeout")).scalar_one())
        return real_utcnow()

    monkeypatch.setattr(due_work, "utcnow", reading_the_limit)
    assert run_due_work(factory, now=NOW).done == ["demo.reminder:k1"]
    assert seen and seen[0] != "7ms"


def test_the_worker_loop_runs_due_work(factory, monkeypatch):
    """`run()` itself hands each cycle to the due pass: a row due in the past is done after one
    iteration of the real loop (the other passes are not this test's)."""

    from app import worker

    register_due_handler("demo.reminder", lambda db, item: None)
    _schedule(factory, due_at=due_work.utcnow() - dt.timedelta(minutes=1))
    monkeypatch.setattr(worker, "SessionLocal", factory)
    monkeypatch.setattr(worker, "poll_once", lambda db, transport: _NoClaims())
    monkeypatch.setattr(worker, "run_due_daily_jobs", lambda db: [])
    monkeypatch.setattr(worker, "send_due_marketplace_feeds", lambda factory: 0)
    monkeypatch.setattr(worker, "_heartbeat", lambda db, transport: None)
    for name in ("register_daily_jobs", "register_process_registries"):
        monkeypatch.setattr(worker, name, lambda: None)
    monkeypatch.setattr(worker, "register_handlers", lambda transport: None)
    monkeypatch.setattr(worker, "register_mail_grant_revokers", lambda factory: None)
    monkeypatch.setattr(worker, "freeze_start_up_heap", lambda: 0)  # KAN-1226: not the test process's heap

    worker.run(max_iterations=1)

    assert (_row(factory).state, _row(factory).attempts) == (DueState.DONE, 1)


class _NoClaims:
    claimed = published = retried = dead = 0


# --- The heartbeat ------------------------------------------------------------------------------


def test_the_worker_runs_while_its_heartbeat_is_fresh(factory):
    with factory() as db:
        assert worker_state(db, now=NOW) == due_work.WorkerState(running=False, last_beat_at=None)
        record_worker_heartbeat(db, now=NOW)
        db.commit()
        record_worker_heartbeat(db, now=NOW + dt.timedelta(seconds=30))  # one row per process, moved
        db.commit()
    with factory() as db:
        assert worker_state(db, now=NOW + dt.timedelta(minutes=1)).running is True
        stale = worker_state(db, now=NOW + dt.timedelta(seconds=31) + HEARTBEAT_STALE_AFTER)
        assert (stale.running, stale.last_beat_at) == (False, NOW + dt.timedelta(seconds=30))


@ROW_LOCKS
def test_two_workers_beating_first_on_a_fresh_database_keep_one_row(factory):
    """The first beat of two workers at once: the second waits for the first and moves its row,
    where an insert of its own would hit the unique key and end that worker's process."""

    from app.core.due_work_model import WorkerHeartbeat

    first = factory()
    errors: list[BaseException] = []

    def second_worker():
        try:
            with factory() as db:
                record_worker_heartbeat(db, now=NOW + dt.timedelta(seconds=1))
                db.commit()
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    try:
        record_worker_heartbeat(first, now=NOW)  # not committed yet
        other = threading.Thread(target=second_worker)
        other.start()
        wait_until_a_backend_waits_on_a_lock(factory.kw["bind"])  # it waits on the first's row
        first.commit()
        other.join(timeout=60)
    finally:
        first.close()
    assert errors == []
    with factory() as db:
        assert list(db.scalars(select(WorkerHeartbeat.beat_at))) == [NOW + dt.timedelta(seconds=1)]


def test_the_workers_heartbeat_writes_the_beat(db_session, monkeypatch):
    from app import worker
    from app.core.outbox_transport import InProcessTransport

    transport = InProcessTransport(lambda: db_session)
    worker._heartbeat(db_session, transport)

    assert worker_state(db_session).running is True


def test_nexotec_staff_read_whether_the_worker_runs(client, db_session):
    assert client.get("/v1/platform/worker-status", headers=platform_admin_headers()).json() == {
        "running": False,
        "lastBeatAt": None,
    }
    record_worker_heartbeat(db_session)
    db_session.commit()

    body = client.get("/v1/platform/worker-status", headers=platform_admin_headers()).json()
    assert body["running"] is True
    assert body["lastBeatAt"] is not None


def test_a_dealer_user_cannot_read_the_worker_status(client):
    dealership_id = create_dealership(client)
    manager = create_user(client, dealership_id)

    assert client.get("/v1/platform/worker-status", headers=manager_of(dealership_id, manager)).status_code == 403


def test_the_worker_loop_survives_a_due_pass_that_raises(monkeypatch, caplog):
    from app import worker

    def boom(factory, **kwargs):
        raise RuntimeError("database gone")

    monkeypatch.setattr(worker, "run_due_work", boom)
    worker._run_due_work()

    assert "due work pass failed" in caplog.text
