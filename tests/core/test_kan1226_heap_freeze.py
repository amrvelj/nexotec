"""KAN-1226: each process freezes the heap it built at start-up, so a full
collection never walks those objects again (`app/core/heap_freeze.py`).

- The helper collects first, then freezes: garbage start-up left is not kept,
  every object still alive is moved to the permanent generation.
- The web's `lifespan` and the worker's `run` call it once their start-up is
  done, before the first request or poll.

Each test that freezes unfreezes again, so the test process's own heap is
never left frozen."""

import asyncio
import gc

import pytest

from app import main, worker
from app.core import heap_freeze


@pytest.fixture()
def unfrozen():
    gc.unfreeze()
    yield
    gc.unfreeze()


class _Cycle:
    def __init__(self) -> None:
        self.me = self


def test_it_collects_start_ups_garbage_then_freezes_what_is_alive(unfrozen):
    import weakref

    garbage = _Cycle()
    gone = weakref.ref(garbage)
    del garbage

    frozen = heap_freeze.freeze_start_up_heap()

    assert gone() is None  # collected before the freeze, not kept for the life of the process
    assert frozen == gc.get_freeze_count() > 0
    assert len(gc.get_objects()) < frozen  # the frozen objects left every generation
    # A full collection no longer walks the frozen objects: the generations hold only what came later.
    assert sum(gc.get_count()) < frozen


def test_a_full_collection_skips_the_frozen_heap(unfrozen):
    """The point of the freeze: a full collection after it walks far fewer objects."""

    walked_before = len(gc.get_objects())
    heap_freeze.freeze_start_up_heap()
    assert len(gc.get_objects()) < walked_before / 10


def test_the_web_freezes_after_its_start_up_before_the_first_request(monkeypatch):
    steps: list[str] = []
    monkeypatch.setattr(main.data_export_runner, "start", lambda _factory: steps.append("export"))
    monkeypatch.setattr(main.data_export_runner, "stop", lambda: None)
    monkeypatch.setattr(main, "start_business_profile_photo_runner", lambda _factory: steps.append("photos"))
    monkeypatch.setattr(main, "stop_business_profile_photo_runner", lambda: None)
    monkeypatch.setattr(main, "start_verify_timing", lambda: steps.append("verify timing"))
    monkeypatch.setattr(main, "freeze_start_up_heap", lambda: steps.append("freeze") or 0)

    async def serve() -> None:
        async with main.lifespan(main.app):
            steps.append("serving")

    asyncio.run(serve())
    assert steps == ["export", "photos", "verify timing", "freeze", "serving"]


def test_the_worker_freezes_after_its_registrations_before_the_first_poll(monkeypatch):
    steps: list[str] = []

    class _NoClaims:
        claimed = published = retried = dead = 0

    monkeypatch.setattr(worker, "register_handlers", lambda transport: steps.append("handlers"))
    monkeypatch.setattr(worker, "register_process_registries", lambda: None)
    monkeypatch.setattr(worker, "register_daily_jobs", lambda: None)
    monkeypatch.setattr(worker, "register_mail_grant_revokers", lambda factory: steps.append("revokers"))
    monkeypatch.setattr(worker, "freeze_start_up_heap", lambda: steps.append("freeze") or 0)
    monkeypatch.setattr(worker, "poll_once", lambda db, transport: steps.append("poll") or _NoClaims())
    monkeypatch.setattr(worker, "run_due_daily_jobs", lambda db: [])
    monkeypatch.setattr(worker, "send_due_marketplace_feeds", lambda factory: 0)
    monkeypatch.setattr(worker, "_run_due_work", lambda: None)  # KAN-1592: not this test's
    monkeypatch.setattr(worker, "_heartbeat", lambda db, transport: None)

    worker.run(max_iterations=1)
    assert steps == ["handlers", "revokers", "freeze", "poll"]
