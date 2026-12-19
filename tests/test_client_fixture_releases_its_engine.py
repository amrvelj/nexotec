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


def _holders(obj: object, depth: int = 12) -> list[str]:
    """KAN-1233: when a finished test's engine stays reachable, name what holds it — every chain of
    referrers from the engine up to a module, a class, an `lru_cache` (FastAPI classifies dependency
    callables through them, KAN-1140) or a live frame, `depth` steps at most — so a failure in the
    full parallel lane says which earlier test's leftover it is instead of only that one exists.
    A function or a closure cell on the way is named by its module and qualified name."""

    import functools
    import inspect
    import types

    here = inspect.currentframe()
    chains: list[str] = []
    seen: set[int] = {id(here), id(chains)}

    def label(o: object) -> str:
        if isinstance(o, types.ModuleType):
            return f"module {o.__name__}"
        if isinstance(o, types.FrameType):
            return f"frame {o.f_code.co_qualname} ({o.f_code.co_filename}:{o.f_lineno})"
        if isinstance(o, (types.FunctionType, types.MethodType)):
            return f"function {getattr(o, '__module__', '?')}.{getattr(o, '__qualname__', '?')}"
        if isinstance(o, functools._lru_cache_wrapper):  # type: ignore[attr-defined]
            wrapped = getattr(o, "__wrapped__", None)
            return f"lru_cache of {getattr(wrapped, '__module__', '?')}.{getattr(wrapped, '__qualname__', '?')}"
        if isinstance(o, type):
            return f"class {o.__module__}.{o.__qualname__}"
        if type(o).__name__ == "cell":
            return "closure cell"
        if isinstance(o, dict):
            return f"dict({len(o)})"
        if isinstance(o, (list, tuple, set)):
            return f"{type(o).__name__}({len(o)})"
        return f"{type(o).__module__}.{type(o).__qualname__}"

    def is_root(o: object) -> bool:
        return isinstance(o, (types.ModuleType, types.FrameType, type, functools._lru_cache_wrapper))  # type: ignore[attr-defined]

    def walk(o: object, path: list[str], level: int) -> None:
        if len(chains) >= 12:
            return
        found = gc.get_referrers(o)
        seen.update((id(found), id(path)))
        # The walk's own lists, its frames and iterators are no holders.
        referrers = [
            r for r in found
            if id(r) not in seen and type(r).__name__ not in ("list_iterator", "cell_iterator")
            and not (isinstance(r, types.FrameType) and r.f_code in (walk.__code__, _holders.__code__))
        ]
        if level == depth or is_root(o) or not referrers:
            chains.append(" <- ".join(path))
            return
        for referrer in referrers:
            seen.add(id(referrer))
            walk(referrer, [*path, label(referrer)], level + 1)

    gc.collect()
    walk(obj, [label(obj)], 0)
    # A chain that ends in a module, class, cache or frame names a holder; list those first.
    return sorted(chains, key=lambda chain: not any(word in chain.rsplit(" <- ", 1)[-1] for word in ("module", "class", "lru_cache", "frame")))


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
    if not _collected(seen):
        kept = seen()
        chains = _holders(kept) if kept is not None else []
        del kept
        raise AssertionError(
            "a finished test's engine is still reachable: something keeps the client fixture's session "
            "factory alive. What holds it (KAN-1233):\n  " + "\n  ".join(chains or ["(collected while naming it)"])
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
