"""Idempotency-Key on every POST, as a route class (API conventions, ADR-035; KAN-119).

A router built with ``APIRouter(route_class=IdempotentRoute)`` makes every
POST route on it honour an optional ``Idempotency-Key`` header, with no code
in the handler:

- The header is declared in the route's OpenAPI (optional: requiring it is a
  breaking contract change and needs its own decision).
- After the route's own dependencies have run — authentication, permission
  checks, If-Match parsing — and its body has validated, the key is looked up
  for the caller's tenant (from the token, never the request):
  - a completed record for the same path and body: its stored response is
    returned and the handler does not run. A retried state transition gets
    its original success back, not a 409 version mismatch.
  - the same key with a different path or body: 409 (``find_cached_response``).
  - a claim still in flight: 409 — the first request is still running.
- Otherwise the key is CLAIMED before the handler runs: a row with no response
  yet, committed in its own transaction. A concurrent twin (the double click,
  the client retry racing the original) finds the claim instead of doing the
  work a second time. The hand-copied pattern this replaces stored the key
  only after the handler had committed, so two concurrent requests both
  missed the lookup and both created a record.
- A 2xx response completes the claim with the status and JSON body actually
  sent. Anything else — an exception, a non-2xx response — deletes it, so the
  user can correct the form and submit again under the same key.

What it does not cover: a process dying between the handler's commit and the
completion leaves the claim in flight. Retries then get 409, never a
duplicate, until the daily purge removes the row: it runs once a day and takes
rows older than ``IDEMPOTENCY_RECORD_TTL``, so a claim can stand 24 to 48 hours.
Closing that window entirely needs the record written inside the service's
own transaction, as ``app/inventory/services/reservation.py`` does.

Records of HTTP requests are kept for at least ``IDEMPOTENCY_RECORD_TTL`` and
then purged by a daily job (``purge_expired_idempotency_records``, registered in
``app/daily_job_registry.py``): a retry comes within seconds or minutes, and a stored
response can carry personal data (a created contact's name and contact
details). The purge leaves alone the records a context writes under a path of
its own (inventory's ``inventory.reserve:<item>`` and the like, through
``app/core/idempotency.py`` directly): how long those guard against a late
duplicate is that context's promise, not this module's.

Client keys and the server's own keys share one table — its key is
``(idempotency_key, tenant_id)`` — so a client key shaped like an internal
one is refused with the standard 422 validation body (KAN-264, Anto
2026-10-12): sent as ``Idempotency-Key: sales.contract.reserve:<contract
id>:<car id>`` on any POST, it would otherwise take the key Sales reserves
that contract's car under and block the reservation with a 409. The shape is ``RESERVED_KEY_PATTERN``:
one of the fourteen context names, a dot, an action (dotted segments of
lowercase letters, digits, ``_`` and ``-``), a colon. A key that merely
contains a dot or a colon (``abc:def``, ``my.key``) is the client's. Every
internal key in ``app/`` must match the pattern
(``tests/architecture/test_internal_idempotency_keys_are_reserved.py``).

The stored request is the path and the JSON body — a body that is not JSON
(an uploaded photo) by its SHA-256 and length, never decoded (KAN-1779,
``_comparable_body``) — and the replay restores the
status and JSON body only. Routes that would break either assumption are
refused when they are built (``TypeError``): a POST with query parameters or a
form/file body, and an endpoint that takes ``Response`` to set cookies or
headers. Such a route keeps a plain router until the mechanism grows to cover
it.

**A POST with no principal** (a provider's signed status report, KAN-217 PR-8)
is a ``ScopedIdempotentRoute``: it has no token to take the tenant from, so
one of its own dependencies authenticates the call (a signature, a one-time
token) and names the scope the key is kept under through
``set_idempotency_scope`` — the tenant the authenticated call belongs to and
the path the record stores. The key is looked up only after that dependency
has run, as after authentication on every other route; a route of this class
that never names a scope is a programming error (500), never an unkeyed run.
"""

import dataclasses
import datetime as dt
import functools
import hashlib
import inspect
import json
import logging
import re
import uuid
from collections.abc import Callable, Iterator
from typing import Annotated, Any

from fastapi import Depends, Header, Request, Response, params
from fastapi.concurrency import run_in_threadpool
from fastapi.dependencies.models import Dependant
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import AfterValidator
from sqlalchemy import ColumnElement, and_, delete, update
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.base import utcnow
from app.core.errors import ConflictError

# _hash_request: the claim row must carry exactly the hash find_cached_response
# compares a later request against — both from the one function.
from app.core.idempotency import _hash_request, find_cached_response
from app.core.idempotency_model import IdempotencyRecord
from app.core.own_session import own_bind
from app.db import get_db

logger = logging.getLogger("app.core.idempotent_route")

IDEMPOTENCY_KEY_HEADER = "Idempotency-Key"
IDEMPOTENCY_RECORD_TTL = dt.timedelta(hours=24)

# The fourteen bounded contexts (CLAUDE.md). Written out because app/core
# imports no context (rule 8); the architecture test named in the module
# docstring checks them against the packages under app/.
RESERVED_KEY_CONTEXTS = (
    "platform",
    "worktime",
    "planning",
    "contact",
    "vehicle",
    "sales",
    "inventory",
    "valuation",
    "integration",
    "aftersales",
    "parts",
    "finance",
    "reporting",
    "compliance",
)
# KAN-264 — the shape of every key the server writes itself, e.g.
# `sales.contract.reserve:<contract id>:<car id>` or
# `inventory.reservation_sweep:<reservation id>`: `<context>.<action>:` and
# then anything. A client's Idempotency-Key of this shape is refused (422).
_ACTION_SEGMENT = r"[a-z][a-z0-9_-]*"
RESERVED_KEY_PATTERN = re.compile(
    rf"^(?:{'|'.join(RESERVED_KEY_CONTEXTS)})\.{_ACTION_SEGMENT}(?:\.{_ACTION_SEGMENT})*:"
)


def is_reserved_idempotency_key(key: str) -> bool:
    """Whether `key` has the shape of a key the server writes itself."""

    return RESERVED_KEY_PATTERN.match(key) is not None


def _refuse_reserved_key(value: str | None) -> str | None:
    if value is not None and is_reserved_idempotency_key(value):
        raise ValueError(
            "This Idempotency-Key has the shape the server reserves for its own keys "
            "(<context>.<action>:...). Send a fresh UUID instead."
        )
    return value

# The keyword the wrapped endpoint receives the key through. It never reaches
# the original endpoint.
_KEYED_REQUEST_PARAM = "idempotency_keyed_request__"
_STATE_ATTR = "idempotency_keyed_request"


def replay_stored_response(record: IdempotencyRecord) -> Response:
    """The response a completed record stores; 409 for a claim still in flight."""

    if record.response_status is None:
        raise ConflictError(
            "A request with this Idempotency-Key is still being processed.",
            details={"idempotencyKey": record.idempotency_key},
        )
    if record.response_body is None:
        return Response(status_code=record.response_status)
    return JSONResponse(status_code=record.response_status, content=record.response_body)


class _KeyedRequest:
    """One POST carrying an Idempotency-Key: claims, completes or releases the
    key. Each step is its own short transaction on a session of its own, so
    the claim commits before the handler starts and the handler's own
    transaction never carries it."""

    def __init__(self, *, key: str, tenant_id: uuid.UUID, path: str, body: Any, bind: Engine | Connection) -> None:
        self.key = key
        self.tenant_id = tenant_id
        self.path = path
        self.body = body
        self.bind = bind
        self.claimed = False

    def _session(self) -> Session:
        return Session(bind=self.bind, autoflush=False, expire_on_commit=False)

    def _own_claim(self) -> ColumnElement[bool]:
        return and_(
            IdempotencyRecord.idempotency_key == self.key,
            IdempotencyRecord.tenant_id == self.tenant_id,
            IdempotencyRecord.response_status.is_(None),
        )

    def claim(self) -> Response | None:
        """The stored response to replay, or None once the key is claimed for
        this request. Raises 409 for a different request under the key, or
        one still in flight."""

        with self._session() as db:
            for _ in range(2):
                stored = find_cached_response(
                    db, tenant_id=self.tenant_id, key=self.key, path=self.path, body=self.body
                )
                if stored is not None:
                    return replay_stored_response(stored)
                db.add(
                    IdempotencyRecord(
                        idempotency_key=self.key,
                        tenant_id=self.tenant_id,
                        request_path=self.path,
                        request_hash=_hash_request(self.body),
                    )
                )
                try:
                    db.commit()
                except IntegrityError:
                    # A concurrent twin claimed the key between the lookup and
                    # the insert: look again, now finding its claim.
                    db.rollback()
                    continue
                self.claimed = True
                return None
        # Claimed and released by others twice in a row while we looked.
        raise ConflictError(
            "A request with this Idempotency-Key is still being processed.",
            details={"idempotencyKey": self.key},
        )

    def complete(self, response: Response) -> None:
        raw = getattr(response, "body", None)
        if not isinstance(raw, bytes) or (raw and response.media_type != "application/json"):
            # Nothing replayable to store: let a retry run the route again.
            logger.warning(
                "idempotent POST answered with a body that cannot be stored; claim released",
                extra={"path": self.path, "mediaType": response.media_type},
            )
            self.release()
            return
        with self._session() as db:
            db.execute(
                update(IdempotencyRecord)
                .where(self._own_claim())
                .values(response_status=response.status_code, response_body=json.loads(raw) if raw else None)
            )
            db.commit()

    def release(self) -> None:
        with self._session() as db:
            db.execute(delete(IdempotencyRecord).where(self._own_claim()))
            db.commit()


def _is_json_media_type(content_type: str | None) -> bool:
    """``application/json`` or an ``application/…+json`` type: what FastAPI
    reads a JSON body from (its routes are strict about the Content-Type, so a
    body sent without one is never parsed as JSON and never validates as a
    model)."""

    if not content_type:
        return False
    media_type = content_type.split(";", 1)[0].strip().lower()
    return media_type == "application/json" or (media_type.startswith("application/") and media_type.endswith("+json"))


def _comparable_body(content_type: str | None, raw: bytes) -> Any:
    """What the stored request hash is taken over (KAN-1779).

    A body sent as JSON is compared as parsed JSON, exactly as before, so key
    order and spacing make no other request and a retry across a deploy still
    replays. Any other body (a photo, a PDF, or one sent with no Content-Type)
    is compared by its SHA-256 and length and is never decoded into text:
    decoding a 10 MB photo and writing it out as JSON for the hash cost the
    process over 100 MB, and decoding with replacement made two different
    photos one request. Only a body sent as JSON is parsed at all.
    """

    if not raw:
        return None
    if _is_json_media_type(content_type):
        try:
            return json.loads(raw)
        except ValueError:
            pass
    return {"rawBody": {"sha256": hashlib.sha256(raw).hexdigest(), "length": len(raw)}}


async def _keyed_request(
    request: Request,
    # The Header inside Annotated, so the AfterValidator runs: a reserved-shape
    # key is the standard 422 validation error, before anything is claimed.
    idempotency_key: Annotated[
        str | None,
        Header(
            alias=IDEMPOTENCY_KEY_HEADER,
            max_length=255,
            description=(
                "Optional. A fresh value (a UUID) per form submission, reused only when retrying that same "
                "submission. A retry gets the original response. The same key with a different request, or "
                "while the first request is still being processed, is a 409. Keys are kept for at least 24 "
                "hours. A key shaped like the server's own (`<context>.<action>:…`, e.g. "
                "`sales.contract.confirm:…`) is a 422."
            ),
        ),
        AfterValidator(_refuse_reserved_key),
    ] = None,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
) -> _KeyedRequest | None:
    if not idempotency_key:
        return None
    body = _comparable_body(request.headers.get("content-type"), await request.body())
    keyed = _KeyedRequest(
        key=idempotency_key, tenant_id=principal.tenant_id, path=request.url.path, body=body, bind=own_bind(db)
    )
    setattr(request.state, _STATE_ATTR, keyed)
    return keyed


@dataclasses.dataclass(frozen=True)
class IdempotencyScope:
    """What a ``ScopedIdempotentRoute``'s own authentication names: the
    tenant its key is kept under and the path the record stores (it may say
    more than the URL path, e.g. which record the call authenticated for)."""

    tenant_id: uuid.UUID
    path: str


_SCOPE_ATTR = "idempotency_scope"


def set_idempotency_scope(request: Request, scope: IdempotencyScope) -> None:
    """Called by a ``ScopedIdempotentRoute``'s authenticating dependency once
    the call is authenticated, before the key is looked up."""

    if not scope.path.startswith("/"):
        raise ValueError("An idempotency scope's path starts with '/' (the daily purge takes those).")
    setattr(request.state, _SCOPE_ATTR, scope)


async def _scoped_keyed_request(
    request: Request,
    idempotency_key: Annotated[
        str | None,
        Header(
            alias=IDEMPOTENCY_KEY_HEADER,
            max_length=255,
            description=(
                "Optional. A retry with the same key and the same request gets the original response; the same "
                "key with a different request is a 409. Keys are kept for at least 24 hours."
            ),
        ),
        AfterValidator(_refuse_reserved_key),
    ] = None,
    db: Session = Depends(get_db),
) -> _KeyedRequest | None:
    scope: IdempotencyScope | None = getattr(request.state, _SCOPE_ATTR, None)
    if scope is None:
        raise RuntimeError(
            f"POST {request.url.path}: a ScopedIdempotentRoute's dependencies named no idempotency scope"
        )
    if not idempotency_key:
        return None
    body = _comparable_body(request.headers.get("content-type"), await request.body())
    keyed = _KeyedRequest(key=idempotency_key, tenant_id=scope.tenant_id, path=scope.path, body=body, bind=own_bind(db))
    setattr(request.state, _STATE_ATTR, keyed)
    return keyed


def _with_idempotency_key(
    endpoint: Callable[..., Any], keyed_dependency: Callable[..., Any] = _keyed_request
) -> Callable[..., Any]:
    """The endpoint plus one trailing dependency, `_keyed_request`, resolved
    after every dependency the endpoint declares — so authentication and
    permission checks run before a stored response is ever replayed."""

    try:
        signature = inspect.signature(endpoint, eval_str=True)
    except NameError:
        signature = inspect.signature(endpoint)
    if any(p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD) for p in signature.parameters.values()):
        raise TypeError(f"IdempotentRoute cannot wrap {endpoint.__qualname__}: it takes *args or **kwargs")
    keyed_param = inspect.Parameter(
        _KEYED_REQUEST_PARAM, inspect.Parameter.KEYWORD_ONLY, default=Depends(keyed_dependency), annotation=Any
    )

    wrapper: Callable[..., Any]
    if inspect.iscoroutinefunction(endpoint):

        @functools.wraps(endpoint)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            keyed: _KeyedRequest | None = kwargs.pop(_KEYED_REQUEST_PARAM)
            if keyed is not None:
                stored = await run_in_threadpool(keyed.claim)
                if stored is not None:
                    return stored
            return await endpoint(*args, **kwargs)

        wrapper = async_wrapper
    else:

        @functools.wraps(endpoint)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            keyed: _KeyedRequest | None = kwargs.pop(_KEYED_REQUEST_PARAM)
            if keyed is not None:
                stored = keyed.claim()
                if stored is not None:
                    return stored
            return endpoint(*args, **kwargs)

        wrapper = sync_wrapper

    wrapper.__signature__ = signature.replace(  # type: ignore[union-attr]
        parameters=[*signature.parameters.values(), keyed_param]
    )
    return wrapper


def _dependants(dependant: Dependant) -> Iterator[Dependant]:
    yield dependant
    for sub in dependant.dependencies:
        yield from _dependants(sub)


def _refuse_unsupported(route: APIRoute) -> None:
    where = f"POST {route.path} ({route.endpoint.__qualname__})"
    for dependant in _dependants(route.dependant):
        if dependant.query_params:
            raise TypeError(f"{where}: query parameters are not part of the stored request")
        if any(isinstance(field.field_info, (params.Form, params.File)) for field in dependant.body_params):
            raise TypeError(f"{where}: a form or file body is not part of the stored request")
        if dependant.response_param_name is not None:
            raise TypeError(f"{where}: headers or cookies set on Response are not replayed")


class IdempotentRoute(APIRoute):
    """Every POST on a router built with this class honours Idempotency-Key
    (module docstring). Other methods are untouched."""

    keyed_dependency: Callable[..., Any] = staticmethod(_keyed_request)

    def __init__(self, path: str, endpoint: Callable[..., Any], **kwargs: Any) -> None:
        self.honours_idempotency_key = "POST" in {m.upper() for m in kwargs.get("methods") or ()}
        if self.honours_idempotency_key:
            endpoint = _with_idempotency_key(endpoint, type(self).keyed_dependency)
        super().__init__(path, endpoint, **kwargs)
        if self.honours_idempotency_key:
            _refuse_unsupported(self)

    def get_route_handler(self) -> Callable[[Request], Any]:
        handler = super().get_route_handler()
        if not self.honours_idempotency_key:
            return handler

        async def settle_idempotency_key(request: Request) -> Response:
            try:
                response: Response = await handler(request)
            except Exception:
                keyed = getattr(request.state, _STATE_ATTR, None)
                if keyed is not None and keyed.claimed:
                    await _settle(keyed.release)
                raise
            keyed = getattr(request.state, _STATE_ATTR, None)
            if keyed is not None and keyed.claimed:
                if 200 <= response.status_code < 300:
                    await _settle(keyed.complete, response)
                else:
                    await _settle(keyed.release)
            return response

        return settle_idempotency_key


class ScopedIdempotentRoute(IdempotentRoute):
    """A POST with no principal whose own dependency authenticates the call
    and names its ``IdempotencyScope`` (module docstring)."""

    keyed_dependency = staticmethod(_scoped_keyed_request)


async def _settle(step: Callable[..., None], *args: Any) -> None:
    """Completing or releasing a claim never changes the answer the caller
    gets: the route has already done its work (or failed). A step that fails
    leaves the claim in flight — retries get 409, never a duplicate — until
    the daily purge."""

    try:
        await run_in_threadpool(step, *args)
    except Exception:
        logger.exception("could not settle an Idempotency-Key claim; it stays in flight until purged")


def purge_expired_idempotency_records(db: Session, *, now: dt.datetime | None = None) -> int:
    """Daily job: deletes every record of an HTTP request (its path starts
    with "/") older than IDEMPOTENCY_RECORD_TTL, across tenants, in-flight
    claims included. A context's own records (``inventory.reserve:<item>``)
    are not touched — module docstring. Returns the number deleted."""

    cutoff = (now or utcnow()) - IDEMPOTENCY_RECORD_TTL
    result = db.execute(
        delete(IdempotencyRecord).where(
            IdempotencyRecord.created_at <= cutoff, IdempotencyRecord.request_path.startswith("/")
        )
    )
    db.commit()
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def run_daily_idempotency_record_purge(db: Session) -> None:
    deleted = purge_expired_idempotency_records(db)
    if deleted:
        logger.info("idempotency record purge", extra={"deleted": deleted})
