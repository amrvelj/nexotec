"""KAN-1566 (UIR-37; PRD Sales v2 FR-S-33): «Eintausch ist da» on a confirmed contract.

One click notes it, a seller's note can be taken back, «Rechnung anfordern» notes it at the latest and
refuses nothing for it. Each write is audited and publishes one fact without a person or an amount.
Postgres lane (ADR-011).
"""

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, create_access_token
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import find_orphans
from app.sales import reconciliation
from app.sales.models.contract import ContractStatus, TradeInReceivedSource
from app.sales.services import trade_in_arrival
from tests.identapi_support import make_user
from tests.migration_support import migrated_copy, run_alembic
from tests.postgres_only import POSTGRES_SQL
from tests.sales.test_sales_idempotency import _dealership, _invoiceable_contract

_RECEIVED = "sales.contract.trade_in_received"
_TAKEN_BACK = "sales.contract.trade_in_received_taken_back"
_TRADE_IN = "VW Golf 1.5 TSI"


class Deal:
    """A signed contract with a trade-in, and the seller who works on it."""

    def __init__(self, client, db, engine, *, role: AccessRole = AccessRole.SALES, trade_in: bool = True):
        self.client, self.db, self.group_id = client, db, uuid.uuid4()
        self.dealership = _dealership(db)
        self.seller = make_user(db, tenant_id=self.dealership.id, first_name="Maria", last_name="Verkauf")
        self.contract = _invoiceable_contract(db, engine, self.dealership.id, self.group_id)
        if trade_in:
            self.contract.trade_in_label, self.contract.trade_in_vin = _TRADE_IN, "WVWZZZCDZMW000001"
        self.contract.owner_user_id = self.seller.id
        db.commit()
        self.headers = self.headers_of(self.dealership.id, role)

    def headers_of(self, tenant_id: uuid.UUID, role: AccessRole = AccessRole.SALES) -> dict[str, str]:
        token = create_access_token(
            user_id=self.seller.id, tenant_id=tenant_id, group_id=self.group_id, roles=frozenset({role})
        )
        return {"Authorization": f"Bearer {token}"}

    def post(self, action: str, *, version: int | None = None, headers: dict[str, str] | None = None):
        self.db.expire_all()
        version = self.contract.version if version is None else version
        return self.client.post(
            f"/v1/sales/contracts/{self.contract.id}/{action}",
            headers={**(headers or self.headers), "If-Match": str(version)},
        )

    def ok(self, action: str) -> dict:
        response = self.post(action)
        assert response.status_code == 200, response.text
        self.db.expire_all()
        return response.json()

    def refused(self, action: str) -> dict:
        """A refusal's details; it wrote nothing: neither the version, nor a fact, nor an audit row."""

        self.db.expire_all()
        before = (self.contract.version, len(self.facts()), len(self.audited()))
        response = self.post(action)
        assert response.status_code == 409, response.text
        self.db.expire_all()
        assert (self.contract.version, len(self.facts()), len(self.audited())) == before
        return response.json()["error"]["details"]

    def facts(self) -> list[OutboxMessage]:
        self.db.expire_all()
        return list(
            self.db.scalars(
                select(OutboxMessage)
                .where(OutboxMessage.aggregate_id == self.contract.id, OutboxMessage.event_type.in_([_RECEIVED, _TAKEN_BACK]))
                .order_by(OutboxMessage.occurred_at, OutboxMessage.id)
            )
        )

    def audited(self) -> list[AuditEvent]:
        return list(
            self.db.scalars(
                select(AuditEvent)
                .where(AuditEvent.entity_id == self.contract.id, AuditEvent.action.like("trade_in_received%"))
                .order_by(AuditEvent.id)
            )
        )


@pytest.fixture()
def deal(client, db_session, engine) -> Deal:
    return Deal(client, db_session, engine)


def test_the_click_notes_since_when_and_by_whom_and_a_reload_says_the_same(deal):
    version = deal.contract.version

    noted = deal.ok("trade-in-received")

    assert noted["tradeInReceivedByLabel"] == "Maria Verkauf"
    assert noted["tradeInReceivedSource"] == "seller"
    assert noted["version"] == version + 1 and noted["status"] == "confirmed"
    age = dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(noted["tradeInReceivedAt"])
    assert dt.timedelta(0) <= age < dt.timedelta(minutes=5)
    reloaded = deal.client.get(f"/v1/sales/contracts/{deal.contract.id}", headers=deal.headers).json()
    assert {key: reloaded[key] for key in reloaded if key.startswith("tradeInReceived")} == {
        "tradeInReceivedAt": noted["tradeInReceivedAt"],
        "tradeInReceivedByLabel": "Maria Verkauf",
        "tradeInReceivedSource": "seller",
    }
    assert deal.contract.trade_in_received_by == deal.seller.id


def test_the_fact_names_the_car_the_day_and_how_but_no_person_and_no_amount(deal):
    deal.ok("trade-in-received")

    [fact] = deal.facts()
    assert fact.event_type == _RECEIVED and fact.tenant_id == deal.dealership.id
    contract = deal.contract
    assert fact.payload == {
        "contractId": str(contract.id),
        "contractNumber": contract.contract_number,
        "reopenCount": 0,
        "contactId": str(contract.contact_id),
        "ownerUserId": str(deal.seller.id),
        "receivedOn": contract.trade_in_received_at.astimezone(ZoneInfo("Europe/Zurich")).date().isoformat(),
        "source": "seller",
        "vehicleLabel": _TRADE_IN,
    }
    [row] = deal.audited()
    assert row.actor_id == deal.seller.id and row.action == "trade_in_received"


def test_a_click_shortly_after_midnight_counts_for_the_new_swiss_day(deal, monkeypatch):
    # 22:30 UTC in summer is half past midnight in Switzerland.
    monkeypatch.setattr(trade_in_arrival, "utcnow", lambda: dt.datetime(2026, 7, 1, 22, 30, tzinfo=dt.UTC))

    deal.ok("trade-in-received")

    assert deal.facts()[0].payload["receivedOn"] == "2026-07-02"


def test_a_second_click_is_refused_with_the_time_of_the_first(deal):
    noted = deal.ok("trade-in-received")

    details = deal.refused("trade-in-received")

    assert details["reason"] == "trade_in_already_received"
    assert dt.datetime.fromisoformat(details["tradeInReceivedAt"]) == dt.datetime.fromisoformat(
        noted["tradeInReceivedAt"]
    )


@pytest.mark.parametrize("action", ["trade-in-received", "trade-in-received/take-back"])
@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"status": ContractStatus.PENDING}, "contract_not_confirmed"),
        ({"status": ContractStatus.CANCELLED}, "contract_not_confirmed"),
        ({"status": ContractStatus.INVOICED}, "contract_not_confirmed"),
        ({"legacy_transaction_id": uuid.uuid4()}, "legacy_sale"),
        ({"trade_in_vin": None, "trade_in_label": None}, "no_trade_in"),
    ],
)
def test_neither_way_works_on_a_contract_it_does_not_belong_to(deal, action, change, reason):
    for field, value in change.items():
        setattr(deal.contract, field, value)
    deal.db.commit()

    assert deal.refused(action)["reason"] == reason


def test_a_sellers_note_is_taken_back_and_can_be_made_again(deal):
    assert deal.refused("trade-in-received/take-back")["reason"] == "trade_in_not_received"
    deal.ok("trade-in-received")

    back = deal.ok("trade-in-received/take-back")

    assert {back[key] for key in back if key.startswith("tradeInReceived")} == {None}
    assert deal.contract.trade_in_received_by is None
    _received, taken_back = deal.facts()
    assert taken_back.event_type == _TAKEN_BACK
    assert taken_back.payload == {
        "contractId": str(deal.contract.id),
        "contractNumber": deal.contract.contract_number,
        "reopenCount": 0,
    }
    assert [row.action for row in deal.audited()] == ["trade_in_received", "trade_in_received_taken_back"]
    assert deal.ok("trade-in-received")["tradeInReceivedSource"] == "seller"


def test_the_invoice_request_notes_it_and_that_note_stays(deal):
    requested = deal.ok("request-invoice")

    assert requested["tradeInReceivedSource"] == "invoice_request"
    assert requested["tradeInReceivedAt"] == requested["invoiceRequestedAt"]
    assert requested["tradeInReceivedByLabel"] == requested["invoiceRequestedByLabel"] == "Maria Verkauf"
    [fact] = deal.facts()
    assert fact.payload["source"] == "invoice_request"
    assert deal.refused("trade-in-received/take-back")["reason"] == "trade_in_received_not_by_seller"
    assert deal.refused("trade-in-received")["reason"] == "trade_in_already_received"


def test_the_invoice_request_leaves_a_sellers_note_as_it_is(deal):
    noted = deal.ok("trade-in-received")

    requested = deal.ok("request-invoice")

    assert requested["tradeInReceivedAt"] == noted["tradeInReceivedAt"]
    assert requested["tradeInReceivedSource"] == "seller"
    assert len(deal.facts()) == 1


def test_the_invoice_request_of_a_contract_without_a_trade_in_notes_nothing(client, db_session, engine):
    deal = Deal(client, db_session, engine, trade_in=False)

    assert deal.ok("request-invoice")["tradeInReceivedAt"] is None
    assert deal.facts() == []


@pytest.mark.parametrize("action", ["trade-in-received", "trade-in-received/take-back"])
def test_another_betrieb_a_stale_page_and_a_role_that_may_not_write_are_refused(deal, action):
    if action.endswith("take-back"):
        deal.ok("trade-in-received")
    other = deal.headers_of(_dealership(deal.db).id)
    assert deal.post(action, headers=other).status_code == 404

    stale = deal.post(action, version=deal.contract.version - 1)
    assert stale.status_code == 409 and "currentVersion" in stale.json()["error"]["details"]

    technician = deal.headers_of(deal.dealership.id, AccessRole.TECHNICIAN)
    assert deal.post(action, headers=technician).status_code == 403


def test_a_retried_click_under_its_key_is_answered_as_the_first(deal):
    headers = {**deal.headers, "Idempotency-Key": str(uuid.uuid4())}
    version = deal.contract.version

    first = deal.post("trade-in-received", version=version, headers=headers)
    second = deal.post("trade-in-received", version=version, headers=headers)

    assert first.status_code == second.status_code == 200, second.text
    assert first.json() == second.json()
    assert len(deal.facts()) == 1


def test_a_noter_naming_no_user_is_reported_at_night(deal):
    label = "sales_contract.trade_in_received_by -> user.id"
    check = next(c for c in reconciliation.CHECKS if getattr(c, "label", None) == label)
    deal.ok("trade-in-received")
    assert all(row_id != deal.contract.id for row_id, _ in find_orphans(deal.db, check))

    nobody = uuid.uuid4()
    deal.contract.trade_in_received_by = nobody
    deal.db.commit()

    assert (deal.contract.id, nobody) in [tuple(row) for row in find_orphans(deal.db, check)]


# --- the migration ----------------------------------------------------------------------------

_BEFORE = "sales@b7d2f0a95c14"


@POSTGRES_SQL
def test_the_migration_notes_what_the_invoice_request_already_said_and_nothing_else():
    at, seller = dt.datetime(2026, 11, 3, 9, 15, tzinfo=dt.UTC), uuid.uuid4()
    asked = {"invoice_requested_at": at, "invoice_requested_by": seller, "invoice_requested_by_label": "Maria Verkauf"}

    def contract(db, number: str, **values) -> uuid.UUID:
        values = {
            "id": uuid.uuid4(), "tenant_id": uuid.uuid4(), "contract_number": number, "status": "confirmed",
            "reopen_count": 0, "version": 3, **values,
        }  # fmt: skip
        names, binds = ", ".join(values), ", ".join(f":{name}" for name in values)
        db.execute(
            sa.text(f"INSERT INTO sales_contract ({names}, created_at, updated_at) VALUES ({binds}, now(), now())"),
            values,
        )
        return values["id"]

    with migrated_copy() as url:
        engine = sa.create_engine(url)
        try:
            run_alembic(url, "downgrade", _BEFORE).expect_ok()
            with engine.begin() as db:
                by_vin = contract(db, "V-1", trade_in_vin="WVWZZZCDZMW000001", **asked)
                by_configuration = contract(db, "V-2", trade_in_configuration_id=uuid.uuid4(), **asked)
                by_record = contract(db, "V-3", trade_in_vehicle_id=uuid.uuid4(), **asked)
                contract(db, "V-4", trade_in_vin="WVWZZZCDZMW000001")  # no invoice requested yet
                contract(db, "V-5", **asked)  # no trade-in
                contract(db, "V-6", trade_in_vin="", **asked)  # an empty VIN is no trade-in either
                contract(db, "V-7", trade_in_vin="WVWZZZCDZMW000001", status="cancelled", **asked)
                contract(db, "V-8", trade_in_vin="WVWZZZCDZMW000001", legacy_transaction_id=uuid.uuid4(), **asked)
                facts = db.scalar(sa.text("SELECT count(*) FROM outbox_message"))

            run_alembic(url, "upgrade", "heads").expect_ok()
            with engine.begin() as db:
                noted = db.execute(
                    sa.text(
                        "SELECT id, trade_in_received_at, trade_in_received_by, trade_in_received_by_label,"
                        " trade_in_received_source FROM sales_contract"
                        " WHERE num_nonnulls(trade_in_received_at, trade_in_received_by,"
                        " trade_in_received_by_label, trade_in_received_source) > 0"
                    )
                ).all()
                assert db.scalar(sa.text("SELECT count(*) FROM outbox_message")) == facts
            expected = (at, seller, "Maria Verkauf", TradeInReceivedSource.INVOICE_REQUEST.value)
            assert {row[0]: tuple(row[1:]) for row in noted} == {
                by_vin: expected, by_configuration: expected, by_record: expected,
            }  # fmt: skip

            run_alembic(url, "downgrade", _BEFORE).expect_ok()
            with engine.begin() as db:
                columns = {column["name"] for column in sa.inspect(db).get_columns("sales_contract")}
            assert not {name for name in columns if name.startswith("trade_in_received")}
        finally:
            engine.dispose()
