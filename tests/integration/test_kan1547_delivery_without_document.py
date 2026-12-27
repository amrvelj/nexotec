"""KAN-1547 (AS11-19; ADR-422, ADR-458): Integration's one delivery takes a
message that has no document and no user as author («automatisch»), sends its
e-mail from the Betrieb's shared mailbox and its SMS on the Betrieb's own
provider (ruling 277), and records an outcome that can be unknown.

The delivery parts of build slice 11's checks 1233 and 1234: a message whose
delivery did not answer is `unknown` («Ausgang unbekannt») and is never sent
again by itself; Signora Bianchi, mobile only, gets her SMS in Italian where
the Betrieb has SMS, and without it the send is refused before anything is
written. Fake providers only (`tests/mail_fakes.py`, a Twilio `MockTransport`).
"""

import dataclasses
import uuid
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest
from sqlalchemy import func, select

from app.core.errors import ConflictError
from app.integration.adapters import messaging_providers
from app.integration.models.mail import (
    DeliveryChannel,
    DeliveryStatus,
    MessageDelivery,
    SendingIdentity,
    SendingIdentityKind,
)
from app.integration.public import deliver_message
from app.integration.services import delivery_reports, mail_link, resilience, secrets_backend
from app.integration.services.mail_sending import send_contact_mail
from app.integration.settings import get_integration_settings
from app.platform.public import MessageChannel, MessagePurpose
from tests.identapi_support import make_user
from tests.integration.test_kan215_mail import _connect_own_ms, app_registrations, betrieb, fakes
from tests.integration.test_kan217_messaging_providers import (
    _ACCOUNT_SID,
    _SECRET,
    _TWILIO_ACCEPTED,
    Recorder,
    _connection,
)

__all__ = ["app_registrations", "betrieb", "fakes"]  # the fixtures, used by name

_BIANCHI = "+41790001234"
_ITALIAN = "Gentile Signora Bianchi, il servizio della sua auto è in scadenza."


@dataclasses.dataclass(frozen=True)
class Verdict:
    """Contacts' verdict as `deliver_message` reads it (its `ConsentVerdict`)."""

    contact_id: uuid.UUID
    channel: MessageChannel
    address: str | None
    purpose: MessagePurpose = MessagePurpose.TRANSACTIONAL
    display_name: str = "Giulia Bianchi"
    allowed: bool = True
    refusal: str | None = None


def _shared_google_mailbox(db_session, dealership_id, providers) -> None:
    db_session.add(
        SendingIdentity(
            tenant_id=dealership_id,
            kind=SendingIdentityKind.BUSINESS_MAILBOX,
            provider_code=mail_link.MailProviderCode.GOOGLE_WORKSPACE,
            mailbox_address="info@garage-muster.ch",
            external_account_id="g-1547",
            provider_tenant="garage-muster.ch",
            connected_at=func.now(),
        )
    )
    db_session.commit()
    providers.google_delegated.add("info@garage-muster.ch")


def _email(db_session, dealership_id, *, author_user_id=None, document_id=None):
    return deliver_message(
        db_session,
        tenant_id=dealership_id,
        author_user_id=author_user_id,
        message_type="offer",
        document_id=document_id,
        recipient=Verdict(contact_id=uuid.uuid4(), channel=MessageChannel.EMAIL, address="kunde@example.test"),
        text="Guten Tag, der Service Ihres Autos ist fällig.",
        subject="Fälligkeitserinnerung",
    )


def _deliveries(db_session) -> list[MessageDelivery]:
    db_session.expire_all()
    return list(db_session.scalars(select(MessageDelivery).order_by(MessageDelivery.created_at)))


# -- e-mail ---------------------------------------------------------------------------


def test_an_automatic_email_without_a_document_leaves_from_the_shared_mailbox(
    db_session, fakes, app_registrations, betrieb
):
    providers, _ = fakes
    _shared_google_mailbox(db_session, betrieb.id, providers)

    record = _email(db_session, betrieb.id)

    assert (record.status, record.sender_address) == (DeliveryStatus.SENT, "info@garage-muster.ch")
    (delivery,) = _deliveries(db_session)
    assert delivery.author_user_id is None  # «automatisch»
    assert delivery.document_id is None and delivery.identity_kind == SendingIdentityKind.BUSINESS_MAILBOX
    assert len(providers.sent) == 1


def test_a_person_sending_a_message_without_a_document_sends_from_the_shared_mailbox_not_their_own(
    client, db_session, fakes, app_registrations, betrieb
):
    providers, _ = fakes
    anna = make_user(db_session, tenant_id=betrieb.id, email="anna@garage-muster.ch")
    _connect_own_ms(client, providers, anna)
    _shared_google_mailbox(db_session, betrieb.id, providers)

    without_document = _email(db_session, betrieb.id, author_user_id=anna.id)
    assert without_document.sender_address == "info@garage-muster.ch"
    # A document still leaves from the author's own mailbox, as before.
    with_document = _email(db_session, betrieb.id, author_user_id=anna.id, document_id=uuid.uuid4())
    assert with_document.sender_address == "anna@garage-muster.ch"
    assert [d.author_user_id for d in _deliveries(db_session)] == [anna.id, anna.id]


def test_without_a_shared_mailbox_the_send_is_refused_by_that_name_and_writes_nothing(
    client, db_session, fakes, app_registrations, betrieb
):
    providers, _ = fakes
    anna = make_user(db_session, tenant_id=betrieb.id, email="anna@garage-muster.ch")
    _connect_own_ms(client, providers, anna)

    for author in (None, anna.id):
        with pytest.raises(ConflictError) as caught:
            _email(db_session, betrieb.id, author_user_id=author)
        assert caught.value.details["reason"] == "no_business_mailbox_connected"
        assert caught.value.details["businessMailboxScreen"] == "/administration/advanced/mail"
    assert _deliveries(db_session) == [] and providers.sent == []


def test_an_email_whose_send_gets_no_answer_is_unknown(
    db_session, fakes, app_registrations, betrieb
):
    providers, _ = fakes
    _shared_google_mailbox(db_session, betrieb.id, providers)
    providers.raise_on_send = httpx.ReadTimeout("no answer")

    record = _email(db_session, betrieb.id)

    assert (record.status, record.failure_code) == (DeliveryStatus.UNKNOWN, "provider_no_answer")
    (delivery,) = _deliveries(db_session)
    assert delivery.status == DeliveryStatus.UNKNOWN
    resilience._CIRCUITS.clear()


def test_an_email_whose_connection_never_opened_failed_it_is_not_unknown(db_session, fakes, app_registrations, betrieb):
    providers, _ = fakes
    _shared_google_mailbox(db_session, betrieb.id, providers)
    providers.raise_on_send = httpx.ConnectTimeout("never connected")

    record = _email(db_session, betrieb.id)

    assert record.status == DeliveryStatus.FAILED and record.failure_code == "provider_unavailable"
    resilience._CIRCUITS.clear()


def test_a_direct_mail_without_an_author_has_no_own_mailbox_to_try(db_session, fakes, app_registrations, betrieb):
    providers, _ = fakes
    _shared_google_mailbox(db_session, betrieb.id, providers)
    record = send_contact_mail(
        db_session,
        dealership_id=betrieb.id,
        author_user_id=None,
        document_type="offer",
        document_id=None,
        to=["kunde@example.test"],
        subject="S",
        body_text="B",
    )
    assert record.sender_address == "info@garage-muster.ch"


# -- SMS ------------------------------------------------------------------------------


@pytest.fixture
def twilio(monkeypatch):
    holder: dict[str, Recorder] = {"recorder": Recorder(body=_TWILIO_ACCEPTED, status=201)}
    monkeypatch.setattr(
        messaging_providers, "http_transport", lambda: httpx.MockTransport(lambda r: holder["recorder"](r))
    )
    monkeypatch.setattr(secrets_backend, "resolve_secret", lambda *, connection_id, slot: _SECRET)
    monkeypatch.setenv("DMS_PUBLIC_API_BASE_URL", "https://api.nexotec.test/")
    get_integration_settings.cache_clear()
    yield holder
    get_integration_settings.cache_clear()
    resilience._CIRCUITS.clear()


def _sms(db_session, dealership_id):
    return deliver_message(
        db_session,
        tenant_id=dealership_id,
        author_user_id=None,
        message_type="offer",
        document_id=None,
        recipient=Verdict(contact_id=uuid.uuid4(), channel=MessageChannel.SMS, address=_BIANCHI),
        text=_ITALIAN,
    )


def test_signora_bianchi_gets_her_sms_in_italian_with_no_document_and_no_author(db_session, twilio, betrieb):
    _connection(db_session, "twilio", tenant_id=betrieb.id)

    record = _sms(db_session, betrieb.id)

    assert record.status == DeliveryStatus.SENT and record.channel == DeliveryChannel.SMS
    (request,) = twilio["recorder"].requests
    assert "Body=Gentile+Signora+Bianchi" in request.content.decode()
    (delivery,) = _deliveries(db_session)
    assert (delivery.author_user_id, delivery.document_id, delivery.body_text) == (None, None, _ITALIAN)
    assert delivery.callback_token_hash is not None


def test_without_sms_at_the_betrieb_the_send_is_refused_before_anything_is_written(db_session, twilio, betrieb):
    with pytest.raises(ConflictError) as caught:
        _sms(db_session, betrieb.id)
    assert caught.value.details["reason"] == "messaging_not_connected"
    assert _deliveries(db_session) == [] and twilio["recorder"].requests == []


def test_an_sms_whose_send_gets_no_answer_is_unknown_sent_once_and_keeps_its_report(db_session, twilio, betrieb):
    _connection(db_session, "twilio", tenant_id=betrieb.id)
    twilio["recorder"] = Recorder(raise_exc=httpx.ReadTimeout("no answer"))

    record = _sms(db_session, betrieb.id)

    assert (record.status, record.failure_code) == (DeliveryStatus.UNKNOWN, "provider_no_answer")
    assert len(twilio["recorder"].requests) == 1  # never sent again by itself
    (delivery,) = _deliveries(db_session)
    # Twilio may have it: its report can still arrive and settle the delivery.
    assert delivery.status == DeliveryStatus.UNKNOWN and delivery.callback_token_hash is not None


def test_an_sms_whose_connection_never_opened_failed_and_asks_for_no_report(db_session, twilio, betrieb):
    _connection(db_session, "twilio", tenant_id=betrieb.id)
    twilio["recorder"] = Recorder(raise_exc=httpx.ConnectTimeout("never connected"))

    record = _sms(db_session, betrieb.id)

    assert record.status == DeliveryStatus.FAILED and record.failure_code == "provider_unavailable"
    (delivery,) = _deliveries(db_session)
    assert delivery.callback_token_hash is None


@pytest.mark.parametrize(
    ("current", "reported", "moved"),
    [
        (DeliveryStatus.UNKNOWN, DeliveryStatus.SENT, DeliveryStatus.SENT),
        (DeliveryStatus.UNKNOWN, DeliveryStatus.DELIVERED, DeliveryStatus.DELIVERED),
        (DeliveryStatus.UNKNOWN, DeliveryStatus.UNDELIVERED, DeliveryStatus.UNDELIVERED),
        (DeliveryStatus.SENT, DeliveryStatus.SENT, None),
        (DeliveryStatus.DELIVERED, DeliveryStatus.SENT, None),
        (DeliveryStatus.FAILED, DeliveryStatus.DELIVERED, None),
    ],
)
def test_a_report_settles_an_unknown_delivery_and_still_moves_nothing_back(current, reported, moved):
    assert delivery_reports.next_status(current, reported, DeliveryChannel.SMS) == moved


# -- the report that settles an unknown SMS (review finding 1) -------------------------

_TWILIO_PATH = "/v1/integrations/messaging/twilio-status"
_TWILIO_SID = "SM" + "a" * 31 + "7"


def _unknown_sms_and_its_callback(db_session, twilio, betrieb) -> tuple[MessageDelivery, str]:
    _connection(db_session, "twilio", tenant_id=betrieb.id)
    twilio["recorder"] = Recorder(raise_exc=httpx.ReadTimeout("no answer"))
    _sms(db_session, betrieb.id)
    (request,) = twilio["recorder"].requests
    callback = parse_qs(request.content.decode())["StatusCallback"][0]
    (delivery,) = _deliveries(db_session)
    return delivery, parse_qs(urlsplit(callback).query)["token"][0]


def _report(client, token, *, status, sid: str | None = _TWILIO_SID, account=_ACCOUNT_SID):
    form = {"MessageStatus": status, "To": _BIANCHI}
    if sid is not None:
        form["MessageSid"] = sid
    if account is not None:
        form["AccountSid"] = account
    return client.post(
        f"{_TWILIO_PATH}?{urlencode({'token': token})}",
        content=urlencode(form),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )


def test_twilios_report_settles_an_unknown_sms_and_names_its_message(client, db_session, twilio, betrieb):
    delivery, token = _unknown_sms_and_its_callback(db_session, twilio, betrieb)
    assert delivery.status == DeliveryStatus.UNKNOWN and delivery.provider_message_id is None

    sent = _report(client, token, status="sent")
    assert sent.status_code == 200, sent.text
    (row,) = _deliveries(db_session)
    assert (row.status, row.provider_message_id) == (DeliveryStatus.SENT, _TWILIO_SID)

    # From now on the message is the one Twilio named: another SID is refused.
    assert _report(client, token, status="delivered", sid="SM" + "b" * 32).status_code == 404
    delivered = _report(client, token, status="delivered")
    assert delivered.status_code == 200
    (row,) = _deliveries(db_session)
    assert row.status == DeliveryStatus.DELIVERED and row.callback_token_hash is None


def test_an_unknown_sms_takes_no_message_from_a_report_without_the_account(client, db_session, twilio, betrieb):
    _, token = _unknown_sms_and_its_callback(db_session, twilio, betrieb)

    assert _report(client, token, status="delivered", account=None).status_code == 404
    assert _report(client, token, status="delivered", account="AC" + "9" * 32).status_code == 404
    assert _report(client, token, status="delivered", sid="not-a-sid").status_code == 404
    # A report naming no message at all, with or without the account (review finding A).
    assert _report(client, token, status="delivered", sid=None, account=None).status_code == 404
    assert _report(client, token, status="sent", sid=None).status_code == 404
    (row,) = _deliveries(db_session)
    assert (row.status, row.provider_message_id) == (DeliveryStatus.UNKNOWN, None)
