"""KAN-1376 (HO-02; slice H-1, H-1a, H-1b, H-4, A-1, A-4; ADR-408) — the deposit agreed on a contract.

A pending contract takes «Anzahlung» and «zahlbar bis»: free, never above «Zu bezahlen», judged
on every edit that moves either figure and again at «Vertrag bestätigen». Both freeze with the
signature, in its version row and in `sales.contract.confirmed`. After signing an amount is set
or raised in a row of its own beside the contract, under the handover's version. The amount is a
private figure, and a due day that has passed is marked on the Sales list. No money is recorded
and nothing waits for it. Postgres lane (ADR-011)."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import func, select, update

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, create_access_token
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import find_orphans, find_rows_in_state
from app.sales import reconciliation
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.deal import SalesDeal
from app.sales.services.deal_projection import upsert_deal_projection
from tests.append_only_support import assert_delete_refused, assert_update_refused
from tests.identity_support import create_user
from tests.platform.test_kan872_role_read_access import _betrieb, _manager, _set
from tests.platform.test_kan872_role_read_access import _headers as _role_headers
from tests.platform.test_user_deactivation import _as
from tests.postgres_only import POSTGRES_SQL
from tests.sales.test_sales_idempotency import (
    _confirmable_contract,
    _dealership,
    _invoiceable_contract,
    _with_address,
    app_sessions_on_the_test_engine,  # noqa: F401 - used by name
)
from tests.sales.test_sales_vehicle_changed_in_stock import (
    _deliver_last,
    _pending_contract_on,
    _reprice,
    _stock_item,
)
from tests.swiss_day_support import freeze_swiss_clock
from tests.token_support import dealer_group_of

pytestmark = pytest.mark.usefixtures("app_sessions_on_the_test_engine")

PAYABLE = Decimal("38000.00")  # the test car's price (test_sales_offer_refinements._stock_item)
FUTURE = "2031-05-31"


def _headers(tenant_id: uuid.UUID, group_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=group_id, roles=frozenset({AccessRole.SALES})
    )
    return {"Authorization": f"Bearer {token}"}


def _pending(db_session, betrieb: str | None = None, headers: dict[str, str] | None = None):
    """A priced contract with its buyer, and the headers of a seller of its Betrieb: of a fresh
    one, or of `betrieb`, whose own `headers` the caller brings."""

    dealership_id = uuid.UUID(betrieb) if betrieb else _dealership(db_session).id
    group_id = dealer_group_of(betrieb) if betrieb else uuid.uuid4()
    contract = _with_address(db_session, _confirmable_contract(db_session, dealership_id, group_id), group_id)
    assert contract.payable == PAYABLE
    return contract.id, headers or _headers(dealership_id, group_id)


def _read(client, contract_id, headers) -> dict:
    response = client.get(f"/v1/sales/contracts/{contract_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _call(client, method: str, path: str, contract_id, headers, **kwargs):
    """A change of the contract at the version it has now."""

    version = _read(client, contract_id, headers)["version"]
    return client.request(
        method, f"/v1/sales/contracts/{contract_id}{path}", headers={**headers, "If-Match": str(version)}, **kwargs
    )


def _patch(client, contract_id, headers, **body):
    return _call(client, "PATCH", "", contract_id, headers, json=body)


def _handover(client, contract_id, headers) -> dict:
    response = client.get(f"/v1/sales/contracts/{contract_id}/handover", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _agree(client, contract_id, headers, if_match: int, **body):
    return client.put(
        f"/v1/sales/contracts/{contract_id}/handover/deposit", headers={**headers, "If-Match": str(if_match)}, json=body
    )


def _reason(response) -> str:
    assert response.status_code == 422, response.text
    return response.json()["error"]["details"]["reason"]


def _signed(client, db_session, betrieb: str | None = None, headers: dict[str, str] | None = None, **deposit):
    contract_id, headers = _pending(db_session, betrieb, headers)
    if deposit:
        assert _patch(client, contract_id, headers, **deposit).status_code == 200
    signed = _call(client, "POST", "/confirm", contract_id, headers)
    assert signed.status_code == 200, signed.text
    return contract_id, headers


def _deal(client, contract_id, headers, **params) -> dict:
    page = client.get("/v1/sales/deals", headers=headers, params=params).json()
    return next(item for item in page["items"] if item["contractId"] == str(contract_id))


# --- before signing ----------------------------------------------------------------------------


def test_a_pending_contract_takes_a_deposit_and_its_due_day(client, db_session):
    contract_id, headers = _pending(db_session)
    before = _read(client, contract_id, headers)
    assert (before["depositAmount"], before["depositDueDate"]) == (None, None)

    saved = _patch(client, contract_id, headers, depositAmount="5000.00", depositDueDate=FUTURE)
    assert saved.status_code == 200, saved.text
    assert (saved.json()["depositAmount"], saved.json()["depositDueDate"]) == ("5000.00", FUTURE)
    assert saved.json()["version"] == before["version"] + 1
    assert saved.json()["payable"] == before["payable"], "a deposit is no price: nothing is deducted"
    assert _read(client, contract_id, headers)["depositAmount"] == "5000.00"
    row = _deal(client, contract_id, headers)
    assert (row["depositAmount"], row["depositDueDate"], row["depositOverdue"]) == ("5000.00", FUTURE, False)

    # The amount alone, up to the whole of «Zu bezahlen»; the day stays.
    whole = _patch(client, contract_id, headers, depositAmount=str(PAYABLE))
    assert whole.status_code == 200 and whole.json()["depositDueDate"] == FUTURE

    # No amount, no day: taking the amount off takes the day with it.
    cleared = _patch(client, contract_id, headers, depositAmount=None)
    assert cleared.status_code == 200, cleared.text
    assert (cleared.json()["depositAmount"], cleared.json()["depositDueDate"]) == (None, None)


def test_a_deposit_is_positive_within_payable_and_its_day_needs_an_amount(client, db_session):
    contract_id, headers = _pending(db_session)

    above = _patch(client, contract_id, headers, depositAmount="38000.01")
    assert _reason(above) == "deposit_above_payable"
    assert above.json()["error"]["details"]["payable"] == "38000.00"
    assert _patch(client, contract_id, headers, depositAmount="0").status_code == 422
    assert _patch(client, contract_id, headers, depositAmount="-1").status_code == 422
    assert _reason(_patch(client, contract_id, headers, depositDueDate=FUTURE)) == "deposit_due_date_without_amount"
    both = _patch(client, contract_id, headers, depositAmount=None, depositDueDate=FUTURE)
    assert _reason(both) == "deposit_due_date_without_amount"

    unchanged = _read(client, contract_id, headers)
    assert (unchanged["depositAmount"], unchanged["depositDueDate"]) == (None, None)


def test_the_due_day_is_not_before_today_in_switzerland(client, db_session, monkeypatch):
    today = freeze_swiss_clock(monkeypatch)
    contract_id, headers = _pending(db_session)
    yesterday = (today - dt.timedelta(days=1)).isoformat()

    past = _patch(client, contract_id, headers, depositAmount="5000.00", depositDueDate=yesterday)
    assert _reason(past) == "deposit_due_date_past"
    due_today = _patch(client, contract_id, headers, depositAmount="5000.00", depositDueDate=today.isoformat())
    assert due_today.status_code == 200, due_today.text

    # The day passes while the contract is still open: another edit is not held back by it, but the
    # signature is (below), and so is a new amount.
    freeze_swiss_clock(monkeypatch, dt.datetime(2031, 4, 10, 12, tzinfo=dt.UTC))
    assert _patch(client, contract_id, headers, discountType="amount", discountValue="100.00").status_code == 200
    assert _reason(_patch(client, contract_id, headers, depositAmount="6000.00")) == "deposit_due_date_past"


def test_where_nothing_is_left_to_pay_a_deposit_is_refused(client, db_session):
    contract_id, headers = _pending(db_session)
    removed = _patch(client, contract_id, headers, vehicleSource=None)
    assert removed.status_code == 200 and removed.json()["payable"] is None
    assert _reason(_patch(client, contract_id, headers, depositAmount="100.00")) == "deposit_above_payable"

    even, even_headers = _pending(db_session)
    traded = _call(
        client, "POST", "/trade-in", even, even_headers,
        json={"vin": "WVWZZZ1KZAW444444", "vehicleLabel": "Opel Corsa", "finalOffer": str(PAYABLE)},
    )
    assert traded.status_code == 200 and Decimal(traded.json()["payable"]) == 0
    assert _reason(_patch(client, even, even_headers, depositAmount="0.05")) == "deposit_above_payable"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("PATCH", "", {"discountType": "amount", "discountValue": "9000.00"}),
        ("PATCH", "", {"vehicleSource": None}),
        ("POST", "/trade-in", {"vin": "WVWZZZ1KZAW444444", "vehicleLabel": "Opel Corsa", "finalOffer": "9000.00"}),
    ],
    ids=["price", "car", "trade-in"],
)
def test_an_edit_that_brings_payable_below_the_deposit_is_refused_and_writes_nothing(
    client, db_session, method, path, body
):
    contract_id, headers = _pending(db_session)
    before = _patch(client, contract_id, headers, depositAmount="30000.00", depositDueDate=FUTURE).json()

    refused = _call(client, method, path, contract_id, headers, json=body)
    assert _reason(refused) == "deposit_above_payable"
    assert _read(client, contract_id, headers) == before

    # The same edit with the deposit brought down (or off) in one step goes through.
    assert _patch(client, contract_id, headers, depositAmount=None).status_code == 200
    assert _call(client, method, path, contract_id, headers, json=body).status_code == 200


def test_taking_an_accessory_off_below_the_deposit_is_refused(client, db_session):
    contract_id, headers = _pending(db_session)
    accessories = [{"code": "HOOK", "label": "Anhängerkupplung", "unitPrice": "1500.00"}]
    added = _call(client, "PUT", "/line-items", contract_id, headers, json={"accessories": accessories})
    assert added.status_code == 200 and Decimal(added.json()["payable"]) == PAYABLE + 1500
    assert _patch(client, contract_id, headers, depositAmount="39500.00").status_code == 200

    refused = _call(client, "PUT", "/line-items", contract_id, headers, json={"accessories": []})
    assert _reason(refused) == "deposit_above_payable"
    lines = client.get(f"/v1/sales/contracts/{contract_id}/line-items", headers=headers).json()["items"]
    assert [line["code"] for line in lines] == ["HOOK"]


def test_taking_over_a_cheaper_stock_price_below_the_deposit_is_refused(client, db_session):
    """«Aktualisieren» re-prices the contract from the stock car (KAN-553)."""

    dealership = _dealership(db_session)
    car = _stock_item(db_session, dealership.id)
    contract_id = _pending_contract_on(db_session, dealership.id, car).id
    headers = _headers(dealership.id, uuid.uuid4())
    before = _patch(client, contract_id, headers, depositAmount="37000.00")
    assert before.status_code == 200, before.text
    _reprice(db_session, car, "36000.00")
    _deliver_last(db_session, car.id)

    refused = _call(client, "POST", "/vehicle-refresh", contract_id, headers)
    assert _reason(refused) == "deposit_above_payable"
    read = _read(client, contract_id, headers)
    assert read["payable"] == before.json()["payable"] and read["vehicleChangedAt"] is not None
    assert _patch(client, contract_id, headers, depositAmount="36800.00").status_code == 200
    assert _call(client, "POST", "/vehicle-refresh", contract_id, headers).json()["payable"] == "36800.00"


def test_a_price_and_a_deposit_sent_together_are_judged_together(client, db_session):
    contract_id, headers = _pending(db_session)
    assert _patch(client, contract_id, headers, depositAmount="38000.00").status_code == 200
    together = _patch(
        client, contract_id, headers, discountType="amount", discountValue="9000.00", depositAmount="29000.00"
    )
    assert together.status_code == 200, together.text
    assert (together.json()["payable"], together.json()["depositAmount"]) == ("29000.00", "29000.00")


def test_a_discount_larger_than_the_price_is_refused_as_that_not_as_the_deposit(client, db_session):
    """KAN-1328 (ADR-435) beside the deposit's limit: the refusal names the figure the seller typed.
    One within the price that leaves less than the deposit is still the deposit's refusal."""

    contract_id, headers = _pending(db_session)
    assert _patch(client, contract_id, headers, depositAmount="5000.00").status_code == 200
    before = _read(client, contract_id, headers)

    for discount in ({"discountType": "amount", "discountValue": "38000.01"}, {"discountType": "percent", "discountValue": "101"}):
        assert _reason(_patch(client, contract_id, headers, **discount)) == "discount_exceeds_price"
    within = _patch(client, contract_id, headers, discountType="amount", discountValue="33000.01")
    assert _reason(within) == "deposit_above_payable"
    assert _read(client, contract_id, headers) == before
    assert _patch(client, contract_id, headers, discountType="amount", discountValue="33000.00").status_code == 200


def test_a_leasing_contract_keeps_its_down_payment_beside_a_deposit(client, db_session):
    contract_id, headers = _pending(db_session)
    leasing = {"leasingDownPayment": "8000.00", "leasingTermMonths": 48, "leasingKmPerYear": 15000}
    assert _patch(client, contract_id, headers, **leasing).status_code == 200
    both = _patch(client, contract_id, headers, depositAmount="2000.00", depositDueDate=FUTURE).json()
    assert (both["financing"], both["leasingDownPayment"], both["depositAmount"]) == ("leasing", "8000.00", "2000.00")

    assert _call(client, "POST", "/confirm", contract_id, headers).status_code == 200
    pricing = client.get(f"/v1/sales/contracts/{contract_id}/versions", headers=headers).json()["items"][0]["pricing"]
    assert (pricing["leasingDownPayment"], pricing["depositAmount"]) == ("8000.00", "2000.00")


# --- signing -----------------------------------------------------------------------------------


def _confirmed_payload(db_session, contract_id) -> dict:
    return db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.aggregate_id == contract_id, OutboxMessage.event_type == "sales.contract.confirmed"
        )
    ).one().payload


def test_the_limit_and_the_day_are_judged_again_before_stock_is_asked(client, db_session):
    contract_id, headers = _pending(db_session)
    held = db_session.get(SalesContract, contract_id).reservation_id
    for wrong, reason in (
        ({"deposit_amount": Decimal("38000.05"), "deposit_due_date": None}, "deposit_above_payable"),
        ({"deposit_amount": Decimal("100.00"), "deposit_due_date": dt.date(2020, 1, 1)}, "deposit_due_date_past"),
    ):
        db_session.execute(update(SalesContract).where(SalesContract.id == contract_id).values(**wrong))
        db_session.commit()
        assert _reason(_call(client, "POST", "/confirm", contract_id, headers)) == reason

    db_session.expire_all()
    contract = db_session.get(SalesContract, contract_id)
    assert held is not None and (contract.status, contract.reservation_id) == (ContractStatus.PENDING, held)
    reserved = db_session.scalar(
        select(func.count()).where(OutboxMessage.event_type == "inventory.stock_item.reserved")
    )
    assert reserved == 1  # by the creation (KAN-1588)


def test_both_figures_freeze_with_the_signature(client, db_session):
    contract_id, headers = _signed(client, db_session, depositAmount="5000.00", depositDueDate=FUTURE)

    version = client.get(f"/v1/sales/contracts/{contract_id}/versions", headers=headers).json()["items"][0]
    assert version["kind"] == "confirmed"
    assert (version["pricing"]["depositAmount"], version["pricing"]["depositDueDate"]) == ("5000.00", FUTURE)
    assert _confirmed_payload(db_session, contract_id)["deposit"] == {"amount": "5000.00", "dueDate": FUTURE}

    frozen = _patch(client, contract_id, headers, depositAmount="6000.00")
    assert frozen.status_code == 409
    assert frozen.json()["error"]["details"]["reason"] == "contract_not_pending"
    assert _read(client, contract_id, headers)["depositAmount"] == "5000.00"
    handover = _handover(client, contract_id, headers)
    assert (handover["depositAmount"], handover["depositDueDate"], handover["version"]) == ("5000.00", FUTURE, 0)
    assert (handover["depositAgreedAt"], handover["depositAgreedByLabel"]) == (None, None)


def test_a_contract_signed_without_a_deposit_says_so_in_its_event(client, db_session):
    contract_id, headers = _signed(client, db_session)
    payload = _confirmed_payload(db_session, contract_id)
    assert "deposit" in payload and payload["deposit"] is None
    assert _handover(client, contract_id, headers)["depositAmount"] is None


# --- after signing -----------------------------------------------------------------------------


def test_after_signing_a_higher_amount_is_agreed_beside_the_signed_one(client, db_session, engine):
    from app.sales.models.contract_deposit_agreement import SalesContractDepositAgreement

    betrieb = _betrieb(client, engine)
    seller = create_user(client, betrieb, firstName="Sara", lastName="Seller")
    contract_id, headers = _signed(
        client, db_session, betrieb, _as(seller), depositAmount="5000.00", depositDueDate=FUTURE
    )
    before = _read(client, contract_id, headers)
    events = db_session.scalar(select(func.count()).select_from(OutboxMessage))

    agreed = _agree(client, contract_id, headers, 0, depositAmount="8000.00", depositDueDate="2031-06-30")
    assert agreed.status_code == 200, agreed.text
    body = agreed.json()
    assert (body["depositAmount"], body["depositDueDate"], body["version"]) == ("8000.00", "2031-06-30", 1)
    assert body["depositAgreedByLabel"] == "Sara Seller" and body["depositAgreedAt"] is not None
    assert body == _handover(client, contract_id, headers)

    # The signed contract is what it was, to the version; the list asks for the new amount.
    assert _read(client, contract_id, headers) == before
    row = _deal(client, contract_id, headers)
    assert (row["depositAmount"], row["depositDueDate"]) == ("8000.00", "2031-06-30")
    # A request for money is no fact to publish (ADR-408 (3)).
    assert db_session.scalar(select(func.count()).select_from(OutboxMessage)) == events

    # Each change is a row; the same figures again are none, and move no version.
    again = _agree(client, contract_id, headers, 1, depositAmount="8000.00", depositDueDate="2031-06-30")
    assert again.status_code == 200 and again.json()["version"] == 1
    assert _agree(client, contract_id, headers, 1, depositAmount="38000.00").json()["version"] == 2
    rows = db_session.scalars(
        select(SalesContractDepositAgreement)
        .where(SalesContractDepositAgreement.contract_id == contract_id)
        .order_by(SalesContractDepositAgreement.agreed_at)
    ).all()
    assert [(r.amount, r.due_date) for r in rows] == [
        (Decimal("8000.00"), dt.date(2031, 6, 30)), (Decimal("38000.00"), None)
    ]
    assert {r.agreed_by for r in rows} == {uuid.UUID(seller["id"])}

    audit = db_session.scalars(
        select(AuditEvent)
        .where(AuditEvent.entity_id == contract_id, AuditEvent.action == "handover_deposit_agreed")
        .order_by(AuditEvent.id)
    ).all()
    assert audit[0].before == {"depositAmount": "5000.00", "depositDueDate": FUTURE}
    assert audit[0].after == {"depositAmount": "8000.00", "depositDueDate": "2031-06-30"}


def test_an_agreement_after_signing_stays_between_the_signed_amount_and_payable(client, db_session):
    contract_id, headers = _signed(client, db_session, depositAmount="5000.00")

    above = _agree(client, contract_id, headers, 0, depositAmount="38000.05")
    assert _reason(above) == "deposit_above_payable"
    below = _agree(client, contract_id, headers, 0, depositAmount="4999.95")
    assert _reason(below) == "deposit_below_signed"
    assert below.json()["error"]["details"]["signedAmount"] == "5000.00"
    past = _agree(client, contract_id, headers, 0, depositAmount="6000.00", depositDueDate="2020-01-01")
    assert _reason(past) == "deposit_due_date_past"
    assert _agree(client, contract_id, headers, 0, depositAmount="0").status_code == 422
    assert _handover(client, contract_id, headers)["version"] == 0

    # A slip of the pen after signing is put right, down to what was signed and no lower.
    assert _agree(client, contract_id, headers, 0, depositAmount="30000.00").status_code == 200
    assert _agree(client, contract_id, headers, 1, depositAmount="5000.00").status_code == 200


def test_a_contract_signed_without_a_deposit_can_still_agree_one(client, db_session):
    contract_id, headers = _signed(client, db_session)
    agreed = _agree(client, contract_id, headers, 0, depositAmount="3000.00", depositDueDate=FUTURE)
    assert agreed.status_code == 200, agreed.text
    assert _read(client, contract_id, headers)["depositAmount"] is None


def test_the_agreement_and_the_appointment_share_one_version(client, db_session):
    contract_id, headers = _signed(client, db_session)
    path = f"/v1/sales/contracts/{contract_id}/handover"
    day = client.put(path, headers={**headers, "If-Match": "0"}, json={"deliveryDate": "2031-06-15"})
    assert day.status_code == 200, day.text

    stale = _agree(client, contract_id, headers, 0, depositAmount="3000.00")
    assert stale.status_code == 409 and stale.json()["error"]["details"]["currentVersion"] == 1
    agreed = _agree(client, contract_id, headers, 1, depositAmount="3000.00")
    assert agreed.status_code == 200
    assert (agreed.json()["deliveryDate"], agreed.json()["version"]) == ("2031-06-15", 2)
    # Moving the day leaves the deposit.
    moved = client.put(path, headers={**headers, "If-Match": "2"}, json={"deliveryDate": "2031-06-16"}).json()
    assert (moved["depositAmount"], moved["version"]) == ("3000.00", 3)
    unconditional = client.put(f"{path}/deposit", headers=headers, json={"depositAmount": "4000.00"})
    assert unconditional.status_code == 400, "a versioned write needs If-Match"


def test_an_unsigned_a_cancelled_and_another_betriebs_contract_refuse_an_agreement(client, db_session):
    pending, pending_headers = _pending(db_session)
    refused = _agree(client, pending, pending_headers, 0, depositAmount="3000.00")
    assert refused.status_code == 409
    assert refused.json()["error"]["details"]["reason"] == "contract_not_signed"

    contract_id, headers = _signed(client, db_session)
    stranger = _headers(_dealership(db_session).id, uuid.uuid4())
    assert _agree(client, contract_id, stranger, 0, depositAmount="3000.00").status_code == 404
    assert _call(client, "POST", "/cancel", contract_id, headers, json={"reason": "Kunde tritt zurück"}).status_code == 200
    cancelled = _agree(client, contract_id, headers, 0, depositAmount="3000.00")
    assert cancelled.status_code == 409


@POSTGRES_SQL
def test_an_agreement_is_never_rewritten(client, db_session, engine):
    from app.sales.models.contract_deposit_agreement import SalesContractDepositAgreement

    contract_id, headers = _signed(client, db_session)
    assert _agree(client, contract_id, headers, 0, depositAmount="3000.00").status_code == 200
    row = db_session.scalars(
        select(SalesContractDepositAgreement).where(SalesContractDepositAgreement.contract_id == contract_id)
    ).one()
    row_id = row.id
    db_session.commit()
    assert_update_refused(engine, "sales_contract_deposit_agreement", row_id, "amount", 1)
    assert_delete_refused(engine, "sales_contract_deposit_agreement", row_id)


# --- who sees it -------------------------------------------------------------------------------


def test_a_role_reading_sales_without_prices_never_sees_the_amount(client, db_session, engine):
    betrieb = _betrieb(client, engine)
    manager = _manager(engine, betrieb)
    reader = _role_headers(engine, betrieb, AccessRole.AUDITOR)
    contract_id, headers = _signed(
        client, db_session, betrieb, manager, depositAmount="5000.00", depositDueDate=FUTURE
    )
    assert _agree(client, contract_id, headers, 0, depositAmount="8000.00", depositDueDate=FUTURE).status_code == 200

    def amounts(who) -> list:
        versions = client.get(f"/v1/sales/contracts/{contract_id}/versions", headers=who).json()["items"]
        return [
            _read(client, contract_id, who)["depositAmount"], _handover(client, contract_id, who)["depositAmount"],
            _deal(client, contract_id, who)["depositAmount"], versions[0]["pricing"]["depositAmount"],
        ]

    assert amounts(reader) == ["5000.00", "8000.00", "8000.00", "5000.00"]
    assert _set(client, betrieb, manager, "auditor", "sales", may_read=True, with_prices=False).status_code == 200
    assert amounts(reader) == [None] * 4
    # The day is no figure; the list neither sorts nor filters by what it withholds (ADR-370).
    assert _handover(client, contract_id, reader)["depositDueDate"] == FUTURE
    for query in ("sort=depositAmount:asc", "filter=depositAmount:atLeast:1"):
        refused = client.get(f"/v1/sales/deals?{query}", headers=reader)
        assert _reason(refused) == "field_withheld", query
    assert client.get("/v1/sales/deals?filter=depositOverdue:is:false", headers=reader).status_code == 200


def test_a_role_without_prices_reads_that_a_deposit_is_agreed_though_it_has_no_due_day(
    client, db_session, engine
):
    betrieb = _betrieb(client, engine)
    manager = _manager(engine, betrieb)
    reader = _role_headers(engine, betrieb, AccessRole.AUDITOR)
    agreed, _headers_of_agreed = _signed(client, db_session, betrieb, manager, depositAmount="5000.00")
    without, _headers_of_without = _signed(client, db_session, betrieb, manager)
    assert _set(client, betrieb, manager, "auditor", "sales", may_read=True, with_prices=False).status_code == 200

    read = _handover(client, agreed, reader)
    assert (read["depositAgreed"], read["depositAmount"], read["depositDueDate"]) == (True, None, None)
    assert _handover(client, without, reader)["depositAgreed"] is False


# --- the overdue mark --------------------------------------------------------------------------


def test_the_view_uebergaben_marks_a_deposit_past_its_due_day(client, db_session, monkeypatch):
    today = dt.date(2031, 3, 29)
    dealership_id, group_id = _dealership(db_session).id, uuid.uuid4()
    headers = _headers(dealership_id, group_id)
    monkeypatch.setattr("app.sales.models.deal._swiss_today", lambda: today)
    monkeypatch.setattr("app.sales.services.contract_deposit.swiss_today", lambda: today)

    def deal(status: ContractStatus, amount: str | None, due: dt.date | None) -> str:
        contract = _confirmable_contract(db_session, dealership_id, group_id)
        contract.status = status
        contract.deposit_amount = Decimal(amount) if amount else None
        contract.deposit_due_date = due
        upsert_deal_projection(db_session, contract=contract)
        db_session.commit()
        return str(contract.id)

    yesterday = today - dt.timedelta(days=1)
    late = deal(ContractStatus.CONFIRMED, "5000.00", yesterday)
    late_invoiced = deal(ContractStatus.INVOICED, "5000.00", yesterday)
    due_today = deal(ContractStatus.CONFIRMED, "5000.00", today)
    without_a_day = deal(ContractStatus.CONFIRMED, "5000.00", None)
    without = deal(ContractStatus.CONFIRMED, None, None)
    unsigned = deal(ContractStatus.PENDING, "5000.00", yesterday)

    page = client.get("/v1/sales/deals", headers=headers, params={"handovers": "true"}).json()["items"]
    marks = {item["contractId"]: item["depositOverdue"] for item in page}
    assert marks == {late: True, late_invoiced: True, due_today: False, without_a_day: False, without: False}
    assert _deal(client, unsigned, headers)["depositOverdue"] is False, "nothing is agreed before the signature"

    def filtered(predicate: str) -> set[str]:
        response = client.get("/v1/sales/deals", headers=headers, params={"filter": predicate, "handovers": "true"})
        assert response.status_code == 200, response.text
        return {item["contractId"] for item in response.json()["items"]}

    assert filtered("depositOverdue:is:true") == {late, late_invoiced}
    assert filtered("depositOverdue:is:false") == {due_today, without_a_day, without}
    assert filtered(f"depositDueDate:before:{today.isoformat()}") == {late, late_invoiced}
    first = client.get("/v1/sales/deals", headers=headers, params={"sort": "depositOverdue:desc", "limit": 1}).json()
    assert first["items"][0]["contractId"] in {late, late_invoiced} and first["nextCursor"]
    assert client.get(f"/v1/sales/contracts/{late}/handover", headers=headers).json()["depositOverdue"] is True
    assert client.get(f"/v1/sales/contracts/{due_today}/handover", headers=headers).json()["depositOverdue"] is False

    # A new day agreed after signing takes the mark off.
    assert _agree(client, late, headers, 0, depositAmount="5000.00", depositDueDate=today.isoformat()).status_code == 200
    assert filtered("depositOverdue:is:true") == {late_invoiced}


def test_nothing_waits_for_the_deposit(client, db_session, engine, monkeypatch):
    """H-4: with its deposit overdue, a contract's appointment is set, its invoice requested and it is
    cancelled as any other."""

    dealership_id, group_id = _dealership(db_session).id, uuid.uuid4()
    headers = _headers(dealership_id, group_id)
    bought = _invoiceable_contract(db_session, engine, dealership_id, group_id).id  # its car: no invoice before
    assert _agree(client, bought, headers, 0, depositAmount="5000.00", depositDueDate=FUTURE).status_code == 200
    given_up, its_headers = _signed(client, db_session, depositAmount="5000.00", depositDueDate=FUTURE)

    monkeypatch.setattr("app.sales.models.deal._swiss_today", lambda: dt.date(2032, 1, 1))
    monkeypatch.setattr("app.sales.services.contract_deposit.swiss_today", lambda: dt.date(2032, 1, 1))
    for contract_id, seller in ((bought, headers), (given_up, its_headers)):
        assert _deal(client, contract_id, seller)["depositOverdue"] is True
        assert _handover(client, contract_id, seller)["depositOverdue"] is True

    day = client.put(
        f"/v1/sales/contracts/{bought}/handover", headers={**headers, "If-Match": "1"}, json={"deliveryDate": "2032-01-02"}
    )
    assert day.status_code == 200, day.text
    invoice = _call(client, "POST", "/request-invoice", bought, headers)
    assert invoice.status_code == 200, invoice.text
    cancelled = _call(client, "POST", "/cancel", given_up, its_headers, json={"reason": "Kunde zurückgetreten"})
    assert (cancelled.status_code, cancelled.json().get("status")) == (200, "cancelled"), cancelled.text


# --- the nightly check -------------------------------------------------------------------------


def test_reconciliation_holds_the_list_row_to_the_agreed_deposit(client, db_session):
    contract_id, headers = _signed(client, db_session, depositAmount="5000.00", depositDueDate=FUTURE)
    deal_id = uuid.UUID(_deal(client, contract_id, headers)["id"])

    def reported() -> bool:
        db_session.expire_all()
        checks = reconciliation.deal_row_checks()
        return any((deal_id, deal_id) in find_rows_in_state(db_session, check) for check in checks)

    def write(**values) -> None:
        db_session.execute(update(SalesDeal).where(SalesDeal.id == deal_id).values(**values))
        db_session.commit()

    assert reported() is False
    write(deposit_amount=Decimal("1.00"))
    assert reported() is True
    # Agreed anew without a day: the row follows the agreement whole, never the signed day.
    assert _agree(client, contract_id, headers, 0, depositAmount="6000.00").status_code == 200
    assert reported() is False
    write(deposit_due_date=dt.date(2031, 5, 31))
    assert reported() is True


def test_a_cancelled_contract_hands_its_row_back_without_the_deposit(client, db_session):
    contract_id, headers = _signed(client, db_session, depositAmount="5000.00", depositDueDate=FUTURE)
    deal_id = uuid.UUID(_deal(client, contract_id, headers)["id"])
    assert _call(client, "POST", "/cancel", contract_id, headers, json={"reason": "Kunde tritt zurück"}).status_code == 200
    db_session.expire_all()
    deal = db_session.get(SalesDeal, deal_id)
    assert (deal.entity_type, deal.deposit_amount, deal.deposit_due_date) == ("offer", None, None)
    checks = reconciliation.deal_row_checks()
    assert all((deal_id, deal_id) not in find_rows_in_state(db_session, check) for check in checks)


def test_reconciliation_reports_an_agreement_of_no_contract_and_by_nobody(db_session):
    from app.sales.models.contract_deposit_agreement import SalesContractDepositAgreement

    stray = SalesContractDepositAgreement(
        tenant_id=_dealership(db_session).id, contract_id=uuid.uuid4(), amount=Decimal("100.00"), agreed_by=uuid.uuid4()
    )
    db_session.add(stray)
    db_session.commit()
    label = "sales_contract_deposit_agreement names no contract of its dealership"
    check = next(c for c in reconciliation.CHECKS if c.label == label)
    assert (stray.id, stray.id) in find_rows_in_state(db_session, check)
    by = next(c for c in reconciliation.CHECKS if c.label == "sales_contract_deposit_agreement.agreed_by -> user.id")
    assert (stray.id, stray.agreed_by) in find_orphans(db_session, by)
