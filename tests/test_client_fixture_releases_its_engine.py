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

KAN-1291 (and its duplicate KAN-1233): the first test failed now and then in the full parallel lane
although nothing kept the engine. The engine is a reference cycle (its statement cache refers back to
it), so only a garbage collection frees it, and anyio's worker thread still holds its last call's
arguments for a moment after the answer is back (`WorkerThread.run`, until its `del item, context, func,
args, …`): here the 401's traceback, whose frames hold the session. A pass that starts in that moment
leaves the engine, and holds the GIL to its end, so the thread lets go only afterwards. The wait was
bounded by two seconds alone: when that one pass took longer (a large heap, a loaded machine), the test
gave up without a second. Holding the thread up by 0.3 s before one such pass fails the old wait with the
very chains the red runs printed. The wait now ends only after both its seconds and its passes.
"""

import functools
import gc
import sys
import threading
import time
import types
import uuid
import weakref

import pytest
from sqlalchemy.orm import Session

from tests.conftest import _create_all, _make_engine, client_on, release_engine
from tests.demo_models import DemoWidget
from tests.race_support import LOCK_WAIT_SECONDS, hold_until_released, wait_until_paused


def _collected(ref: weakref.ref, seconds: float = 2.0, passes: int = 10, took: list[float] | None = None) -> bool:
    """Whether `ref`'s object is collected before both `seconds` are over and `passes` collections ran.
    Time alone is no bound: one pass of a large heap can outlast it (KAN-1291). A kept reference never
    clears, so this waits on the condition and still fails on a real leak. `took` receives each pass's
    seconds."""

    took = [] if took is None else took
    deadline = time.monotonic() + seconds
    while True:
        started = time.monotonic()
        gc.collect()
        took.append(time.monotonic() - started)
        if ref() is None:
            return True
        if len(took) >= passes and time.monotonic() > deadline:
            return False
        time.sleep(0.05)  # lets the other threads run: one of them may be about to let go


# A chain ends here. Not at a frame: one the collector sees belongs to a finished call, and what keeps it
# (a traceback, a generator) is the holder.
_ROOTS = (types.ModuleType, type, functools._lru_cache_wrapper)


def _label(o: object) -> str:
    if isinstance(o, types.ModuleType):
        return f"module {o.__name__}"
    if isinstance(o, types.FrameType):
        return f"frame {o.f_code.co_qualname} ({o.f_code.co_filename}:{o.f_lineno})"
    if isinstance(o, (types.FunctionType, types.MethodType)):
        return f"function {getattr(o, '__module__', '?')}.{getattr(o, '__qualname__', '?')}"
    if isinstance(o, functools._lru_cache_wrapper):
        wrapped = getattr(o, "__wrapped__", None)
        return f"lru_cache of {getattr(wrapped, '__module__', '?')}.{getattr(wrapped, '__qualname__', '?')}"
    if isinstance(o, type):
        return f"class {o.__module__}.{o.__qualname__}"
    if type(o).__name__ == "cell":
        return "closure cell"
    if isinstance(o, (dict, list, tuple, set)):
        return f"{type(o).__name__}({len(o)})"
    return f"{type(o).__module__}.{type(o).__qualname__}"


def _holders(obj: object, depth: int = 12, most: int = 12) -> list[str]:
    """KAN-1233: when a finished test's engine stays reachable, name what holds it: the shortest chain of
    referrers from the engine to each module, class or `lru_cache` (FastAPI classifies dependency callables
    through them, KAN-1140), `depth` steps at most, to an object nothing tracked refers to, and to each
    local of a frame running in another thread — so a failure in the full parallel lane says which
    leftover it is. Empty when nothing but the object's own cycles refers to it: no holder, only a
    collection still to come (KAN-1291).

    Breadth first, one pass over the heap a level: a chain is then the shortest one, and an object first
    met at the depth limit was met on no shorter path."""

    # `gc.get_referrers` does not see what a running frame holds, so the other threads' locals are read
    # by themselves, and first: the walk below takes seconds, and one of them may let go meanwhile.
    local_values: list[object] = []
    local_names: list[str] = []
    threads = {t.ident: t.name for t in threading.enumerate()}
    frame: types.FrameType | None
    for ident, frame in sys._current_frames().items():
        while ident != threading.get_ident() and frame is not None:
            for name, value in dict(frame.f_locals).items():
                local_values.append(value)
                local_names.append(f"local {name!r} of {_label(frame)} in thread {threads.get(ident, ident)!r}")
            frame = frame.f_back

    gc.collect()
    asker = sys._getframe(1)
    parents: dict[int, int | None] = {id(obj): None}
    reached: list[object] = [obj]  # keeps every object met alive, so an id names one object
    names = {id(obj): _label(obj)}
    chains: list[str] = []

    def chain(key: int | None) -> str:
        path = []
        while key is not None:
            path.append(names[key])
            key = parents[key]
        return " <- ".join(reversed(path))

    layer: list[object] = [obj]
    for _ in range(depth):
        # The walk's own containers and the frames of this call are no holders.
        own = {id(o) for o in (parents, reached, names, chains, layer, local_values, asker, sys._getframe())}
        wanted = {id(o) for o in layer}
        held: set[int] = set()
        following: list[object] = []
        own.add(id(following))
        found = gc.get_referrers(*layer)
        own.add(id(found))
        for referrer in found:
            if id(referrer) in own:
                continue
            targets = [id(o) for o in gc.get_referents(referrer) if id(o) in wanted]
            held.update(targets)
            if id(referrer) in parents or not targets:
                continue
            parents[id(referrer)] = targets[0]
            names[id(referrer)] = _label(referrer)
            reached.append(referrer)
            if isinstance(referrer, _ROOTS):
                chains.append(chain(id(referrer)))
            else:
                following.append(referrer)
        chains += [f"{chain(key)} (nothing tracked refers to it)" for key in wanted - held if key != id(obj)]
        del found
        if not following:
            break
        layer = following

    running = [
        f"{chain(id(value))} <- {name}" for name, value in zip(local_names, local_values, strict=True) if id(value) in parents
    ]
    return [*running, *sorted(chains, key=len)][:most]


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
    took: list[float] = []
    if not _collected(seen, took=took):
        kept = seen()
        chains = _holders(kept) if kept is not None else []
        del kept
        late = _collected(seen, seconds=0, passes=1)
        raise AssertionError(
            f"a finished test's engine is still reachable after {len(took)} collections (the longest "
            f"{max(took):.1f} s), " + (
                "and was collected right after: no lasting holder, something let go late. "
                if late else "and stays so: something keeps the client fixture's session factory alive. "
            ) + "What held it (KAN-1233):\n  " + "\n  ".join(chains or ["(only its own cycles)"])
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


# --- the wait and the diagnosis themselves (KAN-1291) ---


@pytest.fixture()
def light_heap():
    """The process's own objects out of the collector's way, so a pass takes milliseconds."""

    gc.freeze()
    yield
    gc.unfreeze()


class _Held:
    """A cycle, as the engine is one: only a collection frees it."""

    def __init__(self) -> None:
        self.me = self


def _hold_until(let_go: threading.Event, box: list[object]) -> threading.Thread:
    """A thread whose running frame alone holds the box's object, as anyio's worker does its request."""

    has_it = threading.Event()

    def hold() -> None:
        still_mine = box.pop()
        has_it.set()
        hold_until_released(let_go)
        del still_mine

    thread = threading.Thread(target=hold, name="kan-1291 holder", daemon=True)
    thread.start()
    wait_until_paused(has_it, thread, [], "the holder never took the object")
    return thread


def test_the_wait_outlasts_one_slow_collection(light_heap, monkeypatch):
    """The failure of KAN-1291, made certain: the holder lets go only after the first pass, and that pass
    alone takes longer than the wait's seconds."""

    let_go = threading.Event()
    box: list[object] = [_Held()]
    seen = weakref.ref(box[0])
    thread = _hold_until(let_go, box)
    collect = gc.collect
    passes: list[bool] = []

    def slow_first_pass() -> None:
        collect()
        passes.append(seen() is None)
        if len(passes) == 1:
            time.sleep(0.1)
            let_go.set()
            thread.join(timeout=LOCK_WAIT_SECONDS)

    monkeypatch.setattr(gc, "collect", slow_first_pass)

    assert _collected(seen, seconds=0.05)
    assert passes == [False, True]


def test_a_kept_object_still_fails_the_wait(light_heap):
    kept = _Held()
    took: list[float] = []

    assert not _collected(weakref.ref(kept), seconds=0, passes=3, took=took)
    assert len(took) == 3


_LEFTOVERS: list[object] = []


def test_the_holder_is_named_beside_a_longer_way_to_it():
    """What a module keeps refers to the object twice: directly, and through a chain of lists met first
    that is as long as the walk is deep. A depth-first walk used the keeper up at the chain's end and
    never named the module."""

    held = _Held()
    chain: list[object] = [held]
    for _ in range(2):
        chain = [chain]
    keeper = [chain, held]
    _LEFTOVERS.append(keeper)
    del chain, keeper
    try:
        chains = _holders(held, depth=4)
    finally:
        _LEFTOVERS.clear()

    assert f"{__name__}._Held <- list(2) <- list(1) <- dict({len(globals())}) <- module {__name__}" in chains


def test_a_running_thread_that_holds_the_object_is_named(light_heap):
    let_go = threading.Event()
    box: list[object] = [_Held()]
    seen = weakref.ref(box[0])
    thread = _hold_until(let_go, box)
    try:
        [chain] = [c for c in _holders(seen()) if "in thread" in c]
    finally:
        let_go.set()
        thread.join(timeout=LOCK_WAIT_SECONDS)

    assert "local 'still_mine' of frame _hold_until.<locals>.hold" in chain
    assert chain.endswith("in thread 'kan-1291 holder'")


def test_an_object_only_its_own_cycle_refers_to_has_no_holder(light_heap):
    """The walk names none of its own lists (KAN-1291's chains ended in them)."""

    assert _holders(_Held()) == []
