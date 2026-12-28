"""The Idempotency-Key route class itself (app/core/idempotent_route.py, KAN-119).

Exercised on a small app of its own, so each property is pinned on a route
built for it: replay, 409 on reuse with another request, the claim against a
concurrent twin, release on failure, authorisation before replay, a retried
transition, async endpoints, the routes the class refuses, and the purge.
The per-route tests for the real routes live beside each context's tests
(tests/platform/test_platform_idempotency.py, ...).
"""

import datetime as dt
import hashlib
import os
import random
import threading
import time
import tracemalloc
import uuid

import httpx
import pytest
import uvicorn
from fastapi import APIRouter, Body, Depends, FastAPI, Response
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app import worker
from app.core import idempotent_route
from app.core.auth import Principal, create_access_token, get_current_principal
from app.core.base import utcnow
from app.core.concurrency import check_version, require_if_match
from app.core.daily_scheduler import _REGISTRY, registered_job_names
from app.core.errors import ConflictError, ForbiddenError, register_error_handlers
from app.core.idempotency_model import IdempotencyRecord
from app.core.idempotent_route import (
    IDEMPOTENCY_RECORD_TTL,
    IdempotentRoute,
    _KeyedRequest,
    purge_expired_idempotency_records,
    replay_stored_response,
)
from app.core.observability import ObservabilityMiddleware
from app.db import get_db
from tests.race_support import LOCK_WAIT_SECONDS

_postgres_only = pytest.mark.skipif(
    not os.environ.get("DMS_TEST_DATABASE_URL"),
    reason="concurrent sessions on one shared SQLite connection prove nothing; Postgres is the lane of record",
)


class Thing(BaseModel):
    name: str


class _Backend:
    """What the test app's routes did, so a test can count the work."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.version = 1
        self.fail_next = False
        self.started = threading.Event()
        self.proceed = threading.Event()


def _build_app(backend: _Backend, engine) -> FastAPI:
    router = APIRouter(route_class=IdempotentRoute)

    @router.post("/things", status_code=201)
    def create_thing(body: Thing, principal: Principal = Depends(get_current_principal)):
        if backend.fail_next:
            backend.fail_next = False
            raise ConflictError("Refused once.")
        backend.calls.append(body.name)
        return {"id": str(uuid.uuid4()), "name": body.name}

    @router.post("/other-things", status_code=201)
    def create_other_thing(body: Thing, principal: Principal = Depends(get_current_principal)):
        backend.calls.append(f"other:{body.name}")
        return {"id": str(uuid.uuid4()), "name": body.name}

    @router.post("/things/{thing_id}/finish")
    def finish_thing(
        thing_id: uuid.UUID,
        if_match: int = Depends(require_if_match),
        principal: Principal = Depends(get_current_principal),
    ):
        check_version(backend.version, if_match, entity_name="Thing")
        backend.version += 1
        backend.calls.append("finish")
        return {"id": str(thing_id), "version": backend.version}

    @router.post("/slow-things", status_code=201)
    def create_slow_thing(body: Thing, principal: Principal = Depends(get_current_principal)):
        backend.calls.append(body.name)
        backend.started.set()
        assert backend.proceed.wait(LOCK_WAIT_SECONDS)
        return {"id": str(uuid.uuid4()), "name": body.name}

    def _managers_only(principal: Principal = Depends(get_current_principal)) -> Principal:
        if not principal.is_dealer_manager:
            raise ForbiddenError("Managers only.")
        return principal

    @router.post("/guarded-things", status_code=201)
    def create_guarded_thing(body: Thing, principal: Principal = Depends(_managers_only)):
        backend.calls.append(body.name)
        return {"id": str(uuid.uuid4()), "name": body.name}

    @router.post("/async-things", status_code=201)
    async def create_async_thing(body: Thing, principal: Principal = Depends(get_current_principal)):
        backend.calls.append(body.name)
        return {"id": str(uuid.uuid4()), "name": body.name}

    @router.post("/declined-things")
    def decline_thing(body: Thing, principal: Principal = Depends(get_current_principal)) -> JSONResponse:
        backend.calls.append(body.name)
        return JSONResponse(status_code=503, content={"error": {"code": "busy", "message": "Busy."}})

    @router.post("/photos", status_code=201)
    def upload_photo(
        photo: bytes = Body(media_type="image/jpeg"), principal: Principal = Depends(get_current_principal)
    ):
        backend.calls.append(f"photo:{len(photo)}")
        return {"id": str(uuid.uuid4()), "length": len(photo)}

    @router.get("/things")
    def list_things(principal: Principal = Depends(get_current_principal)):
        return backend.calls

    app = FastAPI()
    register_error_handlers(app)
    app.include_router(router, prefix="/v1")
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    def _db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _db
    return app


@pytest.fixture()
def backend() -> _Backend:
    return _Backend()


@pytest.fixture()
def test_client(backend, engine) -> TestClient:
    return TestClient(_build_app(backend, engine))


def _headers(*, tenant_id: uuid.UUID | None = None, key: str | None = None, manager: bool = True, **extra) -> dict:
    token = create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=tenant_id or _TENANT,
        group_id=uuid.uuid4(),
        roles=frozenset(),
        is_dealer_manager=manager,
    )
    headers = {"Authorization": f"Bearer {token}", **extra}
    if key is not None:
        headers["Idempotency-Key"] = key
    return headers


_TENANT = uuid.uuid4()


def _records(db_session) -> list[IdempotencyRecord]:
    db_session.expire_all()
    return list(db_session.scalars(select(IdempotencyRecord)))


# --- replay and reuse -----------------------------------------------------


def test_the_same_key_twice_runs_the_route_once_and_answers_the_same(test_client, backend, db_session):
    key = str(uuid.uuid4())
    first = test_client.post("/v1/things", json={"name": "a"}, headers=_headers(key=key))
    second = test_client.post("/v1/things", json={"name": "a"}, headers=_headers(key=key))

    assert first.status_code == 201, first.text
    assert second.status_code == 201
    assert second.json() == first.json()
    assert backend.calls == ["a"]
    [record] = _records(db_session)
    assert (record.response_status, record.response_body) == (201, first.json())


def test_the_same_key_with_a_different_body_is_a_409(test_client, backend):
    key = str(uuid.uuid4())
    assert test_client.post("/v1/things", json={"name": "a"}, headers=_headers(key=key)).status_code == 201

    response = test_client.post("/v1/things", json={"name": "b"}, headers=_headers(key=key))

    assert response.status_code == 409
    assert response.json()["error"]["details"] == {"idempotencyKey": key}
    assert backend.calls == ["a"]


def test_the_same_key_on_another_route_is_a_409(test_client, backend):
    key = str(uuid.uuid4())
    assert test_client.post("/v1/things", json={"name": "a"}, headers=_headers(key=key)).status_code == 201

    response = test_client.post("/v1/other-things", json={"name": "a"}, headers=_headers(key=key))

    assert response.status_code == 409
    assert backend.calls == ["a"]


def test_without_a_key_every_request_runs_and_nothing_is_stored(test_client, backend, db_session):
    for _ in range(2):
        assert test_client.post("/v1/things", json={"name": "a"}, headers=_headers()).status_code == 201

    assert backend.calls == ["a", "a"]
    assert _records(db_session) == []


def test_keys_are_scoped_to_the_tenant_from_the_token(test_client, backend):
    key = str(uuid.uuid4())
    for tenant_id in (uuid.uuid4(), uuid.uuid4()):
        response = test_client.post("/v1/things", json={"name": "a"}, headers=_headers(tenant_id=tenant_id, key=key))
        assert response.status_code == 201

    assert backend.calls == ["a", "a"]


def test_body_key_order_and_spacing_do_not_make_another_request(test_client, backend):
    key = str(uuid.uuid4())
    headers = _headers(key=key, **{"Content-Type": "application/json"})
    first = test_client.post("/v1/things", content=b'{"name": "a"}', headers=headers)
    second = test_client.post("/v1/things", content=b'{"name":"a"}', headers=headers)

    assert (first.status_code, second.status_code) == (201, 201)
    assert second.json() == first.json()
    assert backend.calls == ["a"]


# --- a body that is not JSON (KAN-1779) ----------------------------------------

_PHOTO_HEADERS = {"Content-Type": "image/jpeg"}


def _photo(size: int, seed: int = 0) -> bytes:
    # Random bytes are what a photo looks like to a hash: mostly invalid UTF-8.
    return random.Random(seed).randbytes(size)


def test_the_same_photo_under_the_same_key_replays(test_client, backend, db_session):
    key = str(uuid.uuid4())
    photo = _photo(64 * 1024)
    first = test_client.post("/v1/photos", content=photo, headers=_headers(key=key, **_PHOTO_HEADERS))
    second = test_client.post("/v1/photos", content=photo, headers=_headers(key=key, **_PHOTO_HEADERS))

    assert first.status_code == 201, first.text
    assert second.status_code == 201
    assert second.json() == first.json()
    assert backend.calls == [f"photo:{len(photo)}"]


def test_another_photo_under_the_same_key_is_a_409(test_client, backend):
    key = str(uuid.uuid4())
    photo = _photo(64 * 1024)
    assert test_client.post("/v1/photos", content=photo, headers=_headers(key=key, **_PHOTO_HEADERS)).status_code == 201

    # One byte changed, the length the same: the hash alone tells them apart.
    other = bytes([photo[0] ^ 0xFF]) + photo[1:]
    response = test_client.post("/v1/photos", content=other, headers=_headers(key=key, **_PHOTO_HEADERS))

    assert response.status_code == 409
    assert response.json()["error"]["details"] == {"idempotencyKey": key}
    assert backend.calls == [f"photo:{len(photo)}"]


def test_a_photo_is_hashed_by_its_digest_and_length_never_as_text():
    photo = _photo(4096)

    body = idempotent_route._comparable_body("image/jpeg", photo)

    assert body == {"rawBody": {"sha256": hashlib.sha256(photo).hexdigest(), "length": 4096}}


def test_a_json_body_is_compared_exactly_as_before():
    # The stored hash of every JSON request already in the table stays what it was,
    # so a retry across the deploy still replays.
    raw = b'{"name": "a", "tags": [1, 2]}'
    for content_type in ("application/json", "application/json; charset=utf-8", "application/merge-patch+json"):
        assert idempotent_route._comparable_body(content_type, raw) == {"name": "a", "tags": [1, 2]}
    assert idempotent_route._comparable_body("application/json", b"") is None


def test_a_body_without_a_content_type_is_never_parsed():
    # FastAPI reads no JSON body without the header (strict Content-Type), so such a body is bytes to us too.
    raw = b'{"name": "a"}'

    assert idempotent_route._comparable_body(None, raw) == {
        "rawBody": {"sha256": hashlib.sha256(raw).hexdigest(), "length": len(raw)}
    }


def test_two_photos_that_decode_to_the_same_text_are_two_requests(test_client, backend):
    # Decoded with replacement, both read «\ufffd\ufffd»: before KAN-1779 the second replayed the first.
    key = str(uuid.uuid4())
    assert test_client.post("/v1/photos", content=b"\xff\xfe", headers=_headers(key=key, **_PHOTO_HEADERS)).status_code == 201

    response = test_client.post("/v1/photos", content=b"\xfe\xff", headers=_headers(key=key, **_PHOTO_HEADERS))

    assert response.status_code == 409
    assert backend.calls == ["photo:2"]


# The 10 MB photo the publishing profile takes at most. Before KAN-1779 the hashing
# alone decoded it into text and wrote that out as JSON: well over 100 MB added.
_TEN_MB = 10 * 1024 * 1024
_ADDED_MEMORY_LIMIT = 3 * _TEN_MB


def test_a_10_mb_photo_with_a_key_adds_little_memory(test_client, backend):
    photo = _photo(_TEN_MB)
    headers = _headers(key=str(uuid.uuid4()), **_PHOTO_HEADERS)

    tracemalloc.start()
    try:
        baseline, _ = tracemalloc.get_traced_memory()
        tracemalloc.reset_peak()
        response = test_client.post("/v1/photos", content=photo, headers=headers)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert response.status_code == 201, response.text
    # What is left over the baseline holds the body the client sends and the copy
    # the server reads: about two times the photo. The limit allows three.
    assert peak - baseline < _ADDED_MEMORY_LIMIT, f"added {(peak - baseline) / 2**20:.0f} MiB"


# --- the claim against concurrent twins -----------------------------------


@_postgres_only
def test_a_concurrent_twin_gets_409_and_never_runs_the_route(test_client, backend, db_session):
    """The double click: the second request arrives while the first is still
    running. Before KAN-119 both missed the lookup and both did the work."""

    key = str(uuid.uuid4())
    first: list = []
    thread = threading.Thread(
        target=lambda: first.append(test_client.post("/v1/slow-things", json={"name": "a"}, headers=_headers(key=key)))
    )
    thread.start()
    try:
        assert backend.started.wait(LOCK_WAIT_SECONDS)
        [claim] = _records(db_session)
        assert claim.response_status is None

        twin = test_client.post("/v1/slow-things", json={"name": "a"}, headers=_headers(key=key))
    finally:
        backend.proceed.set()
        thread.join(LOCK_WAIT_SECONDS)

    assert twin.status_code == 409
    assert "still being processed" in twin.json()["error"]["message"]
    assert first[0].status_code == 201
    retry = test_client.post("/v1/slow-things", json={"name": "a"}, headers=_headers(key=key))
    assert retry.json() == first[0].json()
    assert backend.calls == ["a"]


@_postgres_only
def test_a_browser_that_gave_up_finds_its_answer_under_the_same_key(backend, engine, db_session):
    """KAN-1719: the app gives a request up after its limit (`src/api/requestLimits.ts`) and closes the
    connection. The route runs to its end all the same and its answer is kept, so sending the change
    again under its key does it once. A real server on a port: the test client cannot hang up."""

    app = _build_app(backend, engine)
    app.add_middleware(ObservabilityMiddleware)  # as the app has it: a middleware may end a route on a hang-up
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_config=None))
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.01)
        address = "http://{}:{}".format(*server.servers[0].sockets[0].getsockname())
        key = str(uuid.uuid4())
        with httpx.Client(base_url=address, trust_env=False) as browser, pytest.raises(httpx.ReadTimeout):
            browser.post("/v1/slow-things", json={"name": "a"}, headers=_headers(key=key), timeout=2)
        assert backend.started.is_set()
        with httpx.Client(base_url=address, trust_env=False) as browser:
            still_running = browser.post("/v1/slow-things", json={"name": "a"}, headers=_headers(key=key))
            assert still_running.status_code == 409
            assert still_running.json()["error"]["details"] == {"idempotencyKey": key}

            backend.proceed.set()
            while not (kept := _records(db_session))[0].response_status and time.monotonic() < deadline:
                time.sleep(0.01)
            again = browser.post("/v1/slow-things", json={"name": "a"}, headers=_headers(key=key))
        assert (again.status_code, again.json()) == (201, kept[0].response_body)
        assert backend.calls == ["a"]
    finally:
        backend.proceed.set()
        server.should_exit = True
        thread.join(LOCK_WAIT_SECONDS)


@_postgres_only
def test_a_twin_that_loses_the_insert_race_finds_the_claim(engine, db_session, monkeypatch):
    """Both looked before either inserted: the loser's insert hits the primary
    key and it looks again, now finding the winner's claim."""

    def keyed() -> _KeyedRequest:
        return _KeyedRequest(key="k", tenant_id=_TENANT, path="/v1/things", body={"name": "a"}, bind=engine)

    winner = keyed()
    assert winner.claim() is None

    real_lookup = idempotent_route.find_cached_response
    lookups: list[int] = []

    def lookup_missing_the_winner_once(*args, **kwargs):
        lookups.append(1)
        return None if len(lookups) == 1 else real_lookup(*args, **kwargs)

    monkeypatch.setattr(idempotent_route, "find_cached_response", lookup_missing_the_winner_once)
    loser = keyed()
    with pytest.raises(ConflictError, match="still being processed"):
        loser.claim()

    assert len(lookups) == 2
    assert not loser.claimed
    assert len(_records(db_session)) == 1


# --- release on failure ---------------------------------------------------


def test_a_failed_request_releases_the_key_for_a_corrected_retry(test_client, backend, db_session):
    key = str(uuid.uuid4())
    backend.fail_next = True
    refused = test_client.post("/v1/things", json={"name": "a"}, headers=_headers(key=key))
    assert refused.status_code == 409
    assert _records(db_session) == []

    retried = test_client.post("/v1/things", json={"name": "a"}, headers=_headers(key=key))
    assert retried.status_code == 201
    assert backend.calls == ["a"]


def test_an_invalid_body_never_claims_the_key(test_client, backend, db_session):
    key = str(uuid.uuid4())
    response = test_client.post("/v1/things", json={"nom": "a"}, headers=_headers(key=key))

    assert response.status_code == 422
    assert _records(db_session) == []
    assert test_client.post("/v1/things", json={"name": "a"}, headers=_headers(key=key)).status_code == 201


def test_a_non_2xx_response_is_not_stored(test_client, backend, db_session):
    key = str(uuid.uuid4())
    for _ in range(2):
        response = test_client.post("/v1/declined-things", json={"name": "a"}, headers=_headers(key=key))
        assert response.status_code == 503

    assert backend.calls == ["a", "a"]
    assert _records(db_session) == []


# --- authorisation, transitions, async ------------------------------------


def test_a_replay_still_requires_the_routes_own_authorisation(test_client, backend):
    key = str(uuid.uuid4())
    created = test_client.post("/v1/guarded-things", json={"name": "a"}, headers=_headers(key=key, manager=True))
    assert created.status_code == 201

    replay_attempt = test_client.post(
        "/v1/guarded-things", json={"name": "a"}, headers=_headers(key=key, manager=False)
    )

    assert replay_attempt.status_code == 403
    assert backend.calls == ["a"]


def test_a_retried_transition_gets_its_original_success_not_a_version_conflict(test_client, backend):
    thing_id = uuid.uuid4()
    key = str(uuid.uuid4())
    first = test_client.post(f"/v1/things/{thing_id}/finish", headers=_headers(key=key, **{"If-Match": "1"}))
    retried = test_client.post(f"/v1/things/{thing_id}/finish", headers=_headers(key=key, **{"If-Match": "1"}))
    unkeyed = test_client.post(f"/v1/things/{thing_id}/finish", headers=_headers(**{"If-Match": "1"}))

    assert first.status_code == 200, first.text
    assert retried.status_code == 200
    assert retried.json() == first.json() == {"id": str(thing_id), "version": 2}
    assert unkeyed.status_code == 409
    assert backend.calls == ["finish"]


def test_an_async_route_honours_the_key_too(test_client, backend):
    key = str(uuid.uuid4())
    first = test_client.post("/v1/async-things", json={"name": "a"}, headers=_headers(key=key))
    second = test_client.post("/v1/async-things", json={"name": "a"}, headers=_headers(key=key))

    assert (first.status_code, second.status_code) == (201, 201)
    assert second.json() == first.json()
    assert backend.calls == ["a"]


# --- the contract ---------------------------------------------------------


def test_the_header_is_declared_optional_and_bounded_on_posts_only(backend, engine):
    spec = _build_app(backend, engine).openapi()

    [header] = [
        p for p in spec["paths"]["/v1/things"]["post"]["parameters"] if p["name"] == "Idempotency-Key"
    ]
    assert header["in"] == "header"
    assert header["required"] is False
    assert header["schema"]["anyOf"][0]["maxLength"] == 255
    assert all(p["name"] != "Idempotency-Key" for p in spec["paths"]["/v1/things"]["get"].get("parameters", []))


def test_a_key_longer_than_the_column_is_a_422(test_client, backend):
    response = test_client.post("/v1/things", json={"name": "a"}, headers=_headers(key="k" * 256))

    assert response.status_code == 422
    assert backend.calls == []


def test_routes_a_replay_cannot_reproduce_are_refused_when_built():
    router = APIRouter(route_class=IdempotentRoute)

    with pytest.raises(TypeError, match="query parameters"):

        @router.post("/with-query")
        def with_query(dry_run: bool = False):
            return {}

    with pytest.raises(TypeError, match="Response"):

        @router.post("/with-cookie")
        def with_cookie(response: Response):
            response.set_cookie("session", "x")
            return {}

    @router.get("/reads-may-take-queries")
    def read_with_query(dry_run: bool = False):
        return {}


def test_a_claim_in_flight_has_nothing_to_replay():
    record = IdempotencyRecord(idempotency_key="k", tenant_id=_TENANT, request_path="/p", request_hash="h")

    with pytest.raises(ConflictError, match="still being processed"):
        replay_stored_response(record)

    record.response_status, record.response_body = 204, None
    assert replay_stored_response(record).status_code == 204


# --- retention ------------------------------------------------------------


def test_records_older_than_a_day_are_purged_in_flight_claims_included(db_session):
    now = utcnow()

    def record(key: str, age: dt.timedelta, status: int | None, path: str = "/v1/things") -> IdempotencyRecord:
        return IdempotencyRecord(
            idempotency_key=key,
            tenant_id=_TENANT,
            request_path=path,
            request_hash="h",
            response_status=status,
            response_body={"id": key} if status else None,
            created_at=now - age,
        )

    db_session.add_all(
        [
            record("expired", dt.timedelta(hours=25), 201),
            record("stuck", dt.timedelta(hours=25), None),
            record("fresh", dt.timedelta(hours=23), 201),
            # inventory's own Pattern-B key: its late-duplicate promise is not ours to shorten
            record("inventory-own", dt.timedelta(days=30), 201, path=f"inventory.reserve:{uuid.uuid4()}"),
        ]
    )
    db_session.commit()

    assert purge_expired_idempotency_records(db_session, now=now) == 2
    assert sorted(r.idempotency_key for r in _records(db_session)) == ["fresh", "inventory-own"]
    assert IDEMPOTENCY_RECORD_TTL == dt.timedelta(hours=24)
    assert db_session.scalar(select(func.count()).select_from(IdempotencyRecord)) == 2


def test_the_worker_registers_the_daily_purge():
    _REGISTRY.clear()
    try:
        worker.register_daily_jobs()
        assert "core.idempotency_records.purge" in registered_job_names()
    finally:
        _REGISTRY.clear()
