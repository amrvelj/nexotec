"""KAN-1143: binding the app to a test's engine leaves nothing behind that keeps the engine alive.

FastAPI remembers what it learns about each dependency callable by the callable's identity, in
lru_caches of 4,096 entries. The `client` fixture used to install fresh override closures per test,
and each one kept its sessionmaker, the test's engine and the engine's compiled-statement cache
alive: about 1 MB a test, 3-4 GB a worker over the suite, until the kernel killed a worker. The
overrides are now one function each for the whole run (tests/conftest.py's `app_on_engine`).
"""

from __future__ import annotations

import gc
import weakref

from fastapi.testclient import TestClient

from app.db import get_db, get_session_factory
from app.main import app as fastapi_app
from tests.conftest import _make_engine, app_on_engine


def test_an_engine_the_app_was_bound_to_is_freed_after_its_requests(engine):
    other = _make_engine()
    freed = weakref.ref(other)
    with app_on_engine(other):
        # a request whose route opens a database session: FastAPI looks at both overrides
        response = TestClient(fastapi_app).post(
            "/v1/auth/login", json={"email": "nobody@example.invalid", "password": "not-the-password-1"}
        )
    assert response.status_code == 401, response.text
    other.dispose()
    del other
    gc.collect()
    assert freed() is None, "something still holds the engine the app was bound to"


def test_the_overrides_are_the_same_functions_for_every_test(engine):
    with app_on_engine(engine):
        first = (fastapi_app.dependency_overrides[get_db], fastapi_app.dependency_overrides[get_session_factory])
    with app_on_engine(engine):
        second = (fastapi_app.dependency_overrides[get_db], fastapi_app.dependency_overrides[get_session_factory])
    assert first[0] is second[0] and first[1] is second[1]
    assert get_db not in fastapi_app.dependency_overrides  # removed once the last binding ends
