"""KAN-970 — a signing hands its trade-in valuation the buyer as it lives now.

`take_buyer_as_contact` wrote Sales' buyer id as it was given. A signing
that ran after `valuation.contact_merged` had consumed a merge of that buyer
left the valuation on the duplicate for good. It now takes valuation's
contact lock and stores the end of the buyer's merge chain, with that
contact's label. On Postgres (the lock is an advisory lock).
"""

import datetime as dt
import uuid
from decimal import Decimal

from app.valuation import public as valuation_public
from app.valuation.models.valuation import Valuation, ValuationSource
from app.valuation.schemas.valuation import ValuationCreate
from app.valuation.services.valuation import create_valuation
from tests.identity_support import create_dealership
from tests.token_support import dealer_group_of
from tests.valuation.test_kan945_valuation_follows_contact_merge import _contact, _deliver, _merge
from tests.vin_support import unique_vin


def _walk_in_valuation(db, tenant_id: uuid.UUID) -> Valuation:
    return create_valuation(
        db, tenant_id=tenant_id, group_id=dealer_group_of(tenant_id),
        data=ValuationCreate(vin=unique_vin(), vehicle_make="VW", vehicle_model="Golf",
                             source=ValuationSource.MANUAL, final_offer=Decimal("12000.00")),
        actor_id=uuid.uuid4(),
    )


def _sign(db, *, tenant_id, valuation_id, buyer_id, buyer_label):
    valuation_public.record_contract_carry_signed(
        db, tenant_id=tenant_id, valuation_id=valuation_id, contract_id=uuid.uuid4(),
        signed_at=dt.datetime.now(dt.UTC), contract_label="VK-2026-00001", actor_id=uuid.uuid4(),
        buyer_contact_id=buyer_id, buyer_contact_label=buyer_label,
    )


def test_a_buyer_merged_before_the_signing_hands_over_the_survivor(client, db_session):
    tenant_id = uuid.UUID(create_dealership(client))
    group_id = dealer_group_of(tenant_id)
    duplicate = _contact(db_session, group_id, "Hans", "Muler")
    survivor = _contact(db_session, group_id, "Hans", "Müller")
    valuation = _walk_in_valuation(db_session, tenant_id)
    # The merge is consumed first: no valuation named the duplicate then, so nothing moved.
    assert _deliver(db_session, _merge(db_session, duplicate_id=duplicate.id, survivor_id=survivor.id,
                                       group_id=group_id)) is True

    _sign(db_session, tenant_id=tenant_id, valuation_id=valuation.id, buyer_id=duplicate.id, buyer_label="Hans Muler")

    db_session.expire_all()
    stored = db_session.get(Valuation, valuation.id)
    assert stored.contact_id == survivor.id
    assert stored.contact_label == "Hans Müller"


def test_a_buyer_merged_twice_hands_over_the_end_of_the_chain(client, db_session):
    tenant_id = uuid.UUID(create_dealership(client))
    group_id = dealer_group_of(tenant_id)
    first = _contact(db_session, group_id, "Anna", "Meier")
    middle = _contact(db_session, group_id, "Anna", "Meyer")
    last = _contact(db_session, group_id, "Anna", "Maier")
    valuation = _walk_in_valuation(db_session, tenant_id)
    _merge(db_session, duplicate_id=first.id, survivor_id=middle.id, group_id=group_id)
    _merge(db_session, duplicate_id=middle.id, survivor_id=last.id, group_id=group_id)

    _sign(db_session, tenant_id=tenant_id, valuation_id=valuation.id, buyer_id=first.id, buyer_label="Anna Meier")

    db_session.expire_all()
    stored = db_session.get(Valuation, valuation.id)
    assert (stored.contact_id, stored.contact_label) == (last.id, "Anna Maier")


def test_a_live_buyer_is_handed_over_with_sales_label(client, db_session):
    tenant_id = uuid.UUID(create_dealership(client))
    buyer = _contact(db_session, dealer_group_of(tenant_id), "Didier", "Perrin")
    valuation = _walk_in_valuation(db_session, tenant_id)

    _sign(db_session, tenant_id=tenant_id, valuation_id=valuation.id, buyer_id=buyer.id, buyer_label="Didier Perrin")

    db_session.expire_all()
    stored = db_session.get(Valuation, valuation.id)
    assert (stored.contact_id, stored.contact_label) == (buyer.id, "Didier Perrin")
