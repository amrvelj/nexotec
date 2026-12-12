"""The providers' delivery reports (KAN-217 PR-8) — Nexotec's routes that a
messaging provider calls, unauthenticated by a user: the call's own proof
is its whole authority (`services/delivery_reports.py` says which proof).

- `POST /v1/integrations/messaging/twilio-status?token=…` — Twilio's status
  callback for one SMS (form-encoded). The one-time token is read from the
  query string, which no log keeps (KAN-829); it is not declared as a query
  parameter, so it is not published either.
- `GET /v1/integrations/messaging/{connection_id}/meta-webhook` — Meta's
  subscription check (`hub.mode`, `hub.verify_token`, `hub.challenge`: Meta's
  names, read as sent — they are not this API's parameters, so they are not
  declared).
- `POST /v1/integrations/messaging/{connection_id}/meta-webhook` — Meta's
  signed status reports.

Every refusal is the same bare 404 — an unknown token, connection or
signature alike — so nothing confirms that a delivery or a connection
exists. Refused calls are bounded per client address and target and per
connection (KAN-1137, `services/webhook_guard.py`). A body above `MAX_REPORT_BYTES` is a 422 before anything is
looked up. Both POSTs honour `Idempotency-Key` (`ScopedIdempotentRoute`: the key is
kept under the Betrieb the authenticated call belongs to); neither provider
sends one, and a redelivered report is harmless anyway (forward only).
"""

import uuid

from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, UnprocessableEntityError
from app.core.idempotent_route import IdempotencyScope, ScopedIdempotentRoute, set_idempotency_scope
from app.db import get_db
from app.integration.adapters.messaging_providers import META_SIGNATURE_HEADER
from app.integration.models.connection import IntegrationConnection
from app.integration.services import delivery_reports
from app.integration.services.delivery_reports import TwilioCall

router = APIRouter(tags=["integrations"], route_class=ScopedIdempotentRoute)

_NO_STORE = {"Cache-Control": "no-store"}


async def _bounded_body(request: Request) -> bytes:
    """The raw body, refused (422) beyond `MAX_REPORT_BYTES` — read in chunks,
    so an oversized body is never held whole."""

    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > delivery_reports.MAX_REPORT_BYTES:
        raise _too_large()
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > delivery_reports.MAX_REPORT_BYTES:
            raise _too_large()
        chunks.append(chunk)
    body = b"".join(chunks)
    # Starlette keeps a body read once for later readers (the Idempotency-Key's hash).
    request._body = body
    return body


def _too_large() -> UnprocessableEntityError:
    return UnprocessableEntityError(
        "The report is too large.", details={"maxBytes": delivery_reports.MAX_REPORT_BYTES}
    )


def _not_found() -> NotFoundError:
    return NotFoundError("Not found.")


def _client_address(request: Request) -> str:
    """The caller's address for the refusal bounds (KAN-1137): behind the platform's proxy the LAST
    `X-Forwarded-For` entry, which the proxy appends — never the first, which the caller may write
    itself (the rule of `platform.identity`'s login throttle, FR-AU-08)."""

    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.rsplit(",", 1)[-1].strip()[:45]
    return (request.client.host if request.client else "")[:45]


def _twilio_call(
    request: Request, body: bytes = Depends(_bounded_body), db: Session = Depends(get_db)
) -> tuple[TwilioCall, bytes]:
    # Only the bounded body read is async; the lookup is a plain `def`, so FastAPI runs its
    # database work in the threadpool, never on the event loop.
    call = delivery_reports.authenticate_twilio(
        db, request.query_params.get(delivery_reports.TOKEN_QUERY_PARAMETER), client_address=_client_address(request)
    )
    if call is None:
        raise _not_found()
    # The record names the delivery, never the token.
    set_idempotency_scope(
        request, IdempotencyScope(tenant_id=call.tenant_id, path=f"{request.url.path}/{call.delivery_id}")
    )
    return call, body


def _meta_call(
    connection_id: uuid.UUID,
    request: Request,
    body: bytes = Depends(_bounded_body),
    signature: str | None = Header(default=None, alias=META_SIGNATURE_HEADER),
    db: Session = Depends(get_db),
) -> tuple[IntegrationConnection, bytes]:
    # A plain `def`: the App Secret's resolution (the secrets manager) and the database run in the
    # threadpool, never blocking the event loop; only the bounded body read above is async.
    connection = delivery_reports.authenticate_meta(
        db, connection_id, body=body, signature_header=signature, client_address=_client_address(request)
    )
    if connection is None or connection.tenant_id is None:
        raise _not_found()
    set_idempotency_scope(request, IdempotencyScope(tenant_id=connection.tenant_id, path=request.url.path))
    return connection, body


@router.post(
    delivery_reports.TWILIO_STATUS_PATH.removeprefix("/v1"),
    status_code=200,
    response_class=Response,
    responses={404: {"description": "No SMS awaits a report under this token."}},
)
def receive_twilio_status(
    request: Request,
    authenticated: tuple[TwilioCall, bytes] = Depends(_twilio_call),
    db: Session = Depends(get_db),
) -> Response:
    """Twilio's status callback for one SMS (the module docstring)."""

    call, body = authenticated
    token = request.query_params.get(delivery_reports.TOKEN_QUERY_PARAMETER)
    if not delivery_reports.handle_twilio_report(db, call, body, client_address=_client_address(request), token=token):
        raise _not_found()
    return Response(status_code=200, headers=_NO_STORE)


@router.get(
    "/integrations/messaging/{connection_id}/meta-webhook",
    response_class=Response,
    responses={200: {"content": {"text/plain": {}}, "description": "Meta's challenge, echoed."}},
)
def answer_meta_subscription(connection_id: uuid.UUID, request: Request, db: Session = Depends(get_db)) -> Response:
    """Meta's subscription check: the challenge back, for the connection's
    own verify token only."""

    params = request.query_params
    challenge = delivery_reports.answer_meta_challenge(
        db,
        connection_id,
        mode=params.get("hub.mode"),
        verify_token=params.get("hub.verify_token"),
        challenge=params.get("hub.challenge"),
        client_address=_client_address(request),
    )
    if challenge is None:
        raise _not_found()
    return Response(content=challenge, media_type="text/plain", headers=_NO_STORE)


@router.post(
    "/integrations/messaging/{connection_id}/meta-webhook",
    status_code=200,
    response_class=Response,
    responses={404: {"description": "No connection verifies this signature."}},
)
def receive_meta_report(
    authenticated: tuple[IntegrationConnection, bytes] = Depends(_meta_call),
    db: Session = Depends(get_db),
) -> Response:
    """Meta's signed status reports for the connection's phone number."""

    connection, body = authenticated
    delivery_reports.handle_meta_report(db, connection, body)
    return Response(status_code=200, headers=_NO_STORE)
