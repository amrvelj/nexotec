"""KAN-945 — a valuation follows a contact merge.

Before, `contact.merged` had consumers in Sales, Stock, Aftersales and
platform, none in valuation: a valuation made for the duplicate kept the
duplicate's id, the survivor's Contact 360 did not show it, and «Offerte aus
dieser Bewertung erstellen» handed Sales a merged contact. On Postgres.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import select, update

from app.contact.models.contact import Contact
from app.contact.schemas.contact import ContactCreate, ContactEmailCreate
from app.contact.services import contact_common as contact_common_service
from app.contact.services import contact_merge as contact_merge_service
from app.contact.services.contact import create_contact
from app.core.audit_model import AuditEvent
from app.core.consumer import consume_once
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import StateCheck, find_rows_in_state
from app.valuation import reconciliation
from app.valuation.consumers import CONTACT_MERGED_CONSUMER, handle_contact_merged_message
from app.valuation.models.valuation import Valuation, ValuationSource
from app.valuation.schemas.valuation import ValuationCreate
from app.valuation.services.valuation import create_valuation
from app.worker import register_handlers
from tests.cross_context.test_consumer_redelivery_idempotency import _RecordingTransport
from tests.token_support import dealer_group_of
from tests.vin_support import unique_vin

_LONG_AGO = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)


def _contact(db, group_id: uuid.UUID, first: str, last: str) -> Contact:
    return create_contact(
        db, group_id=group_id,
        data=ContactCreate(contact_type="individual", language="de", first_name=first, last_name=last,
            emails=[ContactEmailCreate(email_type="personal", email_address=f"{uuid.uuid4().hex[:8]}@example.ch", is_primary=True)],
        ),
        actor_id=uuid.uuid4(), acting_dealership_id=None, dealership_id=uuid.uuid4(),
    )


def _valuation(db, tenant_id: uuid.UUID, contact_id: uuid.UUID) -> Valuation:
    return create_valuation(
        db,
        tenant_id=tenant_id,
        group_id=dealer_group_of(str(tenant_id)),
        data=ValuationCreate(
            vin=unique_vin(), vehicle_make="VW", vehicle_model="Golf", contact_id=contact_id,
            source=ValuationSource.MANUAL, final_offer=Decimal("12000.00"),
        ),
        actor_id=uuid.uuid4(),
    )


def _merge(db, *, duplicate_id, survivor_id, group_id) -> OutboxMessage:
    db.expire_all()
    loaded = contact_common_service.get_contact_or_404(db, group_id, duplicate_id)
    contact_merge_service.merge_contact(
        db, contact=loaded, duplicate_of_contact_id=survivor_id, actor_id=uuid.uuid4(), acting_dealership_id=None
    )
    return db.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == "contact.merged", OutboxMessage.aggregate_id == duplicate_id)
    ).one()


def _deliver(db, message) -> bool:
    return consume_once(db, message=message, consumer_name=CONTACT_MERGED_CONSUMER, handler=handle_contact_merged_message)


def _reload(db, valuation_id) -> Valuation:
    db.expire_all()
    return db.get(Valuation, valuation_id)


def _findings(db) -> dict[str, list]:
    return {
        check.label: found
        for check in reconciliation.CHECKS
        if isinstance(check, StateCheck) and (found := find_rows_in_state(db, check))
    }


def test_the_consumer_is_registered_on_contact_merged():
    transport = _RecordingTransport()
    register_handlers(transport)
    assert transport.registrations[CONTACT_MERGED_CONSUMER][0] == "contact.merged"


def test_a_merge_moves_the_duplicates_valuation_to_the_survivor_with_its_name(db_session):
    tenant_id = uuid.uuid4()
    group_id = dealer_group_of(str(tenant_id))
    duplicate = _contact(db_session, group_id, "Hans", "Muler")
    survivor = _contact(db_session, group_id, "Hans", "Müller")
    valuation = _valuation(db_session, tenant_id, duplicate.id)
    assert valuation.contact_label == "Hans Muler"
    assert valuation.contact_label_refreshed_at is not None  # set on create
    version = valuation.version

    message = _merge(db_session, duplicate_id=duplicate.id, survivor_id=survivor.id, group_id=group_id)
    assert _deliver(db_session, message) is True

    moved = _reload(db_session, valuation.id)
    assert moved.contact_id == survivor.id
    assert moved.contact_label == "Hans Müller"
    assert moved.contact_label_refreshed_at is not None
    assert moved.version == version + 1
    assert moved.final_offer == Decimal("12000.00")  # figures untouched
    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == valuation.id, AuditEvent.action == "valuation_contact_merged")
    ).one()
    assert audit.before == {"contactId": str(duplicate.id)} and audit.after == {"contactId": str(survivor.id)}


def test_a_redelivery_moves_nothing_twice(db_session):
    tenant_id = uuid.uuid4()
    group_id = dealer_group_of(str(tenant_id))
    duplicate = _contact(db_session, group_id, "Anna", "Keller")
    survivor = _contact(db_session, group_id, "Anna", "Kellér")
    valuation = _valuation(db_session, tenant_id, duplicate.id)

    message = _merge(db_session, duplicate_id=duplicate.id, survivor_id=survivor.id, group_id=group_id)
    assert _deliver(db_session, message) is True
    version = _reload(db_session, valuation.id).version
    assert _deliver(db_session, message) is False  # same eventId: skipped
    handle_contact_merged_message(db_session, message)  # the handler again by hand: nothing left to move
    db_session.commit()

    assert _reload(db_session, valuation.id).version == version
    assert len(db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == valuation.id, AuditEvent.action == "valuation_contact_merged")
    ).all()) == 1


def test_a_chain_delivered_out_of_order_lands_on_the_end_of_the_chain(db_session):
    tenant_id = uuid.uuid4()
    group_id = dealer_group_of(str(tenant_id))
    first = _contact(db_session, group_id, "Eva", "Erste")
    middle = _contact(db_session, group_id, "Eva", "Mitte")
    end = _contact(db_session, group_id, "Eva", "Ende")
    valuation = _valuation(db_session, tenant_id, first.id)

    first_into_middle = _merge(db_session, duplicate_id=first.id, survivor_id=middle.id, group_id=group_id)
    middle_into_end = _merge(db_session, duplicate_id=middle.id, survivor_id=end.id, group_id=group_id)
    assert _deliver(db_session, middle_into_end) is True
    assert _deliver(db_session, first_into_middle) is True

    moved = _reload(db_session, valuation.id)
    assert moved.contact_id == end.id
    assert moved.contact_label == "Eva Ende"


def test_reconciliation_reports_a_valuation_still_naming_a_merged_contact(db_session):
    tenant_id = uuid.uuid4()
    group_id = dealer_group_of(str(tenant_id))
    duplicate = _contact(db_session, group_id, "Urs", "Alt")
    survivor = _contact(db_session, group_id, "Urs", "Neu")
    valuation = _valuation(db_session, tenant_id, duplicate.id)
    message = _merge(db_session, duplicate_id=duplicate.id, survivor_id=survivor.id, group_id=group_id)
    label = "valuation.contact_id names a merged contact"

    # Within outbox lag: not a finding.
    assert label not in _findings(db_session)
    # The delivery never ran and the merge is old: reported.
    db_session.execute(update(Contact).where(Contact.id == duplicate.id).values(updated_at=_LONG_AGO))
    db_session.commit()
    assert _findings(db_session)[label] == [(valuation.id, valuation.id)]

    assert _deliver(db_session, message) is True
    assert label not in _findings(db_session)


def test_kontakt_zuordnen_stamps_when_the_label_was_read(db_session):
    from app.valuation.services.valuation import attach_contact

    tenant_id = uuid.uuid4()
    group_id = dealer_group_of(str(tenant_id))
    walk_in = create_valuation(
        db_session, tenant_id=tenant_id, group_id=group_id,
        data=ValuationCreate(
            vin=unique_vin(), vehicle_make="VW", vehicle_model="Golf",
            source=ValuationSource.MANUAL, final_offer=Decimal("8000.00"),
        ),
        actor_id=uuid.uuid4(),
    )
    assert walk_in.contact_label_refreshed_at is None  # no contact, no label read
    contact = _contact(db_session, group_id, "Lea", "Frei")

    attached = attach_contact(db_session, valuation=walk_in, group_id=group_id, contact_id=contact.id, actor_id=None)

    assert attached.contact_label == "Lea Frei"
    assert attached.contact_label_refreshed_at is not None
