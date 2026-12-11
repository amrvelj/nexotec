"""KAN-217 PR-8: an offer sent by SMS asks Twilio for reports on a URL of its
own, and Twilio's report reaches the delivery chip on the document list —
Sales sends, integration records and is reported to, the version list reads
it back. Fake Twilio only."""

from urllib.parse import parse_qs, urlencode, urlsplit

from sqlalchemy import select

from app.integration.models.mail import DeliveryStatus, MessageDelivery
from app.integration.services.delivery_reports import token_hash
from app.integration.settings import get_integration_settings
from tests.cross_context.test_kan217_send_route import _as, _messaging_connection, _send, provider, scene
from tests.integration.test_kan215_mail import app_registrations, fakes
from tests.integration.test_kan217_messaging_providers import _ACCOUNT_SID, _TWILIO_ACCEPTED

__all__ = ["app_registrations", "fakes", "provider", "scene"]  # pytest fixtures, used by name

_BASE = "https://dms.invented.example"


def _delivery(db) -> MessageDelivery:
    db.expire_all()
    (delivery,) = db.scalars(select(MessageDelivery)).all()
    return delivery


def test_without_a_public_api_address_an_sms_asks_for_no_reports(client, db_session, provider, scene, monkeypatch):
    monkeypatch.delenv("DMS_PUBLIC_API_BASE_URL", raising=False)
    get_integration_settings.cache_clear()
    dealer, author, _contact_id, document = scene
    _messaging_connection(db_session, "twilio", tenant_id=dealer)

    assert _send(client, author, document.id, channel="sms").status_code == 201

    (request,) = provider["twilio"].requests
    assert "StatusCallback" not in parse_qs(request.content.decode())
    assert _delivery(db_session).callback_token_hash is None


def test_an_sms_report_reaches_the_delivery_chip(client, db_session, provider, scene, monkeypatch):
    monkeypatch.setenv("DMS_PUBLIC_API_BASE_URL", _BASE)
    get_integration_settings.cache_clear()
    try:
        dealer, author, _contact_id, document = scene
        _messaging_connection(db_session, "twilio", tenant_id=dealer)

        assert _send(client, author, document.id, channel="sms").status_code == 201

        (request,) = provider["twilio"].requests
        (callback,) = parse_qs(request.content.decode())["StatusCallback"]
        parts = urlsplit(callback)
        assert f"{parts.scheme}://{parts.netloc}{parts.path}" == f"{_BASE}/v1/integrations/messaging/twilio-status"
        (token,) = parse_qs(parts.query)["token"]
        delivery = _delivery(db_session)
        # Only the hash is stored; the token is nowhere on the row.
        assert delivery.callback_token_hash == token_hash(token)
        assert token not in repr({c.key: getattr(delivery, c.key) for c in MessageDelivery.__table__.columns})

        report = client.post(
            f"{parts.path}?{parts.query}",
            content=urlencode(
                {"MessageSid": _TWILIO_ACCEPTED["sid"], "MessageStatus": "delivered", "AccountSid": _ACCOUNT_SID}
            ),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert report.status_code == 200, report.text

        assert _delivery(db_session).status == DeliveryStatus.DELIVERED
        (item,) = client.get(f"/v1/sales/offers/{document.owner_id}/documents", headers=_as(author)).json()["items"]
        assert item["lastDelivery"]["status"] == "delivered"
        assert item["lastDelivery"]["providerStatus"] == "delivered"
    finally:
        get_integration_settings.cache_clear()
