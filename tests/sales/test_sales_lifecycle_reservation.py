"""WP-8 PR-6: contract confirmation, reservation (ADR-047 Pattern B), the
two distinct events (ADR-046), the ADR-052 is_invoiceable local replica,
and the ADR-065/S-D19 credit-block/do-not-contact guards.
"""

import datetime as dt
import json
import uuid
from decimal import Decimal

import pytest
from sqlalchemy.orm import sessionmaker

from app.contact.schemas.contact import (
    ContactAddressCreate,
    ContactCreate,
    ContactEmailCreate,
    ContactUpdate,
)
from app.contact.services.addresses import create_contact_address, list_contact_addresses
from app.contact.services.contact import create_contact, set_credit_block, update_contact
from app.core.base import utcnow
from app.core.errors import ConflictError
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import ReservationState, StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.stock_item import create_stock_item, get_stock_item_or_404
from app.platform.organisation.models.dealership import DealerGroup, Dealership, FranchiseType
from app.sales.models.contract import ContractStatus
from app.sales.models.offer import OfferStatus
from app.sales.schemas.offer import OfferUpdate
from app.sales.services.contract import cancel_contract, confirm_contract, create_contract, request_invoice
from app.sales.services.offer import create_offer, update_offer
from app.sales.services.stock_item_purchase import record_stock_item_purchased
from tests.dealership_support import valid_uid


def _session_factory(engine):
    """A genuinely SEPARATE session bound to the same test engine —
    StaticPool means it shares the one underlying SQLite connection with
    db_session, so it sees the same data, but it has its own identity map:
    closing it (as confirm_contract's own short-lived session does) never
    expunges objects the test's own db_session is still holding, unlike
    passing db_session itself as the "second" session would.
    """

    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return lambda: factory()


def _dealership(db_session) -> Dealership:
    group = DealerGroup(name="Garage AG group")
    db_session.add(group)
    db_session.flush()
    dealership = Dealership(
        id=uuid.uuid4(), dealer_group_id=group.id, legal_name="Garage AG",
        franchise_type=FranchiseType.INDEPENDENT, address_street="Bahnhofstrasse",
        address_house_number="1", address_postal_code="8001", address_locality="Zürich", address_canton="ZH",
        phone="+41441234567", uid=valid_uid(), vat_rate=Decimal("8.10"),
    )
    db_session.add(dealership)
    db_session.commit()
    return dealership


def _contact(db_session, group_id, *, with_address=True):
    """A contact with a usable primary domicile address by default — a
    contract cannot be confirmed without one (D-20 / KAN-55), so every
    confirm-path test needs it. Pass with_address=False for the gate tests.
    """

    addresses = (
        [
            ContactAddressCreate(
                address_type="domicile", address_street="Bahnhofstrasse", address_house_number="1",
                address_postal_code="8001", address_locality="Zürich", address_country="CH", is_primary=True,
            )
        ]
        if with_address
        else []
    )
    return create_contact(
        db_session, group_id=group_id,
        data=ContactCreate(
            contact_type="individual", language="de", first_name="Didier", last_name="Perrin",
            emails=[ContactEmailCreate(email_type="personal", email_address="didier@example.ch", is_primary=True)],
            addresses=addresses,
        ),
        actor_id=uuid.uuid4(), acting_dealership_id=None,
        dealership_id=uuid.uuid4(),
    )


def _with_buyer(db_session, offer, group_id):
    """KAN-307 (Anto, 2026-10-12): a contract is never confirmed without a
    buyer, so a test confirming a contract from this offer gives it one."""

    return update_offer(
        db_session, offer=offer, group_id=group_id,
        data=OfferUpdate(contact_id=_contact(db_session, group_id).id), actor_id=uuid.uuid4(),
    )


def _stock_contract(db_session, dealership_id, group_id, *, with_address=True):
    item = create_stock_item(
        db_session, tenant_id=dealership_id,
        data=StockItemCreate(vehicle_label="Seat Leon 1.5 eTSI FR DSG", condition=StockItemCondition.USED, vin="1HGCM82633A004352"),
        actor_id=uuid.uuid4(),
    )
    contact = _contact(db_session, group_id, with_address=with_address)
    offer = create_offer(db_session, tenant_id=dealership_id, actor_id=uuid.uuid4())
    offer = update_offer(
        db_session, offer=offer, group_id=group_id,
        data=OfferUpdate(contact_id=contact.id, vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label),
        actor_id=uuid.uuid4(),
    )
    contract = create_contract(db_session, tenant_id=dealership_id, offer=offer, actor_id=uuid.uuid4())
    return contract, item, contact


def test_confirm_contract_reserves_the_stock_item(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()

    contract, item, _contact = _stock_contract(db_session, dealership.id, group_id)

    confirmed = confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    assert confirmed.status == ContractStatus.CONFIRMED
    assert confirmed.reservation_id is not None
    assert confirmed.signed_at is not None

    db_session.expire_all()
    refreshed_item = get_stock_item_or_404(db_session, dealership.id, item.id)
    assert refreshed_item.reservation_state == ReservationState.RESERVED
    assert refreshed_item.active_reservation_id == confirmed.reservation_id


def test_confirm_contract_emits_the_exact_expected_payload(db_session, engine):
    """The four keys inventory's handle_sales_contract_confirmed reads
    (WP-7, frozen), plus the additive pricingSnapshot (WP-8, ADR-046) and the
    additive buyer and signature (KAN-632)."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()

    contract, _item, _contact = _stock_contract(db_session, dealership.id, group_id)

    confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))

    message = db_session.query(OutboxMessage).filter_by(
        aggregate_id=contract.id, event_type="sales.contract.confirmed"
    ).one()
    assert set(message.payload.keys()) == {
        "contractId", "contactId", "signedAt", "vehicleSource", "manualConfiguration", "tradeIn", "pricingSnapshot",
        # ADR-253 (KAN-926, additive): the contract's number and the stock item it reserves.
        "contractNumber", "stockItemId", "stockNumber",
        # KAN-928 (ADR-347, additive): which life of the contract was signed.
        "reopenCount",
        # KAN-1376 (HO-02, additive): the deposit agreed before signing, null without one.
        "deposit",
    }
    db_session.refresh(contract)
    assert message.payload["contactId"] == str(contract.contact_id)
    assert message.payload["signedAt"] == contract.signed_at.isoformat()
    assert message.payload["vehicleSource"] == "existing"
    assert message.payload["manualConfiguration"] is None
    assert message.payload["tradeIn"] is None


def test_confirm_contract_pricing_snapshot_equals_the_record(db_session, engine):
    """WP-8 / ADR-046 exit criterion: the frozen price build-up travels on
    the event and equals the contract's own frozen columns — not a
    recomputation.
    """

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = update_offer(
        db_session, offer=offer, group_id=group_id,
        data=OfferUpdate(
            vehicle_source="manual", vehicle_label="Volkswagen Käfer",
            manual_vehicle_condition="used", manual_base_price=Decimal(18000),
            discount_type="amount", discount_value=Decimal(1500),
        ),
        actor_id=uuid.uuid4(),
    )
    offer = _with_buyer(db_session, offer, group_id)
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=uuid.uuid4())
    confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    db_session.refresh(contract)

    message = db_session.query(OutboxMessage).filter_by(
        aggregate_id=contract.id, event_type="sales.contract.confirmed"
    ).one()
    snapshot = message.payload["pricingSnapshot"]

    assert snapshot["currency"] == "CHF"
    for event_key, column in {
        "basePrice": contract.base_price,
        "optionsTotal": contract.options_total,
        "listPrice": contract.list_price,
        "accessoriesTotal": contract.accessories_total,
        "discountAmount": contract.discount_amount,
        "grossPrice": contract.gross_price,
        "tradeInValue": contract.trade_in_value,
        "payable": contract.payable,
    }.items():
        assert snapshot[event_key] == (str(column) if column is not None else None), event_key
    # A real build-up, not an all-null snapshot.
    assert snapshot["grossPrice"] is not None


def test_confirm_contract_event_never_leaks_entity_private_figures(db_session, engine):
    """ADR-029: margin, trade-in purchase price and cost basis stay private
    to the legal entity. An event fans out to unreviewed consumers, so
    assert their absence BY NAME — snake and camel — anywhere in the blob.
    """

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = update_offer(
        db_session, offer=offer, group_id=group_id,
        data=OfferUpdate(
            vehicle_source="manual", vehicle_label="Volkswagen Käfer",
            manual_vehicle_condition="used", manual_base_price=Decimal(18000),
        ),
        actor_id=uuid.uuid4(),
    )
    offer = _with_buyer(db_session, offer, group_id)
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=uuid.uuid4())
    confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))

    message = db_session.query(OutboxMessage).filter_by(
        aggregate_id=contract.id, event_type="sales.contract.confirmed"
    ).one()
    blob = json.dumps(message.payload).lower()
    for forbidden in ("margin", "cost_basis", "costbasis", "purchase_price", "purchaseprice", "cost"):
        assert forbidden not in blob, forbidden


def test_confirm_contract_manual_configuration_payload(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    offer = update_offer(
        db_session, offer=offer, group_id=group_id,
        data=OfferUpdate(vehicle_source="manual", vehicle_label="Volkswagen Käfer", manual_vehicle_condition="used", manual_base_price=Decimal(18000)),
        actor_id=uuid.uuid4(),
    )
    offer = _with_buyer(db_session, offer, group_id)
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=uuid.uuid4())

    confirmed = confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    assert confirmed.reservation_id is None  # nothing to reserve — no real stock item exists yet

    message = db_session.query(OutboxMessage).filter_by(
        aggregate_id=contract.id, event_type="sales.contract.confirmed"
    ).one()
    assert message.payload["vehicleSource"] == "manual"
    assert message.payload["manualConfiguration"] == {"vehicleLabel": "Volkswagen Käfer", "condition": "used"}


def test_two_events_are_never_the_same_name(db_session, engine):
    """ADR-046 — sales.contract.confirmed at signature,
    sales.contract.invoice_requested at hand-off, never the same event."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()

    contract, item, _contact = _stock_contract(db_session, dealership.id, group_id)
    confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    # KAN-100: invoicing needs the purchase (Anto, 2026-10-04).
    record_stock_item_purchased(db_session, tenant_id=dealership.id, stock_item_id=item.id, event_id=uuid.uuid4(), stock_item_label=item.stock_number)
    db_session.refresh(contract)
    request_invoice(db_session, contract=contract, actor_id=uuid.uuid4(), group_id=uuid.uuid4())

    event_types = {
        m.event_type for m in db_session.query(OutboxMessage).filter_by(aggregate_id=contract.id).all()
    }
    assert {"sales.contract.created", "sales.contract.confirmed", "sales.contract.invoice_requested"} <= event_types


def test_request_invoice_refuses_before_confirmation(db_session):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()

    contract, _item, _contact = _stock_contract(db_session, dealership.id, group_id)
    with pytest.raises(ConflictError):
        request_invoice(db_session, contract=contract, actor_id=uuid.uuid4(), group_id=uuid.uuid4())


def test_confirmation_transaction_scope_is_separate_from_reserve(db_session, engine):
    """The actual thing distinguishing Pattern B from the shared-transaction
    anti-pattern: force the sales-side write to fail AFTER reserve()
    already committed, and prove — via a THIRD session's worth of direct
    querying — that the reservation stands on its own. KAN-1588 (ADR-420): it
    stays, because the contract is still pending and a pending one holds its car.
    """

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()

    contract, item, _contact = _stock_contract(db_session, dealership.id, group_id)

    from unittest.mock import patch

    with (
        patch("app.sales.services.contract.upsert_deal_projection", side_effect=RuntimeError("boom")),
        pytest.raises(RuntimeError),
    ):
        confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))

    db_session.rollback()
    db_session.expire_all()
    refreshed_item = get_stock_item_or_404(db_session, dealership.id, item.id)
    refreshed_contract = db_session.get(type(contract), contract.id)
    assert refreshed_contract.status == ContractStatus.PENDING
    assert refreshed_item.reserved_by_contract_id == contract.id
    assert refreshed_item.active_reservation_id == refreshed_contract.reservation_id


def test_credit_block_stops_the_contract(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    # contact has a usable address (via _stock_contract) so the refusal is
    # the credit block, not the D-20 address gate that follows it.
    contract, _item, contact = _stock_contract(db_session, dealership.id, group_id)
    set_credit_block(db_session, contact=contact, blocked=True, reason="Zahlungsverzug", actor_id=uuid.uuid4(), acting_dealership_id=None)

    with pytest.raises(ConflictError) as exc:
        confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    assert exc.value.details["reason"] == "credit_block"
    assert exc.value.details["creditBlockReason"] == "Zahlungsverzug"


def test_do_not_contact_also_stops_the_contract(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract, _item, contact = _stock_contract(db_session, dealership.id, group_id)
    update_contact(
        db_session,
        contact=contact,
        data=ContactUpdate(lifecycle_status="do_not_contact"),
        actor_id=uuid.uuid4(), acting_dealership_id=None,
        dealership_id=uuid.uuid4(),
    )

    with pytest.raises(ConflictError) as exc:
        confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    assert exc.value.details["reason"] == "do_not_contact"


def test_do_not_contact_also_stops_attaching_the_contact_to_an_offer(db_session):
    """WP-8 PR-8 closes the gap ADR-065/S-D19's "do-not-contact stops
    BOTH" left open in PR-6: only confirm_contract checked it, so a
    do-not-contact contact could still be attached to a brand-new offer.
    update_offer's own contact_id branch now refuses it directly.
    """

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contact = _contact(db_session, group_id)
    update_contact(
        db_session,
        contact=contact,
        data=ContactUpdate(lifecycle_status="do_not_contact"),
        actor_id=uuid.uuid4(), acting_dealership_id=None,
        dealership_id=uuid.uuid4(),
    )

    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    with pytest.raises(ConflictError) as exc:
        update_offer(
            db_session, offer=offer, group_id=group_id, data=OfferUpdate(contact_id=contact.id), actor_id=uuid.uuid4()
        )
    assert exc.value.details == {"reason": "contact_do_not_contact", "contactNumber": contact.contact_number}


def test_credit_block_does_not_stop_offer_creation_or_editing(db_session):
    """S-D19: "quoting a blocked contact is often how the block gets
    resolved" — only the CONTRACT is stopped."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contact = _contact(db_session, group_id)
    set_credit_block(db_session, contact=contact, blocked=True, reason="Test", actor_id=uuid.uuid4(), acting_dealership_id=None)

    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    updated = update_offer(
        db_session, offer=offer, group_id=group_id, data=OfferUpdate(contact_id=contact.id), actor_id=uuid.uuid4()
    )
    assert updated.status == OfferStatus.DRAFT
    assert updated.contact_id == contact.id


# --- D-20 / KAN-55: a contract cannot be confirmed for a contact with no
# usable domicile address. Same refusal path as the credit block; an offer
# is never blocked.


def test_confirm_contract_refused_when_contact_has_no_address(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract, _item, _contact = _stock_contract(db_session, dealership.id, group_id, with_address=False)

    with pytest.raises(ConflictError) as exc:
        confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    assert exc.value.details["reason"] == "missing_address"
    assert "address" in str(exc.value).lower()


def test_confirm_contract_refused_when_only_domicile_row_is_closed(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract, _item, contact = _stock_contract(db_session, dealership.id, group_id)
    # close the sole domicile row — a contact who moved and whose old
    # address was ended has no usable address (FR-03 definition).
    address = list_contact_addresses(db_session, contact_id=contact.id)[0]
    address.valid_to = utcnow() - dt.timedelta(days=1)
    db_session.flush()

    with pytest.raises(ConflictError) as exc:
        confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    assert exc.value.details["reason"] == "missing_address"


def test_confirm_contract_refused_when_only_domicile_row_is_do_not_use(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract, _item, contact = _stock_contract(db_session, dealership.id, group_id)
    address = list_contact_addresses(db_session, contact_id=contact.id)[0]
    address.do_not_use = True
    db_session.flush()

    with pytest.raises(ConflictError) as exc:
        confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    assert exc.value.details["reason"] == "missing_address"


def test_confirm_contract_refused_for_billing_address_but_no_domicile(db_session, engine):
    """A billing address does not satisfy the gate — the gate is domicile
    only (one definition of "usable", and the contract is not an invoice).
    Recorded as a deliberate call: the advisor adds a domicile row at
    signing; the billing-vs-domicile asymmetry belongs to WP-9 invoicing.
    """

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract, _item, contact = _stock_contract(db_session, dealership.id, group_id, with_address=False)
    create_contact_address(
        db_session, contact=contact,
        data=ContactAddressCreate(
            address_type="billing", address_street="Rechnungsweg", address_house_number="2",
            address_postal_code="3011", address_locality="Bern", address_country="CH", is_primary=True,
        ),
        actor_id=uuid.uuid4(), acting_dealership_id=None,
    )

    with pytest.raises(ConflictError) as exc:
        confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    assert exc.value.details["reason"] == "missing_address"


def test_a_prohibition_is_named_before_the_missing_address(db_session, engine):
    """Guard order is deliberate: a credit block (not self-serviceable)
    must be named before "add an address" (pointless to do first). A
    blocked contact who ALSO has no address still refuses with the
    block reason, not the address reason."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract, _item, contact = _stock_contract(db_session, dealership.id, group_id, with_address=False)
    set_credit_block(db_session, contact=contact, blocked=True, reason="Zahlungsverzug", actor_id=uuid.uuid4(), acting_dealership_id=None)

    with pytest.raises(ConflictError) as exc:
        confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    assert exc.value.details["reason"] == "credit_block"


def test_confirm_contract_with_no_contact_is_refused(db_session, engine):
    """KAN-307 (Anto, 2026-10-12): a contract is never signed without a
    buyer. Before, the contact gates lived inside `if contract.contact_id
    is not None`, so a contract with none (from an offer without a contact,
    or started from a stock car) was confirmed as it stood — the gap KAN-276
    left open. Now it is a 409 `missing_contact`; the car stays the pending
    contract's, as before the attempt (KAN-1588)."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract, item, _contact = _stock_contract(db_session, dealership.id, group_id, with_address=False)
    contract.contact_id = None
    db_session.flush()

    with pytest.raises(ConflictError) as refused:
        confirm_contract(
            db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(),
            session_factory=_session_factory(engine),
        )

    assert refused.value.details == {"reason": "missing_contact"}
    db_session.rollback()
    db_session.refresh(contract)
    db_session.refresh(item)
    assert contract.status == ContractStatus.PENDING
    assert (item.reserved_by_contract_id, item.active_reservation_id) == (contract.id, contract.reservation_id)


def test_offer_for_a_contact_with_no_usable_address_still_succeeds(db_session):
    """Exit criterion 2 — an offer commits nobody and is often exactly
    when the address gets collected. Mirrors the credit-block precedent."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contact = _contact(db_session, group_id, with_address=False)

    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())
    updated = update_offer(
        db_session, offer=offer, group_id=group_id, data=OfferUpdate(contact_id=contact.id), actor_id=uuid.uuid4()
    )
    assert updated.status == OfferStatus.DRAFT
    assert updated.contact_id == contact.id


def test_stock_item_purchased_consumer_sets_is_invoiceable(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()

    contract, item, _contact = _stock_contract(db_session, dealership.id, group_id)
    confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    assert contract.is_invoiceable is False

    record_stock_item_purchased(db_session, tenant_id=dealership.id, stock_item_id=item.id, event_id=uuid.uuid4(), stock_item_label=item.stock_number)

    db_session.refresh(contract)
    assert contract.is_invoiceable is True

    # Idempotent — a second delivery of the same fact is a no-op.
    record_stock_item_purchased(db_session, tenant_id=dealership.id, stock_item_id=item.id, event_id=uuid.uuid4(), stock_item_label=item.stock_number)
    db_session.refresh(contract)
    assert contract.is_invoiceable is True


def test_cancel_confirmed_contract_releases_the_reservation(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()

    contract, item, _contact = _stock_contract(db_session, dealership.id, group_id)
    confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))

    cancel_contract(db_session, contract=contract, reason="Kunde storniert.", actor_id=uuid.uuid4(), session_factory=_session_factory(engine))

    db_session.expire_all()
    refreshed_item = get_stock_item_or_404(db_session, dealership.id, item.id)
    assert refreshed_item.reservation_state == ReservationState.NONE


# --- KAN-66 / G-67: a contract created with no offer (the KAN-58
# contact->contract entry point, or a fully bare shell) has no vehicle and
# no price. Nothing used to stop it from being confirmed as-is. Mirrors the
# offer side's own completeness rule (compute_containers: "pricing"
# can never be complete without a vehicle first) rather than inventing a
# new one.


def test_confirm_contract_refused_when_born_from_a_contact_with_no_vehicle(db_session, engine):
    """The exact KAN-58 reproduction: 'New contract' from a contact's own
    row menu, with no offer at all."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contact = _contact(db_session, group_id)
    contract = create_contract(
        db_session, tenant_id=dealership.id, offer=None, contact_id=contact.id, group_id=group_id, actor_id=uuid.uuid4()
    )

    with pytest.raises(ConflictError) as exc:
        confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    assert exc.value.details["reason"] == "missing_vehicle"
    assert "vehicle" in str(exc.value).lower()

    # The refusal happens before any write: still pending, unsigned, and no
    # sales.contract.confirmed was published (KAN-66 exit criterion 4 — an
    # all-null pricingSnapshot must never reach the outbox).
    db_session.refresh(contract)
    assert contract.status == ContractStatus.PENDING
    assert contract.signed_at is None
    published = [m.event_type for m in db_session.query(OutboxMessage).filter_by(aggregate_id=contract.id).all()]
    assert "sales.contract.confirmed" not in published


def test_confirm_contract_refused_when_it_has_a_vehicle_but_no_price(db_session, engine):
    """A synthetic gap the normal offer->contract path cannot itself
    produce (apply_build_up always materializes a Decimal, even 0) — the
    guard still has to hold if gross_price is ever genuinely null."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract, _item, _contact = _stock_contract(db_session, dealership.id, group_id)
    contract.gross_price = None
    db_session.flush()

    with pytest.raises(ConflictError) as exc:
        confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    assert exc.value.details["reason"] == "missing_price"
    assert "price" in str(exc.value).lower()


def test_a_prohibition_is_named_before_missing_vehicle(db_session, engine):
    """Same ordering rationale as the missing-address guard: a do-not-contact
    contact refuses regardless of what the contract is for, so that is
    named first when both are true. create_contract itself already refuses
    a do-not-contact contact at creation (ADR-065/FR-21) — this contact
    is flipped to do-not-contact AFTER the contract exists, the only way to
    reach confirm_contract with both conditions present at once."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contact = _contact(db_session, group_id)
    contract = create_contract(
        db_session, tenant_id=dealership.id, offer=None, contact_id=contact.id, group_id=group_id, actor_id=uuid.uuid4()
    )
    update_contact(
        db_session, contact=contact, data=ContactUpdate(lifecycle_status="do_not_contact"),
        actor_id=uuid.uuid4(), acting_dealership_id=None, dealership_id=uuid.uuid4(),
    )

    with pytest.raises(ConflictError) as exc:
        confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    assert exc.value.details["reason"] == "do_not_contact"


def test_confirm_contract_with_no_offer_still_confirms_once_a_vehicle_and_price_exist(db_session, engine):
    """The KAN-58 entry point stays usable once a vehicle/price get added —
    this guard rejects an empty shell, not a bare contract as such. There is
    no PATCH route to attach them (KAN-66 exit criterion 1), so this test
    reaches in directly the way a future edit route would."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contact = _contact(db_session, group_id)
    item = create_stock_item(
        db_session, tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="Seat Leon 1.5 eTSI FR DSG", condition=StockItemCondition.USED, vin="1HGCM82633A004353"),
        actor_id=uuid.uuid4(),
    )
    contract = create_contract(
        db_session, tenant_id=dealership.id, offer=None, contact_id=contact.id, group_id=group_id, actor_id=uuid.uuid4()
    )
    contract.vehicle_source = "stock"
    contract.stock_item_id = item.id
    contract.vehicle_label = item.vehicle_label
    contract.gross_price = Decimal("32000.00")
    db_session.flush()

    confirmed = confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine))
    assert confirmed.status == ContractStatus.CONFIRMED


# --- KAN-114: retrying a confirmation after its compensation ran. reserve()
# used to replay its cached response — the released reservation — so the
# retry confirmed the contract on a car that was no longer reserved, and
# cancelling it then 404'd on the stale reservation.


def test_a_retry_after_a_failed_confirmation_signs_on_the_same_reservation(db_session, engine):
    from unittest.mock import patch

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract, item, _contact = _stock_contract(db_session, dealership.id, group_id)
    factory = _session_factory(engine)

    with (
        patch("app.sales.services.contract.upsert_deal_projection", side_effect=RuntimeError("boom")),
        pytest.raises(RuntimeError),
    ):
        confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=factory)
    db_session.rollback()
    db_session.expire_all()
    # KAN-1588 (ADR-420): the contract is still open, so its car stays reserved for it.
    assert get_stock_item_or_404(db_session, dealership.id, item.id).reserved_by_contract_id == contract.id

    contract = db_session.get(type(contract), contract.id)
    confirmed = confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=factory)

    assert confirmed.status == ContractStatus.CONFIRMED
    db_session.expire_all()
    refreshed_item = get_stock_item_or_404(db_session, dealership.id, item.id)
    assert refreshed_item.reservation_state == ReservationState.RESERVED
    assert refreshed_item.reserved_by_contract_id == contract.id
    assert refreshed_item.active_reservation_id == confirmed.reservation_id

    cancelled = cancel_contract(db_session, contract=confirmed, reason="Kunde storniert.", actor_id=uuid.uuid4(), session_factory=factory)
    assert cancelled.status == ContractStatus.CANCELLED
    db_session.expire_all()
    assert get_stock_item_or_404(db_session, dealership.id, item.id).reservation_state == ReservationState.NONE


def test_two_failed_confirmations_in_a_row_leave_the_car_with_its_contract(db_session, engine):
    """KAN-1588 (ADR-420): a pending contract holds its car, so a confirmation that fails gives
    nothing back, however often it is tried; the reservation stays the one of its creation."""

    from unittest.mock import patch

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract, item, _contact = _stock_contract(db_session, dealership.id, group_id)
    factory = _session_factory(engine)

    for _attempt in range(2):
        with (
            patch("app.sales.services.contract.upsert_deal_projection", side_effect=RuntimeError("boom")),
            pytest.raises(RuntimeError),
        ):
            confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=factory)
        db_session.rollback()
        db_session.expire_all()
        refreshed_item = get_stock_item_or_404(db_session, dealership.id, item.id)
        contract = db_session.get(type(contract), contract.id)
        assert contract.status == ContractStatus.PENDING
        assert refreshed_item.reserved_by_contract_id == contract.id
        assert refreshed_item.active_reservation_id == contract.reservation_id

    confirmed = confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=factory)
    db_session.expire_all()
    refreshed_item = get_stock_item_or_404(db_session, dealership.id, item.id)
    assert refreshed_item.reserved_by_contract_id == contract.id
    assert refreshed_item.active_reservation_id == confirmed.reservation_id


def test_cancel_succeeds_for_a_confirmed_contract_whose_reservation_is_already_released(db_session, engine):
    """A contract confirmed before the KAN-114 fix may point at a reservation
    Stock no longer holds. Cancelling it must not 404 on that: there is
    nothing left to release, and Stock's `sales.contract.cancelled` consumer
    still releases whatever the contract holds (KAN-158)."""

    from app.inventory.public import release

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract, _item, _contact = _stock_contract(db_session, dealership.id, group_id)
    factory = _session_factory(engine)
    confirmed = confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=factory)
    side = factory()
    try:
        release(side, tenant_id=dealership.id, reservation_id=confirmed.reservation_id, idempotency_key="stale")
    finally:
        side.close()

    cancelled = cancel_contract(db_session, contract=confirmed, reason="Kunde storniert.", actor_id=uuid.uuid4(), session_factory=factory)

    assert cancelled.status == ContractStatus.CANCELLED
    cancelled_events = (
        db_session.query(OutboxMessage)
        .filter(OutboxMessage.event_type == "sales.contract.cancelled", OutboxMessage.aggregate_id == contract.id)
        .count()
    )
    assert cancelled_events == 1
