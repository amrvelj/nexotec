"""KAN-1140: the engine a `client` test used is released when the test ends.

FastAPI (0.141) classifies every dependency callable through `lru_cache(maxsize=4096)`
caches keyed by the callable itself (`fastapi.dependencies.models`) and keeps an entry
after the override is popped. The `client` fixture used to override `get_db` and
`get_session_factory` with closures made per test, so every test's session factory, engine
and the engine's compiled-statement cache stayed reachable from those caches: 5–20 MB a
test, until a `pytest -n auto` worker grew to ~4 GB and was OOM-killed near the end of the
Postgres lane («worker 'gw0' crashed»). The overrides are now two module-level functions
(`tests/conftest.py`), so a finished test's engine has no referrer left.

The test drives the fixture's own body (`client_on`) on an engine of its own, sends a
request that resolves `get_db` (so the override goes through FastAPI's caches), leaves the
block as a test's teardown does, and asserts the engine is collectable. Proved red against
the closures.
"""

import gc
import weakref

from tests.conftest import _make_engine, client_on


def test_a_finished_clients_engine_is_collectable():
    engine = _make_engine()
    with client_on(engine) as test_client:
        # The sign-in resolves `get_db` and `get_session_factory` through the overrides.
        answer = test_client.post("/v1/auth/login", json={"email": "nobody@example.invalid", "password": "x" * 12})
        assert answer.status_code in (400, 401, 422)
    engine.dispose()
    seen = weakref.ref(engine)
    del engine, test_client, answer
    gc.collect()
    assert seen() is None, (
        "a finished test's engine is still reachable: something keeps the client fixture's session "
        "factory alive (a per-test override closure in FastAPI's classification caches?)"
    )
