"""KAN-1260, exit criterion 3 (ADR-380 (2)): a trade-in can come first, and its valuation keeps
its contact when the offer's customer is chosen later or changed. Sales writes its own row only:
the valuation's contact is Valuation's fact (one writer per fact) and changes only at signing,
when a valuation naming nobody takes the buyer (KAN-928, test_kan928_valuation_takes_buyer.py).
"""

import uuid

from app.sales.schemas.offer import OfferUpdate
from app.sales.services.offer import create_offer, update_offer
from app.sales.services.trade_in import attach_trade_in_valuation
from app.valuation.models.valuation import Valuation
from tests.sales.test_sales_lifecycle_reservation import _contact
from tests.sales.test_sales_trade_in_valuation_use import _dealership, _valuation


def _stored(db_session, valuation_id) -> Valuation:
    db_session.expire_all()
    return db_session.get(Valuation, valuation_id)


def test_a_trade_in_valued_first_keeps_its_contact_when_the_customer_is_chosen_and_changed(db_session):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    owner = _contact(db_session, group_id)
    valuation = _valuation(db_session, dealership.id, group_id)
    valuation.contact_id, valuation.contact_label = owner.id, "Laura Meier"
    db_session.commit()

    # The trade-in first: the valuation becomes the trade-in of an offer that names no customer yet.
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = attach_trade_in_valuation(db_session, deal=offer, valuation_id=valuation.id, actor_id=uuid.uuid4())
    assert offer.contact_id is None
    assert offer.trade_in_valuation_id == valuation.id

    # The customer chosen later, then changed: the trade-in stays, the valuation keeps its contact.
    for buyer in (_contact(db_session, group_id), _contact(db_session, group_id)):
        offer = update_offer(
            db_session, offer=offer, group_id=group_id, data=OfferUpdate(contact_id=buyer.id), actor_id=uuid.uuid4()
        )
        assert offer.contact_id == buyer.id
        assert offer.trade_in_valuation_id == valuation.id
        assert offer.trade_in_value == valuation.final_offer
        stored = _stored(db_session, valuation.id)
        assert stored.contact_id == owner.id and stored.contact_label == "Laura Meier"

    # And taken off again: still the valuation's own contact.
    offer = update_offer(
        db_session, offer=offer, group_id=group_id, data=OfferUpdate(contact_id=None), actor_id=uuid.uuid4()
    )
    assert offer.contact_id is None and offer.trade_in_valuation_id == valuation.id
    assert _stored(db_session, valuation.id).contact_id == owner.id
