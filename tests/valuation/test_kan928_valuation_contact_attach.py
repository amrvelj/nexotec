"""KAN-928 PR-1 (WP-8 exit criterion clause 5) — «Kontakt zuordnen»: a
valuation made with no contact (a walk-in) gets its customer afterwards,
and «Offerte aus dieser Bewertung erstellen» then opens an offer with that
contact and the trade-in, nothing typed again.

Before, no route or service wrote `valuation.contact_id` after creation, so
a walk-in's valuation never reached a customer. On Postgres.
"""

import uuid
from decimal import Decimal

from sqlalchemy import select

from app.contact.models.contact import ContactLifecycleStatus
from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, create_access_token
from app.core.base import utcnow
from app.valuation.models.valuation import Valuation, ValuationSource
from app.valuation.schemas.valuation import ValuationCreate
from app.valuation.services.valuation import create_valuation
from tests.sales.test_sales_lifecycle_reservation import _contact
from tests.token_support import dealer_group_of
from tests.vin_support import unique_vin


def _token(tenant_id: uuid.UUID, *, roles=frozenset({AccessRole.SALES})) -> tuple[str, uuid.UUID]:
    user_id = uuid.uuid4()
    token = create_access_token(
        user_id=user_id, tenant_id=tenant_id, group_id=dealer_group_of(str(tenant_id)), roles=roles
    )
    return token, user_id


def _headers(token: str, **extra: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", **extra}


def _walk_in_valuation(db_session, tenant_id: uuid.UUID) -> Valuation:
    valuation = create_valuation(
        db_session,
        tenant_id=tenant_id,
        group_id=dealer_group_of(str(tenant_id)),
        data=ValuationCreate(
            vin=unique_vin(), vehicle_make="VW", vehicle_model="Golf", vehicle_trim="1.5 TSI Life",
            source=ValuationSource.MANUAL, final_offer=Decimal("12000.00"),
        ),
        actor_id=uuid.uuid4(),
    )
    assert valuation.contact_id is None
    return valuation


def _attach(client, token: str, valuation: dict | Valuation, contact_id: uuid.UUID):
    valuation_id = valuation["id"] if isinstance(valuation, dict) else valuation.id
    version = valuation["version"] if isinstance(valuation, dict) else valuation.version
    return client.post(
        f"/v1/valuations/{valuation_id}/contact",
        json={"contactId": str(contact_id)},
        headers=_headers(token, **{"If-Match": str(version)}),
    )


def test_a_walk_in_valuation_gets_its_contact_and_the_offer_from_it_carries_contact_and_trade_in(client, db_session):
    tenant_id = uuid.uuid4()
    token, user_id = _token(tenant_id)
    valuation = _walk_in_valuation(db_session, tenant_id)
    contact = _contact(db_session, dealer_group_of(str(tenant_id)))

    response = _attach(client, token, valuation, contact.id)

    assert response.status_code == 200, response.text
    attached = response.json()
    assert attached["contactId"] == str(contact.id)
    assert attached["contactLabel"] == "Didier Perrin"
    assert attached["version"] == valuation.version + 1
    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == valuation.id, AuditEvent.action == "valuation_contact_attached")
    ).one()
    assert audit.actor_id == user_id
    assert audit.before == {"contactId": None} and audit.after == {"contactId": str(contact.id)}

    # «Offerte aus dieser Bewertung erstellen» — the SPA's three calls
    # (useCreateOfferFromValuation), fed only from the valuation as read.
    read = client.get(f"/v1/valuations/{valuation.id}", headers=_headers(token)).json()
    offer = client.post("/v1/sales/offers", headers=_headers(token))
    assert offer.status_code == 201, offer.text
    offer = offer.json()
    offer = client.patch(
        f"/v1/sales/offers/{offer['id']}",
        json={"contactId": read["contactId"]},
        headers=_headers(token, **{"If-Match": str(offer["version"])}),
    )
    assert offer.status_code == 200, offer.text
    offer = offer.json()
    offer = client.post(
        f"/v1/sales/offers/{offer['id']}/trade-in/valuation",
        json={"valuationId": read["id"]},
        headers=_headers(token, **{"If-Match": str(offer["version"])}),
    )
    assert offer.status_code == 200, offer.text
    offer = offer.json()

    assert offer["contactId"] == str(contact.id)
    assert offer["tradeInValuationId"] == str(valuation.id)
    assert Decimal(offer["tradeInValue"]) == Decimal("12000.00")


def test_a_valuation_that_names_a_contact_keeps_it(client, db_session):
    """Whether a valuation may follow the car to another contact is Anto's
    open question on KAN-929 (Q1): until he rules, nothing moves one."""

    tenant_id = uuid.uuid4()
    token, _ = _token(tenant_id)
    group_id = dealer_group_of(str(tenant_id))
    valuation = _walk_in_valuation(db_session, tenant_id)
    first, second = _contact(db_session, group_id), _contact(db_session, group_id)
    attached = _attach(client, token, valuation, first.id).json()

    response = _attach(client, token, attached, second.id)

    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["reason"] == "valuation_has_contact"
    db_session.expire_all()
    assert db_session.get(Valuation, valuation.id).contact_id == first.id


def test_a_do_not_contact_contact_is_refused_as_on_the_offer(client, db_session):
    tenant_id = uuid.uuid4()
    token, _ = _token(tenant_id)
    valuation = _walk_in_valuation(db_session, tenant_id)
    contact = _contact(db_session, dealer_group_of(str(tenant_id)))
    contact.lifecycle_status = ContactLifecycleStatus.DO_NOT_CONTACT
    db_session.commit()

    response = _attach(client, token, valuation, contact.id)

    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["reason"] == "contact_do_not_contact"
    db_session.expire_all()
    stored = db_session.get(Valuation, valuation.id)
    assert stored.contact_id is None and stored.version == valuation.version


def test_a_merged_contact_is_refused_as_on_the_offer(client, db_session):
    tenant_id = uuid.uuid4()
    token, _ = _token(tenant_id)
    valuation = _walk_in_valuation(db_session, tenant_id)
    contact = _contact(db_session, dealer_group_of(str(tenant_id)))
    contact.lifecycle_status = ContactLifecycleStatus.MERGED
    db_session.commit()

    response = _attach(client, token, valuation, contact.id)

    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["reason"] == "contact_merged"
    db_session.expire_all()
    assert db_session.get(Valuation, valuation.id).contact_id is None


def test_another_groups_contact_is_404_and_another_betriebs_valuation_is_404(client, db_session):
    tenant_id = uuid.uuid4()
    token, _ = _token(tenant_id)
    valuation = _walk_in_valuation(db_session, tenant_id)
    foreign_contact = _contact(db_session, uuid.uuid4())

    assert _attach(client, token, valuation, foreign_contact.id).status_code == 404

    other_token, _ = _token(uuid.uuid4())
    own_contact = _contact(db_session, dealer_group_of(str(tenant_id)))
    assert _attach(client, other_token, valuation, own_contact.id).status_code == 404
    db_session.expire_all()
    assert db_session.get(Valuation, valuation.id).contact_id is None


def test_a_stale_version_is_refused_and_if_match_is_required(client, db_session):
    tenant_id = uuid.uuid4()
    token, _ = _token(tenant_id)
    valuation = _walk_in_valuation(db_session, tenant_id)
    contact = _contact(db_session, dealer_group_of(str(tenant_id)))
    path = f"/v1/valuations/{valuation.id}/contact"

    missing = client.post(path, json={"contactId": str(contact.id)}, headers=_headers(token))
    stale = client.post(
        path, json={"contactId": str(contact.id)}, headers=_headers(token, **{"If-Match": str(valuation.version + 5)})
    )

    assert missing.status_code == 400, missing.text
    assert stale.status_code == 409, stale.text
    db_session.expire_all()
    assert db_session.get(Valuation, valuation.id).contact_id is None


def test_a_technician_cannot_attach(client, db_session):
    """The «valuations» row: every role but the technician reads, sales and
    inventory write (KAN-869)."""

    tenant_id = uuid.uuid4()
    token, _ = _token(tenant_id, roles=frozenset({AccessRole.TECHNICIAN}))
    valuation = _walk_in_valuation(db_session, tenant_id)
    contact = _contact(db_session, dealer_group_of(str(tenant_id)))

    response = _attach(client, token, valuation, contact.id)

    assert response.status_code == 403, response.text  # the «valuations» read gate refuses the technician first
    db_session.expire_all()
    assert db_session.get(Valuation, valuation.id).contact_id is None


def test_a_used_valuation_is_refused(client, db_session):
    """A signed contract carries a used valuation; a contact set afterwards
    could differ from that contract's buyer, so none is set (the question
    whether it should take the buyer is Anto's, on KAN-928)."""

    tenant_id = uuid.uuid4()
    token, _ = _token(tenant_id)
    valuation = _walk_in_valuation(db_session, tenant_id)
    valuation.used_at = utcnow()
    db_session.commit()
    contact = _contact(db_session, dealer_group_of(str(tenant_id)))

    response = _attach(client, token, valuation, contact.id)

    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["reason"] == "valuation_used"
    db_session.expire_all()
    assert db_session.get(Valuation, valuation.id).contact_id is None
