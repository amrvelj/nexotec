"""KAN-1265 PR 7: the car page's «Verlauf» — `GET /v1/inventory/stock-items/{id}/history`, read
from what Stock records today: the car's own creation stamp (the intake) and Stock's own audit
rows of the car. Over HTTP, on Postgres.

- Every entry, oldest first; the intake first, then the audited writes PR 7 shows: the purchase
  booking, its storno, a condition change and «Nicht inserieren» marked, undone or cleared by a
  publish. Every other audited action is left out (PR 8 adds more).
- Who: the user's name resolved on read (never stored); none for a write without a user (the
  client says «System»), none for an id naming nobody here (the client says «Unbekannter Benutzer»).
- The booking names its supplier contact as Contact names it now (Anto, 23.12.2026: an erasure
  there removes it here) — a stornoed booking too — and its cost basis — price + Nebenkosten − fiktiver Vorsteuerabzug (ADR-254) — never the
  price itself; the cost basis is null for a reader of Bestand or Verkauf «ohne Preise» (Anto: the
  entry stays, its figure left out).
- The stock router's gates: another Betrieb's car 404, the technician 403, an unlicensed Betrieb 404.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy.orm import sessionmaker

from app.contact.models.contact import Contact, ContactLifecycleStatus
from app.core.audit import record_audit_event
from app.core.auth import AccessRole, create_access_token
from app.core.base import utcnow
from app.core.permissions import ModuleCode
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.models.stock_item_publishing import MarketplaceChannel
from app.inventory.models.website_listing import StockItemWebsiteListing
from app.inventory.schemas.purchase import PurchaseStornoRequest, RecordPurchaseRequest
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.cancelled_trade_in import settle_trade_in_of_cancelled_contract
from app.inventory.services.not_for_listing import clear_by_publishing, mark_not_for_listing, undo_not_for_listing
from app.inventory.services.purchase import record_purchase, storno_purchase
from app.inventory.services.reservation import record_contract_cancelled
from app.inventory.services.stock_item import create_stock_item
from app.inventory.services.stock_item_condition import change_condition
from app.platform.organisation.models.dealership import Dealership
from tests.identapi_support import make_user
from tests.membership_support import bearer
from tests.platform.test_kan872_role_read_access import _betrieb, _manager, _set
from tests.stock_support import supplier_contact
from tests.token_support import dealer_group_of
from tests.vin_support import unique_vin

I, F, T = AccessRole.INVENTORY, AccessRole.FINANCE, AccessRole.TECHNICIAN


def _session(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)()


def _headers(engine, dealership_id: str, *roles: AccessRole, user_id: uuid.UUID | None = None, entitlements=None):
    session = _session(engine)
    try:
        version = session.get(Dealership, uuid.UUID(dealership_id)).entitlements_version
    finally:
        session.close()
    tok = create_access_token(
        user_id=user_id or uuid.uuid4(),
        tenant_id=uuid.UUID(dealership_id),
        group_id=dealer_group_of(dealership_id),
        roles=frozenset(roles or (I,)),
        is_dealer_manager=False,
        entitlements=entitlements if entitlements is not None else {m.value for m in ModuleCode},
        entitlements_version=version,
    )
    return bearer(tok)


def _garage(client, engine, name: str = "Garage Lesen AG") -> str:
    """A Betrieb licensed for every module, at 8.1 % VAT (the fiktiver Vorsteuerabzug needs the rate)."""

    dealership_id = _betrieb(client, engine, name=name)
    session = _session(engine)
    try:
        session.get(Dealership, uuid.UUID(dealership_id)).vat_rate = Decimal("8.10")
        session.commit()
    finally:
        session.close()
    return dealership_id


def _user(engine, dealership_id: str, first: str, last: str) -> uuid.UUID:
    session = _session(engine)
    try:
        return make_user(
            session, tenant_id=uuid.UUID(dealership_id), first_name=first, last_name=last,
            email=f"{first.lower()}.{uuid.uuid4().hex[:6]}@example.test",
        ).id
    finally:
        session.close()


def _in_session(engine, work):
    session = _session(engine)
    try:
        return work(session)
    finally:
        session.close()


def _car(engine, dealership_id: str, *, actor_id: uuid.UUID | None, condition=StockItemCondition.USED) -> uuid.UUID:
    def work(session):
        item = create_stock_item(
            session, tenant_id=uuid.UUID(dealership_id),
            data=StockItemCreate(vehicle_label="Škoda Kodiaq", condition=condition, vin=unique_vin()),
            actor_id=actor_id,
        )
        return item.id

    return _in_session(engine, work)


def _buy(engine, item_id: uuid.UUID, *, actor_id: uuid.UUID, supplier: str = "Auto Zentrum Aarau AG") -> uuid.UUID:
    """Books the car from a new contact named `supplier` (a private person) and returns the contact's id."""

    def work(session):
        item = session.get(StockItem, item_id)
        contact_id = supplier_contact(session, tenant_id=item.tenant_id, name=supplier)
        record_purchase(
            session,
            item=item,
            data=RecordPurchaseRequest(
                supplier_contact_id=contact_id,
                odometer_km=42_000,
                key_count=2,
                supplier_is_vat_registered=False,
                purchase_price=Decimal("20000.00"),
                purchase_date=dt.date(2026, 11, 2),
                additional_costs=Decimal("650.00"),
            ),
            actor_id=actor_id,
        )
        return contact_id

    return _in_session(engine, work)


def _storno(engine, item_id: uuid.UUID, *, actor_id: uuid.UUID | None, reason: str = "Falscher Lieferant") -> None:
    _in_session(
        engine,
        lambda session: storno_purchase(
            session, item=session.get(StockItem, item_id), data=PurchaseStornoRequest(reason=reason), actor_id=actor_id
        ),
    )


def _history(client, headers, item_id) -> list[dict]:
    response = client.get(f"/v1/inventory/stock-items/{item_id}/history", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _kinds(entries: list[dict]) -> list[str]:
    return [e["kind"] for e in entries]


def test_intake_then_purchase_oldest_first_with_names_and_the_cost_basis(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    peter = _user(engine, betrieb, "Peter", "Keller")
    marco = _user(engine, betrieb, "Marco", "Bernasconi")
    item_id = _car(engine, betrieb, actor_id=peter)
    _buy(engine, item_id, actor_id=marco)

    entries = _history(client, headers, item_id)

    assert _kinds(entries) == ["intake", "purchase_booked"]
    intake, booked = entries
    assert intake["id"] == str(item_id)
    assert (intake["actorId"], intake["actorLabel"]) == (str(peter), "Peter Keller")
    assert intake["params"]["intakeKind"] == "manual"
    assert (booked["actorId"], booked["actorLabel"]) == (str(marco), "Marco Bernasconi")
    # 20,000 paid to a private seller + 650 Nebenkosten (KAN-1327: the fiktiver Vorsteuerabzug does not count).
    assert booked["params"]["costBasis"] == "20650.00"
    assert booked["params"]["purchaseDate"] == "2026-11-02"
    assert booked["params"]["supplierLabel"] == "Auto Zentrum Aarau AG"
    assert intake["occurredAt"] <= booked["occurredAt"]
    # The raw audit snapshot never leaves the server, nor the purchase price.
    assert "before" not in booked and "after" not in booked
    assert "20000" not in str(entries)


def _suppliers(client, headers, item_id) -> list[str | None]:
    return [e["params"]["supplierLabel"] for e in _history(client, headers, item_id) if e["kind"] == "purchase_booked"]


def test_a_stornoed_booking_still_names_its_seller_and_a_second_booking_its_own(client, engine):
    betrieb = _garage(client, engine)
    item_id = _car(engine, betrieb, actor_id=None)
    _buy(engine, item_id, actor_id=uuid.uuid4(), supplier="Peter Graf")
    _storno(engine, item_id, actor_id=uuid.uuid4())

    assert _suppliers(client, _headers(engine, betrieb), item_id) == ["Peter Graf"]

    _buy(engine, item_id, actor_id=uuid.uuid4(), supplier="Laura Meier")
    assert _suppliers(client, _headers(engine, betrieb), item_id) == ["Peter Graf", "Laura Meier"]


def test_the_seller_is_named_as_contact_names_it_now(client, engine):
    """Never the copy the audit row or the car made at the booking: a rename (or an erasure) in
    Kontakte reaches the Verlauf at once, the stornoed booking's included."""

    betrieb = _garage(client, engine)
    item_id = _car(engine, betrieb, actor_id=None)
    graf = _buy(engine, item_id, actor_id=uuid.uuid4(), supplier="Peter Graf")
    _storno(engine, item_id, actor_id=uuid.uuid4())

    def rename(session):
        session.get(Contact, graf).last_name = "Graf-Huber"
        session.commit()

    _in_session(engine, rename)

    assert _suppliers(client, _headers(engine, betrieb), item_id) == ["Peter Graf-Huber"]


def _merge(engine, duplicate: uuid.UUID, into: uuid.UUID) -> None:
    """What Contact's merge leaves on the duplicate: its own name, lifecycle MERGED, the survivor's id."""

    def work(session):
        contact = session.get(Contact, duplicate)
        contact.lifecycle_status = ContactLifecycleStatus.MERGED
        contact.duplicate_of_contact_id = into
        session.commit()

    _in_session(engine, work)


def _contact(engine, betrieb: str, name: str) -> uuid.UUID:
    return _in_session(engine, lambda session: supplier_contact(session, tenant_id=uuid.UUID(betrieb), name=name))


def test_a_merged_seller_is_named_by_the_contact_the_merge_chain_ends_at(client, engine):
    """As the purchase card: Stock's merge consumer moves the car's supplier to the survivor, so the
    Verlauf names the survivor too — through a chain of merges, its end."""

    betrieb = _garage(client, engine)
    item_id = _car(engine, betrieb, actor_id=None)
    graf = _buy(engine, item_id, actor_id=uuid.uuid4(), supplier="Peter Graf")
    survivor = _contact(engine, betrieb, "Peter Graf-Huber")
    _merge(engine, graf, into=survivor)

    assert _suppliers(client, _headers(engine, betrieb), item_id) == ["Peter Graf-Huber"]

    final = _contact(engine, betrieb, "Peter Huber")
    _merge(engine, survivor, into=final)

    assert _suppliers(client, _headers(engine, betrieb), item_id) == ["Peter Huber"]


def test_a_contact_contact_no_longer_knows_and_a_booking_without_one_name_nobody(client, engine):
    betrieb = _garage(client, engine)
    item_id = _car(engine, betrieb, actor_id=None)

    def bookings_naming_no_contact(session):
        for after in ({"supplierContactId": str(uuid.uuid4()), "supplierLabel": "Peter Graf"}, {"supplierLabel": "Alt AG"}):
            record_audit_event(
                session, entity_type="stock_item", entity_id=item_id, tenant_id=uuid.UUID(betrieb),
                action="purchase_booked", actor_id=None, after={**after, "purchaseDate": "2020-01-02"},
            )
        session.commit()

    _in_session(engine, bookings_naming_no_contact)

    # The audit row's own copy of the name is never read: neither booking names a seller.
    assert _suppliers(client, _headers(engine, betrieb), item_id) == [None, None]


def test_a_trade_in_taken_in_at_the_contract_has_no_actor(client, engine):
    betrieb = _garage(client, engine)
    item_id = _car(engine, betrieb, actor_id=None)

    def as_trade_in(session):
        # As Stock's `sales.contract.confirmed` consumer creates it (services/pipeline.py): no user.
        session.get(StockItem, item_id).pipeline_ref = f"contract:{uuid.uuid4()}:trade_in"
        session.commit()

    _in_session(engine, as_trade_in)

    (intake,) = _history(client, _headers(engine, betrieb), item_id)
    assert intake["kind"] == "intake"
    assert intake["params"]["intakeKind"] == "trade_in"
    assert intake["actorId"] is None and intake["actorLabel"] is None


def test_a_trade_in_that_stays_after_its_contracts_cancellation_says_so_and_why(client, engine):
    """KAN-1694 (FR-I-02b; decided 27.12.2026): a listed car is not deleted with its contract; the Verlauf names the
    contract and what keeps the car, by the system."""

    betrieb = _garage(client, engine)
    tenant_id, contract_id = uuid.UUID(betrieb), uuid.uuid4()
    item_id = _car(engine, betrieb, actor_id=None)

    def listed_then_cancelled(session):
        session.get(StockItem, item_id).pipeline_ref = f"contract:{contract_id}:trade_in"
        session.add(StockItemWebsiteListing(tenant_id=tenant_id, stock_item_id=item_id, is_listed=True, revision=1))
        session.flush()
        record_contract_cancelled(
            session, tenant_id=tenant_id, contract_id=contract_id, contract_label="V-000042", cancelled_at=utcnow()
        )
        settle_trade_in_of_cancelled_contract(
            session, tenant_id=tenant_id, contract_id=contract_id, contract_number="V-000042"
        )
        session.commit()

    _in_session(engine, listed_then_cancelled)

    entry = _history(client, _headers(engine, betrieb), item_id)[-1]
    assert (entry["kind"], entry["actorId"], entry["actorLabel"]) == ("origin_contract_cancelled", None, None)
    assert entry["params"]["contractNumber"] == "V-000042"
    assert entry["params"]["keptBecause"] == ["stock_item_delete_listed"]
    assert entry["params"]["reason"] is None  # the audit row's reason is a system code


def test_not_for_listing_entries_name_the_user_and_the_channel(client, engine):
    betrieb = _garage(client, engine)
    anna = _user(engine, betrieb, "Anna", "Meier")
    item_id = _car(engine, betrieb, actor_id=anna)

    def choose_and_publish(session):
        item = session.get(StockItem, item_id)
        item = mark_not_for_listing(session, item=item, actor_id=anna)
        item = undo_not_for_listing(session, item=item, actor_id=anna)
        item = mark_not_for_listing(session, item=item, actor_id=anna)
        clear_by_publishing(session, item=item, channel=MarketplaceChannel.AUTOSCOUT24.value, actor_id=anna)
        session.commit()

    _in_session(engine, choose_and_publish)

    entries = _history(client, _headers(engine, betrieb), item_id)
    assert _kinds(entries) == [
        "intake",
        "not_for_listing_marked",
        "not_for_listing_undone",
        "not_for_listing_marked",
        "not_for_listing_cleared",
    ]
    assert {e["actorLabel"] for e in entries} == {"Anna Meier"}
    assert entries[-1]["params"]["channel"] == "autoscout24"
    assert entries[1]["params"]["channel"] is None


def test_the_storno_and_the_condition_change_carry_their_reason(client, engine):
    betrieb = _garage(client, engine)
    user = _user(engine, betrieb, "Peter", "Keller")
    item_id = _car(engine, betrieb, actor_id=user, condition=StockItemCondition.NEW)
    _buy(engine, item_id, actor_id=user)

    _storno(engine, item_id, actor_id=user)

    def change(session):
        change_condition(
            session, item=session.get(StockItem, item_id), condition=StockItemCondition.DEMO, reason="Vorführwagen",
            actor_id=user,
        )

    _in_session(engine, change)

    entries = _history(client, _headers(engine, betrieb), item_id)
    assert _kinds(entries) == ["intake", "purchase_booked", "purchase_storno", "condition_changed"]
    storno, changed = entries[2], entries[3]
    assert storno["params"]["reason"] == "Falscher Lieferant"
    assert "listedOn" not in storno["params"]
    assert changed["params"] == {
        **{key: None for key in changed["params"]},
        "fromCondition": "new",
        "toCondition": "demo",
        "reason": "Vorführwagen",
    }
    # The stornoed booking still names its seller, as Contact names him now.
    assert entries[1]["params"]["supplierLabel"] == "Auto Zentrum Aarau AG"


def test_a_reader_without_prices_sees_the_entry_without_the_cost_basis(client, engine):
    betrieb = _garage(client, engine)
    manager = _manager(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    _buy(engine, item_id, actor_id=uuid.uuid4())
    reader = _headers(engine, betrieb, AccessRole.AUDITOR)  # the auditor reads Bestand and Verkauf and writes neither

    def booked() -> dict:
        return next(e for e in _history(client, reader, item_id) if e["kind"] == "purchase_booked")

    assert booked()["params"]["costBasis"] == "20650.00"
    # The cost basis is a MARGIN_FIGURE, Bestand's and Verkauf's: one of them «ohne Preise» alone
    # keeps it (the looser setting decides, KAN-872 Q2); both withhold it.
    for module in ("stock", "sales"):
        stored = _set(client, betrieb, manager, "auditor", module, may_read=True, with_prices=False)
        assert stored.status_code == 200, stored.text
        assert booked()["params"]["costBasis"] == "20650.00", module
        _set(client, betrieb, manager, "auditor", module, may_read=True, with_prices=True)
    for module in ("stock", "sales"):
        assert _set(client, betrieb, manager, "auditor", module, may_read=True, with_prices=False).status_code == 200
    entry = booked()
    assert entry["params"]["costBasis"] is None
    assert entry["params"]["supplierLabel"] == "Auto Zentrum Aarau AG"
    assert entry["params"]["purchaseDate"] == "2026-11-02"


def test_a_write_without_a_user_and_an_id_naming_nobody_carry_no_name(client, engine):
    betrieb = _garage(client, engine)
    nobody = uuid.uuid4()
    item_id = _car(engine, betrieb, actor_id=nobody, condition=StockItemCondition.NEW)

    def system_change(session):
        change_condition(
            session, item=session.get(StockItem, item_id), condition=StockItemCondition.DEMO, reason="Import",
            actor_id=None,
        )

    _in_session(engine, system_change)

    intake, changed = _history(client, _headers(engine, betrieb), item_id)
    assert (intake["actorId"], intake["actorLabel"]) == (str(nobody), None)
    assert (changed["actorId"], changed["actorLabel"]) == (None, None)


def test_an_action_pr_7_does_not_show_is_left_out(client, engine):
    betrieb = _garage(client, engine)
    item_id = _car(engine, betrieb, actor_id=None)

    def alarm(session):
        record_audit_event(
            session, entity_type="stock_item", entity_id=item_id, tenant_id=uuid.UUID(betrieb),
            action="invoicing_gate_alarm", actor_id=None, reason="finance.invoice.issued against a car not bought",
        )
        session.commit()

    _in_session(engine, alarm)

    assert _kinds(_history(client, _headers(engine, betrieb), item_id)) == ["intake"]


def test_another_betriebs_car_is_404_the_technician_403_and_an_unlicensed_betrieb_404(client, engine):
    ours = _garage(client, engine, name="Garage Eigen AG")
    theirs = _garage(client, engine, name="Garage Fremd AG")
    their_car = _car(engine, theirs, actor_id=None)
    our_car = _car(engine, ours, actor_id=None)

    def get(headers, item_id):
        return client.get(f"/v1/inventory/stock-items/{item_id}/history", headers=headers)

    assert get(_headers(engine, ours), their_car).status_code == 404
    assert get(_headers(engine, ours), uuid.uuid4()).status_code == 404
    assert get(_headers(engine, ours, T), our_car).status_code == 403
    assert get(_headers(engine, ours, entitlements=set()), our_car).status_code == 404


# KAN-1265 PR 8a: the changes Stock already audits (Anto, 23.12.2026: every one shows, but reservations,
# Wagenbuch lines and listing-text edits), each with its facts and who made it.


def test_the_two_vin_corrections_name_the_vin_before_and_after_and_the_users_reason(client, db_session):
    """Driven through their writers: the booking under the configuration's corrected VIN (KAN-575),
    then «VIN korrigieren» over HTTP (KAN-557)."""

    from app.core.auth import decode_token_claims
    from tests.inventory.test_inventory_create_with_vin_is_pipeline import (
        OTHER_VIN,
        THIRD_VIN,
        VIN,
        _created_on_configuration,
        _set_configuration_vin,
    )
    from tests.inventory.test_inventory_purchase_promotes import _auth, _purchase, _token
    from tests.inventory.test_inventory_vin_correction import _manager

    token = _token(client)
    created = _created_on_configuration(client, db_session, token, configuration_vin=VIN)
    _set_configuration_vin(db_session, token, created["_configurationId"], OTHER_VIN)
    booked = _purchase(client, token, created)
    assert booked.status_code == 200, booked.text
    bought = booked.json()
    manager = _manager(db_session.get(StockItem, uuid.UUID(bought["id"])).tenant_id)
    corrected = client.post(
        f"/v1/inventory/stock-items/{bought['id']}/vin-correction",
        json={"newVin": THIRD_VIN, "reason": "Tippfehler"},
        headers=_auth(manager, **{"If-Match": str(bought["version"])}),
    )
    assert corrected.status_code == 200, corrected.text

    entries = [e for e in _history(client, _auth(token), bought["id"]) if e["kind"].startswith("vin_corrected")]

    assert _kinds(entries) == ["vin_corrected_at_purchase", "vin_corrected"]
    at_purchase, by_hand = entries
    assert (at_purchase["params"]["fromVin"], at_purchase["params"]["toVin"]) == (VIN, OTHER_VIN)
    assert (by_hand["params"]["fromVin"], by_hand["params"]["toVin"]) == (OTHER_VIN, THIRD_VIN)
    assert at_purchase["actorId"] == decode_token_claims(token)["sub"]
    assert by_hand["actorId"] == decode_token_claims(manager)["sub"]
    # Anto, 23.12.2026: «VIN korrigieren»'s reason shows; the booking's is a system code, never sent.
    assert (by_hand["params"]["reason"], at_purchase["params"]["reason"]) == ("Tippfehler", None)


def test_a_vehicle_merge_names_the_vin_the_car_has_after_it_and_no_user(client, db_session, engine):
    """Driven: the merge endpoint, then Stock's consumer of `vehicle.vehicle_mdm.merged`."""

    from tests.inventory.test_inventory_purchase_promotes import _auth
    from tests.vehicle.test_kan524_vehicle_merge import (
        SURVIVOR_VIN,
        _bought_with_configuration,
        _deliver_merged,
        _merge,
        _record,
        _token,
    )

    item, tenant_id = _bought_with_configuration(client, db_session)
    duplicate_id = uuid.UUID(item["vehicleId"])
    survivor = _record(db_session, SURVIVOR_VIN)
    token = _token(tenant_id)
    assert _merge(client, token, db_session, duplicate_id, survivor.id).status_code == 200
    _deliver_merged(engine, db_session, duplicate_id)

    merged = _history(client, _auth(token), item["id"])[-1]

    assert merged["kind"] == "vehicle_merged"
    assert (merged["params"]["fromVin"], merged["params"]["toVin"]) == (item["vin"], SURVIVOR_VIN)
    assert (merged["actorId"], merged["actorLabel"]) == (None, None)
    assert merged["params"]["reason"] is None  # the row's `vehicle_merged` is a system code
    assert "vehicleId" not in merged["params"] and "mergedVehicleId" not in merged["params"]


def test_konfiguration_zuordnen_names_the_configuration(client, engine):
    from app.inventory.services.stock_item import attach_configuration
    from tests.configuration_test_support import listing_configuration_id

    betrieb = _garage(client, engine)
    anna = _user(engine, betrieb, "Anna", "Meier")
    item_id = _car(engine, betrieb, actor_id=None)

    def attach(session):
        configuration_id = listing_configuration_id(session, uuid.UUID(betrieb), variant="Combi")
        item = attach_configuration(session, item=session.get(StockItem, item_id), configuration_id=configuration_id, actor_id=anna)
        return item.configuration_label

    label = _in_session(engine, attach)

    attached = _history(client, _headers(engine, betrieb), item_id)[-1]
    assert attached["kind"] == "configuration_attached"
    assert attached["params"]["configurationLabel"] == label and label
    assert attached["actorLabel"] == "Anna Meier"


def test_a_booking_against_the_contacts_vat_status_is_its_own_entry(client, engine):
    """The contact (a private person) is prefilled as not VAT-registered; the booking says it is."""

    betrieb = _garage(client, engine)
    marco = _user(engine, betrieb, "Marco", "Bernasconi")
    item_id = _car(engine, betrieb, actor_id=None)

    def book(session):
        item = session.get(StockItem, item_id)
        record_purchase(
            session, item=item, actor_id=marco,
            data=RecordPurchaseRequest(
                supplier_contact_id=supplier_contact(session, tenant_id=item.tenant_id, name="Peter Graf"),
                odometer_km=42_000, key_count=2, supplier_is_vat_registered=True, purchase_price=Decimal("20000.00"), purchase_date=dt.date(2026, 11, 2),
            ),
        )

    _in_session(engine, book)

    entries = _history(client, _headers(engine, betrieb), item_id)
    assert _kinds(entries) == ["intake", "purchase_booked", "supplier_vat_status_overridden"]
    overridden = entries[-1]
    assert overridden["params"]["supplierIsVatRegistered"] is True
    assert overridden["actorLabel"] == "Marco Bernasconi"


def _override(engine, item_id: uuid.UUID, *, actor_id: uuid.UUID, applicable: bool, reason: str) -> None:
    from app.inventory.schemas.purchase import NotionalInputTaxOverrideRequest
    from app.inventory.services.purchase import override_notional_input_tax

    _in_session(
        engine,
        lambda session: override_notional_input_tax(
            session, item=session.get(StockItem, item_id), actor_id=actor_id,
            data=NotionalInputTaxOverrideRequest(applicable=applicable, rate=Decimal("8.1") if applicable else None, reason=reason),
        ),
    )


def test_the_notional_input_tax_override_carries_its_amount_and_reason_and_the_amount_is_withheld_without_prices(
    client, engine
):
    betrieb = _garage(client, engine)
    manager = _manager(engine, betrieb)
    peter = _user(engine, betrieb, "Peter", "Keller")
    item_id = _car(engine, betrieb, actor_id=None)
    _buy(engine, item_id, actor_id=peter)
    _override(engine, item_id, actor_id=peter, applicable=True, reason="Satz korrigiert")
    reader = _headers(engine, betrieb, AccessRole.AUDITOR)

    def override() -> dict:
        return next(e for e in _history(client, reader, item_id) if e["kind"] == "notional_input_tax_override")

    entry = override()
    # 20,000 × 8.1 / 108.1
    assert entry["params"]["notionalInputTaxAmount"] == "1498.61"
    assert entry["params"]["notionalInputTaxApplicable"] is True
    assert entry["params"]["reason"] == "Satz korrigiert"
    assert entry["actorLabel"] == "Peter Keller"

    stored = _set(client, betrieb, manager, "auditor", "stock", may_read=True, with_prices=False)
    assert stored.status_code == 200, stored.text
    entry = override()
    assert entry["params"]["notionalInputTaxAmount"] is None
    assert entry["params"]["notionalInputTaxApplicable"] is True  # a fact, not a figure: the sentence stays «angepasst»
    assert entry["params"]["reason"] == "Satz korrigiert"


def test_an_override_to_no_notional_input_tax_says_it_was_switched_off_and_has_no_amount(client, engine):
    """Anto, 23.12.2026: it reads «Fiktiver Vorsteuerabzug entfernt», for every reader alike."""

    betrieb = _garage(client, engine)
    item_id = _car(engine, betrieb, actor_id=None)
    user = uuid.uuid4()
    _buy(engine, item_id, actor_id=user)
    _override(engine, item_id, actor_id=user, applicable=False, reason="Händler MWST-pflichtig")

    entry = _history(client, _headers(engine, betrieb), item_id)[-1]
    assert entry["kind"] == "notional_input_tax_override"
    assert entry["params"]["notionalInputTaxApplicable"] is False
    assert entry["params"]["notionalInputTaxAmount"] is None
    assert entry["params"]["reason"] == "Händler MWST-pflichtig"


def test_a_row_its_writer_cannot_have_written_is_not_shown(client, engine):
    """Seeded on purpose — no writer can produce these rows: a booking's `supplierIsVatRegistered` is a
    required bool, recorded as sent; a merged item has a record, so a VIN (or chassis number) after it.
    The Verlauf words neither without them, so such a row is left out rather than shown wrongly."""

    betrieb = _garage(client, engine)
    item_id = _car(engine, betrieb, actor_id=None)

    def seed(session):
        for action, after in (
            ("supplier_vat_status_overridden", {"supplierIsVatRegistered": None}),
            ("supplier_vat_status_overridden", {"supplierIsVatRegistered": "yes"}),
            ("vehicle_merged", {"vin": None, "mergedVehicleId": str(uuid.uuid4())}),
            ("supplier_vat_status_overridden", {"supplierIsVatRegistered": False}),
            ("vehicle_merged", {"vin": "WVWZZZ1KZAW000009"}),
        ):
            record_audit_event(session, entity_type="stock_item", entity_id=item_id, tenant_id=uuid.UUID(betrieb),
                               action=action, actor_id=None, before={"vin": None}, after=after)
        session.commit()

    _in_session(engine, seed)

    entries = _history(client, _headers(engine, betrieb), item_id)[1:]

    assert [(e["kind"], e["params"]["supplierIsVatRegistered"], e["params"]["toVin"]) for e in entries] == [
        ("supplier_vat_status_overridden", False, None),
        ("vehicle_merged", None, "WVWZZZ1KZAW000009"),
    ]


# KAN-1265 PR 9a-1: «Bestellung erfassen» (Anto, 24.12.2026).


def _order(client, headers, item_id, body: dict) -> None:
    version = client.get(f"/v1/inventory/stock-items/{item_id}", headers=headers).json()["version"]
    response = client.patch(
        f"/v1/inventory/stock-items/{item_id}/order", json=body, headers={**headers, "If-Match": str(version)}
    )
    assert response.status_code == 200, response.text


_ORDER_FACTS = ("supplierLabel", "fromSupplierLabel", "orderDate", "fromOrderDate", "expectedDelivery", "fromExpectedDelivery")


def _order_entries(client, headers, item_id) -> list[tuple]:
    return [
        (e["kind"], *(e["params"][key] for key in _ORDER_FACTS))
        for e in _history(client, headers, item_id)
        if e["kind"].startswith("order_")
    ]


def test_the_order_entries_carry_their_facts_before_and_after_and_the_user(client, engine):
    betrieb = _garage(client, engine)
    peter = _user(engine, betrieb, "Peter", "Keller")
    headers = _headers(engine, betrieb, user_id=peter)
    item_id = _car(engine, betrieb, actor_id=None)
    amag = _contact(engine, betrieb, "Marco Amag")
    emil = _contact(engine, betrieb, "Emil Frey")

    _order(client, headers, item_id, {"orderedFromContactId": str(amag), "expectedDelivery": "2027-01-25"})
    _order(client, headers, item_id, {"orderedFromContactId": str(emil), "orderDate": "2026-11-03"})
    _order(client, headers, item_id, {"orderDate": "2026-11-04", "expectedDelivery": "2027-02-08"})
    _order(client, headers, item_id, {"orderedFromContactId": None, "orderDate": None, "expectedDelivery": None})

    assert _order_entries(client, headers, item_id) == [
        ("order_recorded", "Marco Amag", None, None, None, "2027-01-25", None),
        ("order_supplier_changed", "Emil Frey", "Marco Amag", None, None, None, None),
        ("order_date_changed", None, None, "2026-11-03", None, None, None),
        ("order_date_changed", None, None, "2026-11-04", "2026-11-03", None, None),
        ("order_delivery_changed", None, None, None, None, "2027-02-08", "2027-01-25"),
        ("order_supplier_changed", None, "Emil Frey", None, None, None, None),
        ("order_date_changed", None, None, None, "2026-11-04", None, None),
        ("order_delivery_changed", None, None, None, None, None, "2027-02-08"),
    ]
    entry = next(e for e in _history(client, headers, item_id) if e["kind"] == "order_recorded")
    assert (entry["actorId"], entry["actorLabel"]) == (str(peter), "Peter Keller")


def test_an_order_names_its_supplier_as_contact_names_it_now_and_none_it_no_longer_has(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    amag = _contact(engine, betrieb, "Marco Amag")
    emil = _contact(engine, betrieb, "Emil Frey")
    _order(client, headers, item_id, {"orderedFromContactId": str(amag)})
    _order(client, headers, item_id, {"orderedFromContactId": str(emil)})

    survivor = _contact(engine, betrieb, "Marco Amag-Huber")
    _merge(engine, amag, into=survivor)

    def naming_a_contact_contact_no_longer_has(session):
        record_audit_event(
            session, entity_type="stock_item", entity_id=item_id, tenant_id=uuid.UUID(betrieb),
            action="order_supplier_changed", actor_id=None,
            before={"orderedFromContactId": str(uuid.uuid4()), "orderedFromLabel": "Alt AG"},
            after={"orderedFromContactId": str(emil), "orderedFromLabel": "Emil Frey"},
        )
        session.commit()

    _in_session(engine, naming_a_contact_contact_no_longer_has)

    # The rows' own copies of the names are never read.
    assert [(kind, to, before) for kind, to, before, *_ in _order_entries(client, headers, item_id)] == [
        ("order_recorded", "Marco Amag-Huber", None),
        ("order_supplier_changed", "Emil Frey", "Marco Amag-Huber"),
        ("order_supplier_changed", "Emil Frey", None),
    ]


def test_a_reader_without_prices_sees_the_order_entries_whole(client, engine):
    betrieb = _garage(client, engine)
    item_id = _car(engine, betrieb, actor_id=None)
    amag = _contact(engine, betrieb, "Marco Amag")
    _order(
        client, _headers(engine, betrieb), item_id,
        {"orderedFromContactId": str(amag), "orderDate": "2026-11-03", "expectedDelivery": "2027-01-25"},
    )
    manager = _manager(engine, betrieb)
    for module in ("stock", "sales"):
        stored = _set(client, betrieb, manager, "auditor", module, may_read=True, with_prices=False)
        assert stored.status_code == 200, stored.text

    assert _order_entries(client, _headers(engine, betrieb, AccessRole.AUDITOR), item_id) == [
        ("order_recorded", "Marco Amag", None, "2026-11-03", None, "2027-01-25", None),
    ]


def test_only_a_clear_is_a_removal_never_a_supplier_nobody_names_since(client, engine):
    """Anto, 23.12.2026: an erasure in Kontakte removes the name here too, so a contact Contact no longer
    names is named by nobody — and a supplier change says whether it cleared the supplier as its own
    fact (`supplierRemoved`), so a change whose new contact is gone never reads as a removal."""

    betrieb = _garage(client, engine)
    other = _garage(client, engine, name="Garage Anders AG")
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, actor_id=None)
    amag = _contact(engine, betrieb, "Marco Amag")
    emil = _contact(engine, betrieb, "Emil Frey")
    _order(client, headers, item_id, {"orderedFromContactId": str(amag)})
    _order(client, headers, item_id, {"orderedFromContactId": str(emil)})
    _order(client, headers, item_id, {"orderedFromContactId": None})
    # Merged into a contact outside the group: the chain names nobody here.
    _merge(engine, emil, into=_contact(engine, other, "Hans Fremd"))

    entries = [e for e in _history(client, headers, item_id) if e["kind"] == "order_supplier_changed"]

    assert [(e["params"]["supplierLabel"], e["params"]["fromSupplierLabel"], e["params"]["supplierRemoved"]) for e in entries] == [
        (None, "Marco Amag", False),
        (None, None, True),
    ]
