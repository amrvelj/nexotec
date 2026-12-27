"""KAN-217 PR-8: the providers' delivery reports (Anto, 2026-12-11: Q1 option
2 — «Gelesen» on WhatsApp; Q2 option 1 — the Meta App Secret, the webhook URL
and the verify token on the Connect dialog).

Twilio's per-SMS callback with its one-time token (only the hash stored),
Meta's per-connection webhook with its GET challenge and its signed POSTs
(checked before the body is read), the forward-only rule, idempotent
redelivery, one call-log row per call without a number or a text, the
connection card's setup and the status page's note. Invented values only;
nothing real is called."""

import hashlib
import hmac
import json
import logging
import secrets
import uuid
from urllib.parse import urlencode

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.auth import create_access_token
from app.core.base import utcnow
from app.core.idempotency_model import IdempotencyRecord
from app.integration.models.call_log import CallStatus, IntegrationCallLog
from app.integration.models.mail import DeliveryChannel, DeliveryStatus, MessageDelivery
from app.integration.models.secret_ref import IntegrationSecretRef, SecretSlot
from app.integration.services import delivery_reports, secrets_backend
from app.integration.services.delivery_reports import next_status
from app.integration.services.status import IntegrationStatusProvider
from app.integration.services.webhook_guard import GUARD
from app.integration.settings import get_integration_settings
from tests.integration.test_kan217_messaging_providers import _ACCOUNT_SID, _PHONE_NUMBER_ID, _connection, _provider
from tests.token_support import dealer_group_of

_APP_SECRET = "invented-app-secret-kan217-pr8"
_RECIPIENT = "+41790000218"
_TEXT = "Ihre Offerte O-2026/000218 liegt bereit"
_SID = "SM" + "0" * 31 + "8"
_WAMID = "wamid.invented-kan217-pr8"
_BASE = "https://dms.invented.example"
_TWILIO_PATH = "/v1/integrations/messaging/twilio-status"


@pytest.fixture(autouse=True)
def _fresh_webhook_guard():
    # KAN-1137: the refusal bounds and the kept App Secret live in process memory.
    GUARD.reset()
    yield
    GUARD.reset()


@pytest.fixture
def public_api(monkeypatch):
    """This deployment's public API address (`DMS_PUBLIC_API_BASE_URL`)."""

    monkeypatch.setenv("DMS_PUBLIC_API_BASE_URL", _BASE + "/")
    get_integration_settings.cache_clear()
    yield _BASE
    monkeypatch.delenv("DMS_PUBLIC_API_BASE_URL")
    get_integration_settings.cache_clear()


@pytest.fixture
def no_public_api(monkeypatch):
    monkeypatch.delenv("DMS_PUBLIC_API_BASE_URL", raising=False)
    get_integration_settings.cache_clear()
    yield
    get_integration_settings.cache_clear()


@pytest.fixture
def app_secret(monkeypatch):
    def resolve(*, connection_id, slot):
        assert slot == "app_secret"
        return _APP_SECRET

    monkeypatch.setattr(secrets_backend, "resolve_secret", resolve)


def _delivery(db, connection, *, channel, provider_message_id, status=DeliveryStatus.SENT, token=None):
    delivery = MessageDelivery(
        tenant_id=connection.tenant_id, channel=channel, connection_id=connection.id, recipients=[_RECIPIENT],
        body_text=_TEXT, document_type="offer", document_id=uuid.uuid4(), author_user_id=uuid.uuid4(),
        status=status, provider_message_id=provider_message_id, provider_status="accepted", sent_at=utcnow(),
        callback_token_hash=delivery_reports.token_hash(token) if token else None,
    )
    db.add(delivery)
    db.commit()
    return delivery


def _reload(db, delivery) -> MessageDelivery:
    db.expire_all()
    return db.get(MessageDelivery, delivery.id)


def _calls(db, connection):
    db.expire_all()
    return db.scalars(
        select(IntegrationCallLog)
        .where(IntegrationCallLog.connection_id == connection.id)
        .order_by(IntegrationCallLog.created_at, IntegrationCallLog.id)
    ).all()


def _token() -> str:
    return secrets.token_urlsafe(32)


# -- Twilio ------------------------------------------------------------------------


def _twilio(client, token, *, status="delivered", sid=_SID, error_code=None, headers=None, **extra):
    form = {"MessageSid": sid, "MessageStatus": status, "AccountSid": _ACCOUNT_SID, "To": _RECIPIENT, **extra}
    if error_code is not None:
        form["ErrorCode"] = error_code
    return client.post(
        f"{_TWILIO_PATH}?{urlencode({'token': token})}",
        content=urlencode(form),
        headers={"Content-Type": "application/x-www-form-urlencoded", **(headers or {})},
    )


def test_a_delivered_report_with_its_token_moves_the_sms_to_delivered_and_uses_the_token_up(client, db_session):
    connection = _connection(db_session, "twilio")
    token = _token()
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.SMS, provider_message_id=_SID, token=token)

    response = _twilio(client, token)

    assert response.status_code == 200, response.text
    row = _reload(db_session, delivery)
    assert row.status == DeliveryStatus.DELIVERED and row.provider_status == "delivered"
    assert row.status_updated_at is not None
    assert row.callback_token_hash is None  # used up
    (call,) = _calls(db_session, connection)
    assert (call.capability, call.purpose, call.status, call.http_status) == (
        "status_callback", "delivery_report", CallStatus.SUCCESS, 200
    )
    assert call.cost_units is None  # a report is not a billed request

    again = _twilio(client, token)
    assert again.status_code == 404
    assert len(_calls(db_session, connection)) == 1


def test_a_wrong_token_is_a_404_and_changes_nothing(client, db_session):
    connection = _connection(db_session, "twilio")
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.SMS, provider_message_id=_SID, token=_token())

    for token in (_token(), "", "not-a-token"):
        response = _twilio(client, token)
        assert response.status_code == 404
        assert response.json()["error"] == {"code": "not_found", "message": "Not found.", "details": None}

    row = _reload(db_session, delivery)
    assert row.status == DeliveryStatus.SENT and row.callback_token_hash is not None
    assert _calls(db_session, connection) == []


def test_a_report_naming_another_message_with_a_valid_token_is_a_404_and_changes_nothing(client, db_session):
    connection = _connection(db_session, "twilio")
    token = _token()
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.SMS, provider_message_id=_SID, token=token)

    assert _twilio(client, token, sid="SM" + "1" * 32).status_code == 404
    assert _twilio(client, token, AccountSid="AC" + "9" * 32).status_code == 404

    row = _reload(db_session, delivery)
    assert row.status == DeliveryStatus.SENT and row.callback_token_hash is not None
    assert [call.http_status for call in _calls(db_session, connection)] == [404, 404]


def test_undelivered_keeps_only_the_providers_code_and_a_later_delivered_is_ignored(client, db_session):
    connection = _connection(db_session, "twilio")
    token = _token()
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.SMS, provider_message_id=_SID, token=token)

    assert _twilio(client, token, status="sent").status_code == 200
    assert _reload(db_session, delivery).status == DeliveryStatus.SENT
    assert _twilio(client, token, status="undelivered", error_code="30003").status_code == 200

    row = _reload(db_session, delivery)
    assert row.status == DeliveryStatus.UNDELIVERED and row.provider_status == "undelivered"
    assert row.failure_code is None and row.callback_token_hash is None
    assert [call.provider_error for call in _calls(db_session, connection)] == [None, "30003"]
    assert _twilio(client, token, status="delivered").status_code == 404
    assert _reload(db_session, delivery).status == DeliveryStatus.UNDELIVERED


def test_an_sms_is_never_read(client, db_session):
    connection = _connection(db_session, "twilio")
    token = _token()
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.SMS, provider_message_id=_SID, token=token)

    assert _twilio(client, token, status="read").status_code == 200

    assert _reload(db_session, delivery).status == DeliveryStatus.SENT


def test_the_twilio_callback_honours_an_idempotency_key_kept_under_the_delivery_never_the_token(client, db_session):
    connection = _connection(db_session, "twilio")
    token = _token()
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.SMS, provider_message_id=_SID, token=token)
    key = {"Idempotency-Key": str(uuid.uuid4())}

    first = _twilio(client, token, status="sent", headers=key)
    replay = _twilio(client, token, status="sent", headers=key)

    assert first.status_code == replay.status_code == 200
    (record,) = db_session.scalars(select(IdempotencyRecord)).all()
    assert record.tenant_id == connection.tenant_id
    assert record.request_path == f"{_TWILIO_PATH}/{delivery.id}"
    assert token not in record.request_path
    assert len(_calls(db_session, connection)) == 1  # the replay did not run the handler


def test_a_report_above_the_size_limit_is_refused_before_anything_is_read(client, db_session):
    connection = _connection(db_session, "twilio")
    token = _token()
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.SMS, provider_message_id=_SID, token=token)

    response = _twilio(client, token, Padding="x" * (delivery_reports.MAX_REPORT_BYTES + 1))

    assert response.status_code == 422
    assert _reload(db_session, delivery).status == DeliveryStatus.SENT
    assert _calls(db_session, connection) == []


# -- Meta --------------------------------------------------------------------------


def _meta_connection(db, *, tenant_id=None, with_secret=True):
    connection = _connection(db, "meta_whatsapp", tenant_id=tenant_id)
    connection.webhook_verify_token = _token()
    if with_secret:
        db.add(IntegrationSecretRef(connection_id=connection.id, slot=SecretSlot.APP_SECRET, secret_ref="ref/app"))
    db.commit()
    return connection


def _statuses_body(*statuses, phone_number_id=_PHONE_NUMBER_ID) -> bytes:
    return json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "100000000000099",
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "messaging_product": "whatsapp",
                                "metadata": {"display_phone_number": "41440000000", "phone_number_id": phone_number_id},
                                "statuses": [
                                    {"id": wamid, "status": word, "timestamp": "1765450000", "recipient_id": _RECIPIENT[1:],
                                     **({"errors": [{"code": code, "title": f"{_RECIPIENT} {_TEXT}"}]} if code else {})}
                                    for wamid, word, code in statuses
                                ],
                            },
                        }
                    ],
                }
            ],
        }
    ).encode()


def _sign(body: bytes, secret: str = _APP_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _meta(client, connection_id, body: bytes, *, signature: str | None = None, headers=None):
    return client.post(
        f"/v1/integrations/messaging/{connection_id}/meta-webhook",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": signature if signature is not None else _sign(body),
            **(headers or {}),
        },
    )


def _report(client, connection, *statuses):
    response = _meta(client, connection.id, _statuses_body(*((_WAMID, word, None) for word in statuses)))
    assert response.status_code == 200, response.text


def test_the_get_challenge_is_echoed_for_the_connections_own_verify_token_only(client, db_session):
    connection = _meta_connection(db_session)
    twilio = _connection(db_session, "twilio")

    def challenge(connection_id, token, mode="subscribe"):
        query = urlencode({"hub.mode": mode, "hub.verify_token": token, "hub.challenge": "1158201444"})
        return client.get(f"/v1/integrations/messaging/{connection_id}/meta-webhook?{query}")

    ok = challenge(connection.id, connection.webhook_verify_token)
    assert ok.status_code == 200 and ok.text == "1158201444"
    assert ok.headers["content-type"].startswith("text/plain")
    assert challenge(connection.id, _token()).status_code == 404
    assert challenge(connection.id, connection.webhook_verify_token, mode="unsubscribe").status_code == 404
    assert challenge(uuid.uuid4(), connection.webhook_verify_token).status_code == 404
    assert challenge(twilio.id, connection.webhook_verify_token).status_code == 404


def test_a_forged_signature_is_a_404_changes_nothing_and_is_noted_on_the_call_log(client, db_session, app_secret):
    connection = _meta_connection(db_session)
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.WHATSAPP, provider_message_id=_WAMID)
    body = _statuses_body((_WAMID, "read", None))

    for signature in (_sign(body, "another-secret"), "", "sha256=zz", _sign(body + b" ")):
        response = _meta(client, connection.id, body, signature=signature)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"

    assert _reload(db_session, delivery).status == DeliveryStatus.SENT
    calls = _calls(db_session, connection)
    assert [(c.capability, c.status, c.http_status) for c in calls] == [("webhook", CallStatus.ERROR, 404)] * 4
    # The App Secret was read once for the two well-formed signatures, and that read audited: it is
    # kept a few minutes per connection (KAN-1137).
    audited = db_session.scalars(select(AuditEvent).where(AuditEvent.action == "secret_resolved")).all()
    assert [(a.entity_id, a.reason) for a in audited] == [(connection.id, "slot=app_secret purpose=delivery_report")]


def test_without_an_app_secret_or_on_an_unknown_connection_every_report_is_the_same_404(client, db_session, app_secret):
    connection = _meta_connection(db_session, with_secret=False)
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.WHATSAPP, provider_message_id=_WAMID)
    body = _statuses_body((_WAMID, "delivered", None))

    assert _meta(client, connection.id, body).status_code == 404
    assert _meta(client, uuid.uuid4(), body).status_code == 404
    assert _reload(db_session, delivery).status == DeliveryStatus.SENT
    assert _calls(db_session, connection) == []


def test_whatsapp_moves_forward_to_delivered_then_read_and_never_back(client, db_session, app_secret):
    connection = _meta_connection(db_session)
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.WHATSAPP, provider_message_id=_WAMID)

    _report(client, connection, "sent")
    assert _reload(db_session, delivery).status == DeliveryStatus.SENT
    _report(client, connection, "delivered")
    assert _reload(db_session, delivery).status == DeliveryStatus.DELIVERED
    _report(client, connection, "read")
    row = _reload(db_session, delivery)
    assert row.status == DeliveryStatus.READ and row.provider_status == "read"
    read_at = row.status_updated_at

    # Late, repeated and failed reports after it change nothing.
    for word in ("delivered", "sent", "read", "failed"):
        _report(client, connection, word)
    row = _reload(db_session, delivery)
    assert (row.status, row.provider_status, row.status_updated_at) == (DeliveryStatus.READ, "read", read_at)
    assert len(_calls(db_session, connection)) == 7


def test_read_arriving_before_delivered_is_read(client, db_session, app_secret):
    connection = _meta_connection(db_session)
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.WHATSAPP, provider_message_id=_WAMID)

    _report(client, connection, "read")
    _report(client, connection, "delivered")

    assert _reload(db_session, delivery).status == DeliveryStatus.READ


def test_a_failed_whatsapp_message_is_undelivered_with_the_providers_code_only(client, db_session, app_secret):
    connection = _meta_connection(db_session)
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.WHATSAPP, provider_message_id=_WAMID)

    response = _meta(client, connection.id, _statuses_body((_WAMID, "failed", 131026)))

    assert response.status_code == 200
    row = _reload(db_session, delivery)
    assert row.status == DeliveryStatus.UNDELIVERED and row.provider_status == "failed"
    (call,) = _calls(db_session, connection)
    assert call.provider_error == "131026"
    _report(client, connection, "delivered")
    assert _reload(db_session, delivery).status == DeliveryStatus.UNDELIVERED


def test_a_failure_reported_after_delivery_is_ignored(client, db_session, app_secret):
    connection = _meta_connection(db_session)
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.WHATSAPP, provider_message_id=_WAMID)

    _report(client, connection, "delivered")
    _report(client, connection, "failed")

    assert _reload(db_session, delivery).status == DeliveryStatus.DELIVERED


def test_another_connections_wamid_is_never_touched(client, db_session, app_secret):
    ours = _meta_connection(db_session)
    theirs = _meta_connection(db_session)
    their_delivery = _delivery(db_session, theirs, channel=DeliveryChannel.WHATSAPP, provider_message_id=_WAMID)

    _report(client, ours, "read")

    assert _reload(db_session, their_delivery).status == DeliveryStatus.SENT


def test_a_change_for_another_phone_number_is_ignored(client, db_session, app_secret):
    connection = _meta_connection(db_session)
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.WHATSAPP, provider_message_id=_WAMID)

    body = _statuses_body((_WAMID, "delivered", None), phone_number_id="100000000000999")
    assert _meta(client, connection.id, body).status_code == 200

    assert _reload(db_session, delivery).status == DeliveryStatus.SENT


def test_a_failed_send_is_never_moved_by_a_report(client, db_session, app_secret):
    connection = _meta_connection(db_session)
    delivery = _delivery(
        db_session, connection, channel=DeliveryChannel.WHATSAPP, provider_message_id=_WAMID, status=DeliveryStatus.FAILED
    )

    _report(client, connection, "delivered")

    assert _reload(db_session, delivery).status == DeliveryStatus.FAILED


def test_the_meta_webhook_honours_an_idempotency_key(client, db_session, app_secret):
    connection = _meta_connection(db_session)
    _delivery(db_session, connection, channel=DeliveryChannel.WHATSAPP, provider_message_id=_WAMID)
    body = _statuses_body((_WAMID, "delivered", None))
    key = {"Idempotency-Key": str(uuid.uuid4())}

    assert _meta(client, connection.id, body, headers=key).status_code == 200
    assert _meta(client, connection.id, body, headers=key).status_code == 200

    (record,) = db_session.scalars(select(IdempotencyRecord)).all()
    assert record.tenant_id == connection.tenant_id
    # The replay ran no handler: one success row (and no second report).
    assert [c.http_status for c in _calls(db_session, connection)] == [200]


def test_no_number_text_token_or_secret_reaches_the_call_log_or_a_log_line(client, db_session, app_secret, caplog):
    caplog.set_level(logging.DEBUG)
    meta = _meta_connection(db_session)
    _delivery(db_session, meta, channel=DeliveryChannel.WHATSAPP, provider_message_id=_WAMID)
    twilio = _connection(db_session, "twilio")
    token = _token()
    _delivery(db_session, twilio, channel=DeliveryChannel.SMS, provider_message_id=_SID, token=token)

    _meta(client, meta.id, _statuses_body((_WAMID, "failed", 131026)))
    _meta(client, meta.id, _statuses_body((_WAMID, "read", None)), signature=_sign(b"forged"))
    _twilio(client, token, status="undelivered", error_code="30003")
    _twilio(client, _token())

    rows = [*_calls(db_session, meta), *_calls(db_session, twilio)]
    assert len(rows) == 3
    # `httpx` is the test's own client (the provider's side of the call), not the application.
    records = [record for record in caplog.records if not record.name.startswith("httpx")]
    assert any(record.name == "app.http" for record in records)
    for value in (_RECIPIENT, _RECIPIENT[1:], _TEXT, token, _APP_SECRET, meta.webhook_verify_token):
        for record in records:
            assert value not in record.getMessage()
            assert value not in repr(record.__dict__)
        for row in rows:
            assert value not in repr({c.key: getattr(row, c.key) for c in IntegrationCallLog.__table__.columns})


@pytest.mark.parametrize(
    ("current", "reported", "channel", "expected"),
    [
        (DeliveryStatus.SENT, DeliveryStatus.DELIVERED, DeliveryChannel.SMS, DeliveryStatus.DELIVERED),
        (DeliveryStatus.SENT, DeliveryStatus.READ, DeliveryChannel.SMS, None),
        (DeliveryStatus.SENT, DeliveryStatus.READ, DeliveryChannel.WHATSAPP, DeliveryStatus.READ),
        (DeliveryStatus.DELIVERED, DeliveryStatus.DELIVERED, DeliveryChannel.WHATSAPP, None),
        (DeliveryStatus.DELIVERED, DeliveryStatus.UNDELIVERED, DeliveryChannel.SMS, None),
        (DeliveryStatus.READ, DeliveryStatus.DELIVERED, DeliveryChannel.WHATSAPP, None),
        (DeliveryStatus.SENT, DeliveryStatus.UNDELIVERED, DeliveryChannel.WHATSAPP, DeliveryStatus.UNDELIVERED),
        (DeliveryStatus.UNDELIVERED, DeliveryStatus.DELIVERED, DeliveryChannel.SMS, None),
        (DeliveryStatus.FAILED, DeliveryStatus.DELIVERED, DeliveryChannel.SMS, None),
    ],
)
def test_status_only_moves_forward(current, reported, channel, expected):
    assert next_status(current, reported, channel) == expected


# -- the connection card and the status page ---------------------------------------


def _manager(tenant):
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant, group_id=dealer_group_of(str(tenant)), roles=frozenset(),
        is_dealer_manager=True,
    )
    return {"Authorization": f"Bearer {token}"}


def test_the_whatsapp_card_shows_the_webhook_url_and_verify_token_and_whether_the_app_secret_is_set(
    client, db_session, public_api
):
    tenant = uuid.uuid4()
    connection = _meta_connection(db_session, tenant_id=tenant, with_secret=False)

    body = client.get(f"/v1/integrations/connections/{connection.id}", headers=_manager(tenant)).json()

    assert body["deliveryReports"] == {
        "ready": False,
        "webhookUrl": f"{_BASE}/v1/integrations/messaging/{connection.id}/meta-webhook",
        "verifyToken": connection.webhook_verify_token,
        "appSecretSet": False,
    }
    db_session.add(IntegrationSecretRef(connection_id=connection.id, slot=SecretSlot.APP_SECRET, secret_ref="ref/a"))
    db_session.commit()
    body = client.get(f"/v1/integrations/connections/{connection.id}", headers=_manager(tenant)).json()
    assert body["deliveryReports"]["ready"] is True and body["deliveryReports"]["appSecretSet"] is True


def test_a_new_whatsapp_connection_gets_its_own_verify_token_and_takes_the_optional_app_secret(
    client, db_session, monkeypatch
):
    tenant = uuid.uuid4()
    twilio = _connection(db_session, "twilio", tenant_id=tenant)
    meta = _provider(db_session, "meta_whatsapp")
    meta.optional_secret_slots = ["app_secret"]  # as the migration seeds it
    db_session.commit()
    provider = meta.id
    monkeypatch.setattr(secrets_backend, "create_secret", lambda *, connection_id, slot, value: f"ref/{slot}")

    created = client.post(
        "/v1/integrations/connections",
        json={"providerId": str(provider), "displayName": "WhatsApp", "environment": "production",
              "config": {"phoneNumberId": _PHONE_NUMBER_ID}},
        headers=_manager(tenant),
    )
    assert created.status_code == 201, created.text
    verify_token = created.json()["deliveryReports"]["verifyToken"]
    assert verify_token and len(verify_token) == 43

    stored = client.put(
        f"/v1/integrations/connections/{created.json()['id']}/secrets/app_secret",
        json={"secretValue": _APP_SECRET}, headers=_manager(tenant),
    )
    assert stored.status_code in (200, 204), stored.text
    refused = client.put(
        f"/v1/integrations/connections/{twilio.id}/secrets/app_secret",
        json={"secretValue": _APP_SECRET}, headers=_manager(tenant),
    )
    assert refused.status_code == 422
    assert refused.json()["error"]["details"]["reason"] == "secret_slot_not_used_by_provider"


def _status_items(db, tenant):
    return {
        item.key: item
        for item in IntegrationStatusProvider().items(db, dealership_id=tenant, now=utcnow())
        if item.key.startswith("integration.delivery_reports.")
    }


def test_the_status_page_says_whatsapp_delivery_reports_are_not_set_up_until_the_app_secret_is(db_session, public_api):
    tenant = uuid.uuid4()
    connection = _meta_connection(db_session, tenant_id=tenant, with_secret=False)
    _connection(db_session, "twilio", tenant_id=tenant)

    (item,) = _status_items(db_session, tenant).values()
    assert item.key == f"integration.delivery_reports.{connection.id}"
    assert item.state.value == "warning" and item.link == "/administration/advanced/integrations"
    assert item.message_key == "statusPage.items.integration.deliveryReportsNotSetUp"

    db_session.add(IntegrationSecretRef(connection_id=connection.id, slot=SecretSlot.APP_SECRET, secret_ref="ref/a"))
    db_session.commit()
    assert _status_items(db_session, tenant) == {}


def test_without_a_public_api_address_no_report_can_arrive_and_the_status_page_says_so(
    client, db_session, no_public_api, monkeypatch
):
    tenant = uuid.uuid4()
    _meta_connection(db_session, tenant_id=tenant)
    _connection(db_session, "twilio", tenant_id=tenant)

    items = _status_items(db_session, tenant)
    assert {item.message_key for item in items.values()} == {"statusPage.items.integration.deliveryReportsUnavailable"}
    assert len(items) == 2 and all(item.link is None for item in items.values())
    assert delivery_reports.mint_sms_callback() is None


def test_the_providers_calls_are_authenticated_off_the_event_loop():
    """The review of 2026-12-11: the lookup and the App Secret's resolution are blocking I/O, so the
    authenticating dependencies are plain functions FastAPI runs in its threadpool; only the bounded
    body read is a coroutine."""

    import inspect

    from app.integration.api import messaging_webhooks

    assert inspect.iscoroutinefunction(messaging_webhooks._bounded_body)
    assert not inspect.iscoroutinefunction(messaging_webhooks._twilio_call)
    assert not inspect.iscoroutinefunction(messaging_webhooks._meta_call)
