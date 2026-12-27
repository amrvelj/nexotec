"""KAN-1546 (build slice 11, decision F-8, ruling 366; ADR-NEW-1546): the
message purpose «service» and Contacts' verdict for it — a reminder of a
service or the MFK, which is neither a document the contact asked for nor
free advertising.

- «kein Kontakt» gets none, a merged contact none.
- «keine Werbung» gets one only with a yes the caller holds that is younger
  than the mark (check 1252); without it the verdict says `contact_needs_yes`
  and hands back the day of the mark.
- everyone else needs a usable contact row, and none of D-17's three gates.

The two purposes from before keep their verdicts: the table below holds every
mark against every purpose, on every channel.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import update

import app.message_type_registry  # noqa: F401 — the composition root fills the registry
from app.contact.models.contact import Contact, ContactEmail, ContactLifecycleStatus, ContactPhone
from app.contact.public import message_recipient
from app.core.errors import ConflictError
from app.integration.public import check_deliverable, deliver_message
from app.platform.documents.services import message_types as registry
from app.platform.public import (
    MessageChannel,
    MessagePurpose,
    MessageType,
    MessageTypeKind,
    get_message_type,
    register_message_type,
)
from tests.contact.test_kan843_merge_carries_blocks import _customer

_TX, _SERVICE, _MKT = MessagePurpose.TRANSACTIONAL, MessagePurpose.SERVICE, MessagePurpose.MARKETING
_MARKED_AT = dt.datetime(2027, 1, 5, 8, 0, tzinfo=dt.UTC)
_BEFORE = dt.datetime(2026, 12, 1, 8, 0, tzinfo=dt.UTC)
_AFTER = dt.datetime(2027, 1, 6, 8, 0, tzinfo=dt.UTC)

_MARKS: dict[str, dict[str, object]] = {
    "no mark": {},
    "keine Werbung": {"no_advertising_at": _MARKED_AT},
    "kein Kontakt": {"lifecycle_status": ContactLifecycleStatus.DO_NOT_CONTACT},
    "both marks": {"lifecycle_status": ContactLifecycleStatus.DO_NOT_CONTACT, "no_advertising_at": _MARKED_AT},
    "merged": {"lifecycle_status": ContactLifecycleStatus.MERGED},
    "merged and keine Werbung": {"lifecycle_status": ContactLifecycleStatus.MERGED, "no_advertising_at": _MARKED_AT},
}

# (mark, purpose) → the refusal, None when the message may go. Every gate of D-17 is open.
_VERDICTS: dict[tuple[str, MessagePurpose], str | None] = {
    ("no mark", _TX): None,
    ("no mark", _SERVICE): None,
    ("no mark", _MKT): None,
    ("keine Werbung", _TX): None,
    ("keine Werbung", _SERVICE): "contact_needs_yes",
    ("keine Werbung", _MKT): "contact_no_advertising",
    ("kein Kontakt", _TX): None,
    ("kein Kontakt", _SERVICE): "contact_do_not_contact",
    ("kein Kontakt", _MKT): "contact_do_not_contact",
    ("both marks", _TX): None,
    ("both marks", _SERVICE): "contact_do_not_contact",
    ("both marks", _MKT): "contact_do_not_contact",
    ("merged", _TX): "contact_merged",
    ("merged", _SERVICE): "contact_merged",
    ("merged", _MKT): "contact_merged",
    ("merged and keine Werbung", _TX): "contact_merged",
    ("merged and keine Werbung", _SERVICE): "contact_merged",
    ("merged and keine Werbung", _MKT): "contact_merged",
}


def _contact(db, *, gates_open: bool = True, usable: bool = True, **mark) -> Contact:
    contact = _customer(db, uuid.uuid4(), "Hans")
    db.add(
        ContactPhone(
            group_id=contact.group_id, contact_id=contact.id, phone_type="mobile", phone_e164="+41791234567",
            phone_normalised="41791234567", is_primary=True,
        )
    )
    db.flush()
    db.execute(
        update(Contact).where(Contact.id == contact.id).values(marketing_consent=gates_open, newsletter=gates_open, **mark)
    )
    for channel in (ContactEmail, ContactPhone):
        db.execute(
            update(channel)
            .where(channel.contact_id == contact.id)
            .values(consent_granted=gates_open, consent_scope="marketing" if gates_open else None, do_not_use=not usable)
        )
    db.commit()
    db.expire_all()
    return contact


def _verdict(db, contact: Contact, purpose: MessagePurpose, channel=MessageChannel.EMAIL, **yes):
    return message_recipient(
        db, group_id=contact.group_id, contact_id=contact.id, channel=channel, purpose=purpose, **yes
    )


def test_the_table_holds_every_mark_and_every_purpose():
    assert set(_VERDICTS) == {(mark, purpose) for mark in _MARKS for purpose in MessagePurpose}


@pytest.mark.parametrize("channel", list(MessageChannel))
@pytest.mark.parametrize(("mark", "purpose"), list(_VERDICTS), ids=lambda value: getattr(value, "value", value))
def test_the_verdict_for_each_mark_and_each_purpose(db_session, mark, purpose, channel):
    verdict = _verdict(db_session, _contact(db_session, **_MARKS[mark]), purpose, channel)
    refusal = _VERDICTS[(mark, purpose)]
    assert (verdict.allowed, verdict.refusal) == (refusal is None, refusal)
    assert verdict.needs_yes is (refusal == "contact_needs_yes")
    # The mark's day comes with every verdict, so a caller never reads the contact for it.
    assert verdict.no_advertising_at == _MARKS[mark].get("no_advertising_at")
    assert verdict.address is not None


@pytest.mark.parametrize("mark", ["no mark", "keine Werbung"])
def test_a_service_message_needs_none_of_the_three_marketing_gates(db_session, mark):
    contact = _contact(db_session, gates_open=False, **_MARKS[mark])
    assert _verdict(db_session, contact, _SERVICE, yes_given_at=_AFTER).allowed
    assert not _verdict(db_session, contact, _MKT).allowed


@pytest.mark.parametrize("mark", ["no mark", "keine Werbung"])
@pytest.mark.parametrize("yes", [None, _AFTER])
def test_a_service_message_needs_a_usable_contact_row(db_session, mark, yes):
    contact = _contact(db_session, usable=False, **_MARKS[mark])
    verdict = _verdict(db_session, contact, _SERVICE, yes_given_at=yes)
    assert (verdict.allowed, verdict.refusal, verdict.address) == (False, "no_usable_contact", None)


@pytest.mark.parametrize(
    ("yes", "allowed"),
    [(None, False), (_BEFORE, False), (_MARKED_AT, False), (_MARKED_AT + dt.timedelta(microseconds=1), True), (_AFTER, True)],
    ids=["no yes", "older than the mark", "the same moment", "just after", "the day after"],
)
def test_only_a_yes_younger_than_the_mark_counts(db_session, yes, allowed):
    """Checks 1231 and 1252: ticked after his yes he gets it; a tick of
    01.12.2026 no longer counts once he is marked on 05.01.2027."""

    verdict = _verdict(db_session, _contact(db_session, **_MARKS["keine Werbung"]), _SERVICE, yes_given_at=yes)
    assert (verdict.allowed, verdict.refusal) == (allowed, None if allowed else "contact_needs_yes")
    assert verdict.no_advertising_at == _MARKED_AT


@pytest.mark.parametrize("mark", ["kein Kontakt", "both marks", "merged", "merged and keine Werbung"])
def test_a_yes_opens_neither_kein_kontakt_nor_a_merged_contact(db_session, mark):
    verdict = _verdict(db_session, _contact(db_session, **_MARKS[mark]), _SERVICE, yes_given_at=_AFTER)
    assert (verdict.allowed, verdict.refusal) == (False, _VERDICTS[(mark, _SERVICE)])


@pytest.mark.parametrize("mark", list(_MARKS))
@pytest.mark.parametrize("purpose", [_TX, _MKT])
def test_a_yes_to_service_messages_changes_no_other_purpose(db_session, mark, purpose):
    """A yes to reminders is no consent to marketing."""

    contact = _contact(db_session, **_MARKS[mark])
    assert _verdict(db_session, contact, purpose, yes_given_at=_AFTER) == _verdict(db_session, contact, purpose)


def test_another_group_gets_no_verdict(db_session):
    contact = _contact(db_session)
    assert (
        message_recipient(
            db_session, group_id=uuid.uuid4(), contact_id=contact.id, channel=MessageChannel.EMAIL, purpose=_SERVICE
        )
        is None
    )


# --- a service type, registered and delivered -------------------------------------------------


@pytest.fixture()
def reminder_type(monkeypatch) -> str:
    """A reminder of the purpose «service», as Aftersales will register its own (AS11-20)."""

    monkeypatch.setattr(registry, "_REGISTRY", dict(registry._REGISTRY))
    offer = get_message_type("offer")
    register_message_type(
        MessageType(
            code="service_reminder", module="aftersales", kind=MessageTypeKind.REMINDER, purpose=_SERVICE,
            applies_to=offer.applies_to, text_codes=dict(offer.text_codes),
        )
    )
    return "service_reminder"


def test_a_module_registers_a_type_of_the_purpose_service(reminder_type):
    registered = get_message_type(reminder_type)
    assert registered.purpose is _SERVICE and not registered.carries_document


def _deliver(db, contact: Contact, message_type: str, recipient):
    return deliver_message(
        db, tenant_id=uuid.uuid4(), author_user_id=None, message_type=message_type, document_id=None,
        recipient=recipient, text="Der Service Ihres Autos ist fällig.", subject="Fälligkeitserinnerung",
    )


def test_the_one_delivery_refuses_a_marked_contact_without_his_yes(db_session, reminder_type):
    contact = _contact(db_session, **_MARKS["keine Werbung"])
    with pytest.raises(ConflictError) as refused:
        _deliver(db_session, contact, reminder_type, _verdict(db_session, contact, _SERVICE, yes_given_at=_BEFORE))
    assert refused.value.details == {"reason": "recipient_refused", "refusal": "contact_needs_yes", "channel": "email"}


def test_the_one_delivery_lets_a_marked_contact_through_after_his_yes(db_session, reminder_type):
    contact = _contact(db_session, **_MARKS["keine Werbung"])
    channel = check_deliverable(
        db_session, tenant_id=uuid.uuid4(), message_type=reminder_type,
        recipient=_verdict(db_session, contact, _SERVICE, yes_given_at=_AFTER),
        text="Der Service Ihres Autos ist fällig.", whatsapp_template=None, link_url=None,
    )
    assert channel is MessageChannel.EMAIL


def test_a_transactional_verdict_never_carries_a_service_message(db_session, reminder_type):
    """The way round the yes: «transactional» lets a marked contact through."""

    contact = _contact(db_session, **_MARKS["keine Werbung"])
    with pytest.raises(ValueError, match="service"):
        _deliver(db_session, contact, reminder_type, _verdict(db_session, contact, _TX))
