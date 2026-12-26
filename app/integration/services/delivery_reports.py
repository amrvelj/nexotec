"""The providers' delivery reports (KAN-217 PR-8; D-A-41, FR-A-51) — what
moves a sent SMS or WhatsApp message to «Zugestellt», «Nicht zugestellt» or,
on WhatsApp only, «Gelesen» (Anto, 2026-12-11, Q1 option 2).

**How a report proves where it comes from** (the callback ADR of PR-8):

- **Twilio** signs its callbacks with the account's master Auth Token, which
  can do everything in the account; the Betrieb connected a least-privilege
  API key (PR-3) and Nexotec never asks for the Auth Token. Instead each SMS
  names its own `StatusCallback` URL carrying a random one-time token
  (`mint_sms_callback`, 256 bits). Only the token's SHA-256 is stored, on the
  delivery row. The token travels in the URL's query string, which no access
  log, span or error report keeps (KAN-829, `app/core/observability.py`). A
  call whose token matches no row — wrong, or used up — is 404 and changes
  nothing; so is one whose `MessageSid` (or `AccountSid`) is not that
  delivery's. The token is used up when a final report arrived (delivered,
  undelivered): the hash is cleared.
- **Meta** posts every status of the app's numbers to one webhook per app.
  Each `meta_whatsapp` connection has its own URL
  (`/v1/integrations/messaging/{connection id}/meta-webhook`), which the
  manager enters in the Meta app with the connection's verify token (Q2
  option 1). Meta's GET challenge is answered only for the right verify
  token. Each POST is checked with `X-Hub-Signature-256` (HMAC-SHA256 of the
  raw body with the App Secret, `messaging_providers.meta_webhook_signature_valid`)
  **before** the body is parsed; a status is matched to a delivery by
  `wamid` **within that connection only**, and a change naming another
  phone number id than the connection's is ignored. A connection without an
  App Secret, an unknown connection and a bad signature are the same 404:
  nothing confirms that a connection exists.

**What a report may change** (`next_status`): a status only moves forward —
sent → delivered → read; «read» only on WhatsApp; undelivered (Twilio's
`undelivered` and `failed`, Meta's `failed`) only from sent, so a failure
reported after delivery is ignored. An SMS whose send got no answer
(`unknown`, KAN-1547) kept its callback token but holds no MessageSid: the
first report naming the connection's account and a well-formed SID gives it
that SID, and any report settles it, «sent» included (ADR-458). A repeated or late report changes
nothing. A failed send (no provider id) is never touched. The provider's
own status word is kept in `provider_status`, its error **code** only on
the call-log row: never its text, never the recipient's number.

**What is written per call**: the delivery row (on a move), and one
`integration_call_log` row per call that names a connection — a refused one only within the
guard's per-connection bound, below — with operation
`status_callback` (Twilio) or `webhook` (Meta), the HTTP status Nexotec
answered, the provider's numeric error code; no number, no text, and no
`cost_units` (a report is not a billed request, so the usage view does not
count it). A call naming no connection (an unknown token) writes nothing.

**How much a refused call can cost** (KAN-1137, `services/webhook_guard.py`):
an address's refused calls are bounded per minute on one connection or
token, and over all of them except a target verified in this process (then
refused before any lookup), a connection's refused calls write at most a bounded number of
call-log rows per minute, and Meta's App Secret is kept a few minutes per
connection, so its resolution and audit row happen at most once in that time.
"""

import dataclasses
import datetime as dt
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
import uuid
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qs

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.integration.adapters.messaging_base import META_WHATSAPP, TWILIO
from app.integration.adapters.messaging_providers import (
    META_PHONE_NUMBER_ID_KEY,
    TWILIO_ACCOUNT_SID_KEY,
    meta_webhook_signature_valid,
)
from app.integration.models.call_log import CallStatus
from app.integration.models.connection import ConnectionScope, IntegrationConnection
from app.integration.models.mail import DeliveryChannel, DeliveryStatus, MessageDelivery
from app.integration.models.provider import IntegrationProvider
from app.integration.models.secret_ref import IntegrationSecretRef, SecretSlot
from app.integration.services.gateway import record_call
from app.integration.services.webhook_guard import GUARD
from app.integration.settings import public_api_base_url

logger = logging.getLogger(__name__)

TWILIO_STATUS_PATH = "/v1/integrations/messaging/twilio-status"
TOKEN_QUERY_PARAMETER = "token"
# A report is a few hundred bytes; Meta batches at most a few dozen statuses.
MAX_REPORT_BYTES = 64 * 1024
TWILIO_OPERATION = "status_callback"
META_OPERATION = "webhook"
PURPOSE = "delivery_report"

_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_VERIFY_TOKEN = re.compile(r"[A-Za-z0-9_-]{16,64}")
# Meta's challenge is a number; anything else is not echoed back.
_CHALLENGE = re.compile(r"[A-Za-z0-9_-]{1,128}")
_WORD = re.compile(r"[a-z_]{1,32}")

# The forward order; `undelivered` is final and only follows `sent` or
# `unknown`. `unknown` (the send got no answer, KAN-1547) stands below `sent`:
# a report that the provider has the message settles it (ADR-458).
_RANK = {DeliveryStatus.UNKNOWN: -1, DeliveryStatus.SENT: 0, DeliveryStatus.DELIVERED: 1, DeliveryStatus.READ: 2}
_FINAL_FOR_SMS = frozenset({DeliveryStatus.DELIVERED, DeliveryStatus.UNDELIVERED})

# What each provider's status word means here; every other word (queued,
# sending, accepted …) moves nothing. «sent» moves only an `unknown` delivery
# (the provider has it); on a sent one it changes nothing.
_TWILIO_STATUSES = {
    "sent": DeliveryStatus.SENT,
    "delivered": DeliveryStatus.DELIVERED,
    "undelivered": DeliveryStatus.UNDELIVERED,
    "failed": DeliveryStatus.UNDELIVERED,
}
_META_STATUSES = {
    "sent": DeliveryStatus.SENT,
    "delivered": DeliveryStatus.DELIVERED,
    "read": DeliveryStatus.READ,
    "failed": DeliveryStatus.UNDELIVERED,
}


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


@dataclasses.dataclass(frozen=True)
class SmsCallback:
    url: str
    token_hash: str


def mint_sms_callback() -> SmsCallback | None:
    """A fresh one-time callback for one SMS, or None when this deployment
    has no public API address (`DMS_PUBLIC_API_BASE_URL`): then the SMS asks
    for no reports and stays «Gesendet»."""

    base = public_api_base_url()
    if base is None:
        return None
    token = secrets.token_urlsafe(32)
    return SmsCallback(url=f"{base}{TWILIO_STATUS_PATH}?{TOKEN_QUERY_PARAMETER}={token}", token_hash=token_hash(token))


def meta_webhook_path(connection_id: uuid.UUID) -> str:
    return f"/v1/integrations/messaging/{connection_id}/meta-webhook"


def meta_webhook_url(connection_id: uuid.UUID) -> str | None:
    base = public_api_base_url()
    return f"{base}{meta_webhook_path(connection_id)}" if base is not None else None


def next_status(current: DeliveryStatus, reported: DeliveryStatus, channel: DeliveryChannel) -> DeliveryStatus | None:
    """The status a report moves a delivery to, or None when it moves nothing
    (module docstring: forward only, read on WhatsApp only)."""

    if reported == DeliveryStatus.READ and channel != DeliveryChannel.WHATSAPP:
        return None
    if current not in _RANK:  # failed, undelivered: final
        return None
    if reported == DeliveryStatus.UNDELIVERED:
        return reported if current in (DeliveryStatus.SENT, DeliveryStatus.UNKNOWN) else None
    if reported not in _RANK:
        return None
    return reported if _RANK[reported] > _RANK[current] else None


def _apply(delivery: MessageDelivery, word: str, reported: DeliveryStatus | None, now: dt.datetime) -> bool:
    if reported is None:
        return False
    moved = next_status(delivery.status, reported, delivery.channel)
    if moved is None:
        return False
    delivery.status = moved
    delivery.provider_status = word
    delivery.status_updated_at = now
    return True


def _numeric_code(value: object) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value.isdigit() and len(value) <= 12:
        return value
    return None


def _log_call(
    db: Session,
    connection: IntegrationConnection,
    *,
    operation: str,
    started: float,
    answered: int,
    provider_error: str | None = None,
) -> None:
    record_call(
        db,
        connection=connection,
        capability=operation,
        status=CallStatus.SUCCESS if answered < 400 else CallStatus.ERROR,
        duration_ms=int((time.monotonic() - started) * 1000),
        purpose=PURPOSE,
        http_status=answered,
        provider_error=provider_error,
    )


# -- Twilio ------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class TwilioCall:
    """An authenticated Twilio callback: the delivery its token names."""

    delivery_id: uuid.UUID
    tenant_id: uuid.UUID
    connection_id: uuid.UUID


def authenticate_twilio(db: Session, token: str | None, *, client_address: str) -> TwilioCall | None:
    """The delivery whose callback token this is, or None (the 404). An address that has
    used up its refused calls on this token (`webhook_guard`) is refused before the lookup."""

    target = _twilio_target(token)
    if GUARD.address_blocked(client_address, target):
        return None
    call = _twilio_call(db, token)
    if call is None:
        GUARD.note_refusal(client_address, target)
    else:
        GUARD.note_verified(target)
    return call


def _twilio_target(token: str | None) -> str:
    """What a Twilio callback names, for the refusal bounds: its token's digest, never the token."""

    return "twilio:" + (token_hash(token) if token else "none")


def _twilio_call(db: Session, token: str | None) -> TwilioCall | None:
    if not token or _TOKEN.fullmatch(token) is None:
        return None
    row = db.execute(
        select(MessageDelivery.id, MessageDelivery.tenant_id, MessageDelivery.connection_id).where(
            MessageDelivery.callback_token_hash == token_hash(token),
            MessageDelivery.channel == DeliveryChannel.SMS,
        )
    ).first()
    if row is None or row.connection_id is None:
        return None
    return TwilioCall(delivery_id=row.id, tenant_id=row.tenant_id, connection_id=row.connection_id)


def _form(body: bytes) -> Mapping[str, str]:
    try:
        parsed = parse_qs(body.decode("utf-8"), keep_blank_values=True, max_num_fields=64)
    except (UnicodeDecodeError, ValueError):
        return {}
    return {key: values[0] for key, values in parsed.items() if values}


_TWILIO_MESSAGE_SID = re.compile(r"(SM|MM)[0-9a-f]{32}")


def _adopts_message_sid(delivery: MessageDelivery, form: Mapping[str, str], account_sid: object) -> bool:
    """An `unknown` SMS without a MessageSid takes the report's own, when the
    report names the connection's account (required here, not optional) and a
    well-formed message SID."""

    return (
        delivery.status == DeliveryStatus.UNKNOWN
        and delivery.provider_message_id is None
        and isinstance(account_sid, str)
        and form.get("AccountSid") == account_sid
        and _TWILIO_MESSAGE_SID.fullmatch(form.get("MessageSid", "")) is not None
    )


def handle_twilio_report(
    db: Session, call: TwilioCall, body: bytes, *, client_address: str, token: str | None
) -> bool:
    """Applies one Twilio status callback to its delivery. False (the 404,
    nothing changed) when the report names another message or account, or
    the token was used up meanwhile."""

    started = time.monotonic()
    connection = db.get(IntegrationConnection, call.connection_id)
    delivery = db.scalar(
        select(MessageDelivery).where(MessageDelivery.id == call.delivery_id).with_for_update()
    )
    if connection is None or delivery is None or delivery.callback_token_hash is None:
        db.rollback()
        GUARD.note_refusal(client_address, _twilio_target(token))
        return False
    form = _form(body)
    account_sid = (connection.config or {}).get(TWILIO_ACCOUNT_SID_KEY)
    message_sid = form.get("MessageSid")
    if _adopts_message_sid(delivery, form, account_sid):
        # KAN-1547 (ADR-458): the send got no answer, so the delivery holds no
        # MessageSid; the one-time token named this delivery and the account
        # is the connection's, so Twilio's report names the message it took.
        delivery.provider_message_id = message_sid
    if message_sid is None or message_sid != delivery.provider_message_id or (
        "AccountSid" in form and form["AccountSid"] != account_sid
    ):
        db.rollback()
        if GUARD.note_refusal(client_address, _twilio_target(token), connection.id):
            _log_call(db, connection, operation=TWILIO_OPERATION, started=started, answered=404)
        return False
    word = form.get("MessageStatus", "")
    word = word if _WORD.fullmatch(word) else ""
    moved = _apply(delivery, word, _TWILIO_STATUSES.get(word), utcnow())
    if delivery.status in _FINAL_FOR_SMS or delivery.status == DeliveryStatus.FAILED:
        # A final report arrived: the token is used up.
        delivery.callback_token_hash = None
        GUARD.forget_verified(_twilio_target(token))
    db.commit()
    logger.info(
        "integration.delivery_report: twilio report on connection %s (%s)",
        connection.id,
        "moved" if moved else "unchanged",
        extra={"connectionId": str(connection.id), "deliveryId": str(delivery.id)},
    )
    _log_call(
        db, connection, operation=TWILIO_OPERATION, started=started, answered=200,
        provider_error=_numeric_code(form.get("ErrorCode")),
    )
    return True


# -- Meta --------------------------------------------------------------------------


def meta_connection(db: Session, connection_id: uuid.UUID) -> IntegrationConnection | None:
    """The Betrieb's `meta_whatsapp` connection with this id, or None."""

    return db.scalar(
        select(IntegrationConnection)
        .join(IntegrationProvider, IntegrationProvider.id == IntegrationConnection.provider_id)
        .where(
            IntegrationConnection.id == connection_id,
            IntegrationConnection.scope == ConnectionScope.TENANT,
            IntegrationProvider.provider_code == META_WHATSAPP,
        )
    )


def has_app_secret(db: Session, connection_id: uuid.UUID) -> bool:
    return (
        db.scalar(
            select(IntegrationSecretRef.id).where(
                IntegrationSecretRef.connection_id == connection_id,
                IntegrationSecretRef.slot == SecretSlot.APP_SECRET,
            )
        )
        is not None
    )


def answer_meta_challenge(
    db: Session,
    connection_id: uuid.UUID,
    *,
    mode: str | None,
    verify_token: str | None,
    challenge: str | None,
    client_address: str,
) -> str | None:
    """Meta's subscription check: the challenge to echo, or None (the 404). An address that
    has used up its refused calls on this connection (`webhook_guard`) is refused before the lookup."""

    target = f"meta:{connection_id}"
    if GUARD.address_blocked(client_address, target):
        return None
    answer = _meta_challenge(db, connection_id, mode=mode, verify_token=verify_token, challenge=challenge)
    if answer is None:
        GUARD.note_refusal(client_address, target)
    else:
        GUARD.note_verified(target)
    return answer


def _meta_challenge(
    db: Session, connection_id: uuid.UUID, *, mode: str | None, verify_token: str | None, challenge: str | None
) -> str | None:
    if mode != "subscribe" or not verify_token or not challenge or _CHALLENGE.fullmatch(challenge) is None:
        return None
    if _VERIFY_TOKEN.fullmatch(verify_token) is None:
        return None
    connection = meta_connection(db, connection_id)
    if connection is None or not connection.webhook_verify_token:
        return None
    if not hmac.compare_digest(connection.webhook_verify_token.encode(), verify_token.encode()):
        return None
    return challenge


def authenticate_meta(
    db: Session, connection_id: uuid.UUID, *, body: bytes, signature_header: str | None, client_address: str
) -> IntegrationConnection | None:
    """The connection whose App Secret signed `body`, or None (the 404). A
    refused signature on a known connection is noted on its call log, so a
    manager whose App Secret is wrong sees the refused calls — up to
    `webhook_guard`'s bound per connection; an address that has used up its
    refused calls on this connection is refused before the lookup (KAN-1137)."""

    target = f"meta:{connection_id}"
    if GUARD.address_blocked(client_address, target):
        return None
    started = time.monotonic()
    connection = meta_connection(db, connection_id)
    if connection is None or not has_app_secret(db, connection.id):
        GUARD.note_refusal(client_address, target)
        return None
    if not meta_webhook_signature_valid(db, connection, body=body, signature_header=signature_header):
        db.commit()  # the secret resolution's audit row, if the secret was read
        if GUARD.note_refusal(client_address, target, connection.id):
            _log_call(db, connection, operation=META_OPERATION, started=started, answered=404)
        return None
    db.commit()  # the secret resolution's audit row
    GUARD.note_verified(target)
    return connection


def _statuses(payload: Any, phone_number_id: object) -> list[dict[str, Any]]:
    """The status objects of a Meta webhook body, of this connection's phone
    number only. Messages, contacts and every other field are not read."""

    found: list[dict[str, Any]] = []
    if not isinstance(payload, dict):
        return found
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            if not isinstance(change, dict) or change.get("field") != "messages":
                continue
            value = change.get("value")
            if not isinstance(value, dict):
                continue
            metadata = value.get("metadata")
            if not isinstance(metadata, dict) or metadata.get("phone_number_id") != phone_number_id:
                continue
            for status in value.get("statuses") or []:
                if isinstance(status, dict):
                    found.append(status)
    return found


def handle_meta_report(db: Session, connection: IntegrationConnection, body: bytes) -> int:
    """Applies one verified Meta webhook call; the number of deliveries it
    moved. Unknown `wamid`s (another app's message, a message sent before
    Nexotec) are ignored."""

    started = time.monotonic()
    try:
        payload = json.loads(body)
    except ValueError:
        payload = None
    phone_number_id = (connection.config or {}).get(META_PHONE_NUMBER_ID_KEY)
    now = utcnow()
    moved = 0
    error_code: str | None = None
    for status in _statuses(payload, phone_number_id):
        wamid = status.get("id")
        word = status.get("status")
        if not isinstance(wamid, str) or not wamid or len(wamid) > 255 or not isinstance(word, str):
            continue
        errors = status.get("errors")
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            error_code = _numeric_code(errors[0].get("code")) or error_code
        delivery = db.scalar(
            select(MessageDelivery)
            .where(
                MessageDelivery.connection_id == connection.id,
                MessageDelivery.channel == DeliveryChannel.WHATSAPP,
                MessageDelivery.provider_message_id == wamid,
            )
            .with_for_update()
        )
        if delivery is None:
            continue
        word = word if _WORD.fullmatch(word) else ""
        if _apply(delivery, word, _META_STATUSES.get(word), now):
            moved += 1
    db.commit()
    logger.info(
        "integration.delivery_report: meta report on connection %s moved %d deliveries",
        connection.id,
        moved,
        extra={"connectionId": str(connection.id)},
    )
    _log_call(db, connection, operation=META_OPERATION, started=started, answered=200, provider_error=error_code)
    return moved


# -- the dealer's view -------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class DeliveryReportsSetup:
    """What the connection's card shows about delivery reports: `ready`,
    and for WhatsApp the webhook URL and verify token to copy into the Meta
    app (Q2 option 1). Never a secret: whether an App Secret is stored is a
    flag."""

    ready: bool
    webhook_url: str | None
    verify_token: str | None
    app_secret_set: bool


def setup_for(db: Session, connection: IntegrationConnection, provider_code: str) -> DeliveryReportsSetup | None:
    """None for a provider without delivery reports."""

    if connection.tenant_id is None:
        return None
    base = public_api_base_url()
    if provider_code == TWILIO:
        return DeliveryReportsSetup(ready=base is not None, webhook_url=None, verify_token=None, app_secret_set=False)
    if provider_code == META_WHATSAPP:
        secret_set = has_app_secret(db, connection.id)
        return DeliveryReportsSetup(
            ready=base is not None and secret_set and bool(connection.webhook_verify_token),
            webhook_url=meta_webhook_url(connection.id),
            verify_token=connection.webhook_verify_token,
            app_secret_set=secret_set,
        )
    return None
