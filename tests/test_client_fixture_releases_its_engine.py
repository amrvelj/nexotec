"""KAN-1140: the engine a test used, and its dialect, are released when the test ends.

Two things kept every test's engine alive for the rest of a `pytest` run, 5–20 MB a test,
until a `-n auto` worker grew to ~4 GB and was OOM-killed near the end of the Postgres lane
(«worker 'gw0' crashed»):

1. FastAPI (0.141) classifies every dependency callable through `lru_cache(maxsize=4096)`
   caches keyed by the callable itself (`fastapi.dependencies.models`) and keeps an entry
   after the override is popped. The `client` fixture overrode `get_db` and
   `get_session_factory` with closures made per test, each holding the test's engine. The
   overrides are now two module-level functions (`tests/conftest.py`, `client_on`).
2. The ORM caches each mapper's flush statements (`Mapper._compiled_cache`) keyed by the
   engine's dialect, so every test's dialect and compiled statements stayed there.
   `release_engine` (the `engine` fixture's teardown) empties those caches.

Each test drives the fixture's own code on an engine of its own, then asserts the engine or
its dialect is collectable. Both were proved red: the first against the closures, the second
without the cache clearing.
"""

import gc
import time
import uuid
import weakref

from sqlalchemy.orm import Session

from tests.conftest import _create_all, _make_engine, client_on, release_engine
from tests.demo_models import DemoWidget


def _collected(ref: weakref.ref, seconds: float = 2.0) -> bool:
    """Whether `ref`'s object is collected within `seconds`: a TestClient's portal thread can
    hold a frame a moment after the request. A kept reference never clears, so this waits on
    the condition and still fails on a real leak."""

    deadline = time.monotonic() + seconds
    while True:
        gc.collect()
        if ref() is None:
            return True
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)


def _engine_with_schema(postgres_schema):
    engine = _make_engine()
    if postgres_schema is None:  # the SQLite fast lane: a fresh in-memory database
        _create_all(engine)
    return engine


def test_a_finished_clients_engine_is_collectable(_postgres_schema):
    engine = _engine_with_schema(_postgres_schema)
    with client_on(engine) as test_client:
        # The sign-in resolves `get_db` and `get_session_factory` through the overrides.
        answer = test_client.post("/v1/auth/login", json={"email": "nobody@example.invalid", "password": "x" * 12})
        assert answer.status_code in (400, 401, 422)
    release_engine(engine)
    seen = weakref.ref(engine)
    del engine, test_client, answer
    assert _collected(seen), (
        "a finished test's engine is still reachable: something keeps the client fixture's session "
        "factory alive (a per-test override closure in FastAPI's classification caches?)"
    )


def test_an_orm_flush_leaves_no_dialect_behind(_postgres_schema):
    engine = _engine_with_schema(_postgres_schema)
    with Session(engine) as session:
        session.add(DemoWidget(tenant_id=uuid.uuid4(), name="kan-1140"))
        session.flush()  # the mapper's INSERT goes through `Mapper._compiled_cache`
        session.rollback()
    dialect = weakref.ref(engine.dialect)
    release_engine(engine)
    del engine, session
    assert _collected(dialect), (
        "a finished test's dialect is still reachable: an ORM mapper's flush cache keeps it "
        "(release_engine must empty `Mapper._compiled_cache`)"
    )
