"""KAN-964 PR-1: the package has numbered versions and «Rechnungsbereit» can be taken back
(ruling 207; ADR-278 (5), (6), (7); ADR-276; slice 1 checks 53 and 54 in part; slice 2 section 6).

- Check 53: everybody with the role aftersales takes «Rechnungsbereit» back, with a reason; the
  order can be changed again; the package stays as version 1, marked taken back; the next
  «Rechnungsbereit» makes version 2. A technician cannot. Refused once an invoice exists for the
  version — Finance's call down (`aftersales.public.record_invoice_issued`) says so.
- Also after the car left: the handover that happened stays, and no second handover is asked.
- Check 54 (the part this PR builds): a version cannot be changed directly in the database.
- The facts: «released for billing» names the version; «release taken back» names it with its
  reason (finding T9).
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.aftersales.models.service_billing import (
    ServiceOrderBillingInvoice,
    ServiceOrderBillingPackage,
    ServiceOrderBillingWithdrawal,
)
from app.aftersales.models.service_stay import ServiceStay
from app.aftersales.public import (
    SERVICE_ORDER_READY_FOR_BILLING_EVENT,
    SERVICE_ORDER_READY_FOR_BILLING_TAKEN_BACK_EVENT,
    record_invoice_issued,
)
from app.core.auth import AccessRole
from app.core.errors import ConflictError, NotFoundError
from app.core.outbox_model import OutboxMessage
from tests.aftersales.service_order_support import headers, make_betrieb
from tests.aftersales.test_kan816_ready_for_billing import (  # noqa: F401 — the fixtures, by name
    _billing,
    _choose,
    _labour,
    _ok,
    _order_read,
    _ready,
    _reason,
    _worked,
    betrieb,
    tech,
)
from tests.append_only_support import assert_delete_refused, assert_update_refused
from tests.postgres_only import POSTGRES_SQL


def _released(client, db_session, betrieb, tech) -> dict:  # noqa: F811
    """An order made ready for billing: version 1 of its package."""

    order = _worked(client, db_session, betrieb, tech)
    _ok(_choose(client, betrieb, order["id"], _labour(order)[0]["id"], "counted"))
    _ok(_ready(client, betrieb, order["id"]), 201)
    return _order_read(client, betrieb, order["id"])


def _take_back(client, betrieb, order_id: str, reason="Kunde will noch Wischerblätter", *, request_headers=None):  # noqa: F811
    version = _billing(client, betrieb, order_id)["version"]
    return client.post(f"/v1/service-orders/{order_id}/ready-for-billing/take-back", json={"reason": reason},
                       headers=request_headers or headers(betrieb, if_match=version))


def _facts(db, event_type: str) -> list[OutboxMessage]:
    return list(db.scalars(select(OutboxMessage).where(OutboxMessage.event_type == event_type)
                           .order_by(OutboxMessage.created_at)))


def test_check_53_taken_back_the_order_is_accepted_again_and_version_1_stays_marked(
    client, db_session, betrieb, tech  # noqa: F811
):
    order = _released(client, db_session, betrieb, tech)
    assert order["state"] == "ready_for_billing"

    read = _ok(_take_back(client, betrieb, order["id"]))

    assert read["readyForBilling"] is False and read["package"] is None
    (version,) = read["packageVersions"]
    assert version["version"] == 1 and version["invoiced"] is False
    assert version["takenBack"]["reason"] == "Kunde will noch Wischerblätter"
    assert version["takenBack"]["takenBackByLabel"]
    assert _order_read(client, betrieb, order["id"])["state"] == "accepted"
    # The order can be changed again (check 37 holds only until it is taken back).
    text = next(p for p in order["jobs"][0]["positions"] if p["kind"] == "text")["id"]
    changed = client.patch(f"/v1/service-orders/{order['id']}/positions/{text}", json={"text": "Wischerblätter prüfen"},
                           headers=headers(betrieb, if_match=_order_read(client, betrieb, order["id"])["version"]))
    assert changed.status_code == 200, changed.text


def test_check_53_the_next_rechnungsbereit_makes_version_2_and_both_stay_visible(client, db_session, betrieb, tech):  # noqa: F811
    order = _released(client, db_session, betrieb, tech)
    _ok(_take_back(client, betrieb, order["id"]))

    read = _ok(_ready(client, betrieb, order["id"]), 201)

    assert read["readyForBilling"] is True and read["package"]["version"] == 2
    assert [(v["version"], v["takenBack"] is not None) for v in read["packageVersions"]] == [(1, True), (2, False)]
    packages = db_session.scalars(select(ServiceOrderBillingPackage).order_by(ServiceOrderBillingPackage.version_number)).all()
    assert [p.version_number for p in packages] == [1, 2]
    # «Released for billing» names the version each time (finding T9).
    released = _facts(db_session, SERVICE_ORDER_READY_FOR_BILLING_EVENT)
    assert [f.payload["billingPackage"]["version"] for f in released] == [1, 2]


def test_release_taken_back_is_a_fact_with_its_version_and_reason(client, db_session, betrieb, tech):  # noqa: F811
    order = _released(client, db_session, betrieb, tech)
    _ok(_take_back(client, betrieb, order["id"]))

    (fact,) = _facts(db_session, SERVICE_ORDER_READY_FOR_BILLING_TAKEN_BACK_EVENT)
    assert fact.event_type == "aftersales.service_order.ready_for_billing_taken_back"  # a fact, in the past tense
    assert fact.payload["state"] == "accepted" and fact.payload["serviceOrderId"] == order["id"]
    assert fact.payload["billingPackage"]["version"] == 1
    assert fact.payload["billingPackage"]["takenBack"]["reason"] == "Kunde will noch Wischerblätter"


def test_check_53_always_with_a_reason_and_only_from_ready_for_billing(client, db_session, betrieb, tech):  # noqa: F811
    order = _released(client, db_session, betrieb, tech)
    assert _take_back(client, betrieb, order["id"], reason="").status_code == 422
    blank = _take_back(client, betrieb, order["id"], reason="   ")
    assert blank.status_code == 422 and _reason(blank) == "service_order_billing_take_back_reason_required"
    _ok(_take_back(client, betrieb, order["id"]))
    again = _take_back(client, betrieb, order["id"])
    assert again.status_code == 409 and _reason(again) == "service_order_not_released_for_billing"


def test_check_53_a_technician_cannot_take_it_back(client, db_session, betrieb, tech):  # noqa: F811
    order = _released(client, db_session, betrieb, tech)
    version = _billing(client, betrieb, order["id"])["version"]
    refused = _take_back(client, betrieb, order["id"], request_headers=headers(
        betrieb, AccessRole.TECHNICIAN, user_id=tech, if_match=version))
    assert refused.status_code == 403
    assert _order_read(client, betrieb, order["id"])["state"] == "ready_for_billing"


def test_check_53_once_finance_invoiced_the_version_it_is_refused_naming_the_credit_note(
    client, db_session, betrieb, tech  # noqa: F811
):
    order = _released(client, db_session, betrieb, tech)
    package_id = uuid.UUID(_billing(client, betrieb, order["id"])["package"]["packageId"])
    invoice_id = uuid.uuid4()

    record_invoice_issued(db_session, tenant_id=betrieb.id, package_id=package_id, invoice_id=invoice_id)
    record_invoice_issued(db_session, tenant_id=betrieb.id, package_id=package_id, invoice_id=invoice_id)  # a retry

    refused = _take_back(client, betrieb, order["id"])
    assert refused.status_code == 409 and _reason(refused) == "service_order_billing_invoiced"
    assert "credit note" in refused.json()["error"]["message"]
    assert _billing(client, betrieb, order["id"])["packageVersions"][0]["invoiced"] is True
    assert len(db_session.scalars(select(ServiceOrderBillingInvoice)).all()) == 1


def test_finance_cannot_invoice_a_version_twice_a_version_taken_back_or_another_betriebs(
    client, db_session, betrieb, tech  # noqa: F811
):
    order = _released(client, db_session, betrieb, tech)
    package_id = uuid.UUID(_billing(client, betrieb, order["id"])["package"]["packageId"])
    other = make_betrieb(client, db_session)
    with pytest.raises(NotFoundError):
        record_invoice_issued(db_session, tenant_id=other.id, package_id=package_id, invoice_id=uuid.uuid4())
    db_session.rollback()

    _ok(_take_back(client, betrieb, order["id"]))
    with pytest.raises(ConflictError) as taken_back:
        record_invoice_issued(db_session, tenant_id=betrieb.id, package_id=package_id, invoice_id=uuid.uuid4())
    assert taken_back.value.details["reason"] == "service_order_billing_package_taken_back"
    db_session.rollback()

    _ok(_ready(client, betrieb, order["id"]), 201)
    second = uuid.UUID(_billing(client, betrieb, order["id"])["package"]["packageId"])
    record_invoice_issued(db_session, tenant_id=betrieb.id, package_id=second, invoice_id=uuid.uuid4())
    with pytest.raises(ConflictError) as twice:
        record_invoice_issued(db_session, tenant_id=betrieb.id, package_id=second, invoice_id=uuid.uuid4())
    assert twice.value.details["reason"] == "service_order_billing_package_already_invoiced"
    db_session.rollback()


def test_after_the_car_left_it_can_be_taken_back_and_no_second_handover_is_asked(client, db_session, betrieb, tech):  # noqa: F811
    order = _released(client, db_session, betrieb, tech)
    current = _order_read(client, betrieb, order["id"])
    _ok(client.post(f"/v1/service-orders/{order['id']}/handover",
                    json={"takenBy": "other", "takenByName": "Lisa Fahrerin", "keyHandedOver": True, "mileage": 42_100},
                    headers=headers(betrieb, if_match=current["version"])), 201)
    db_session.expire_all()
    departed = db_session.scalar(select(ServiceStay.departed_at))
    assert departed is not None

    _ok(_take_back(client, betrieb, order["id"]))
    read = _ok(_ready(client, betrieb, order["id"]), 201)

    assert read["package"]["version"] == 2
    db_session.expire_all()
    assert db_session.scalar(select(ServiceStay.departed_at)) == departed  # the handover that happened stays
    assert "service_order_billing_car_not_received" not in {s["reason"] for s in read["stops"]}


@POSTGRES_SQL
def test_check_54_a_version_and_its_withdrawal_cannot_be_changed_in_the_database(
    client, db_session, betrieb, tech, engine  # noqa: F811
):
    order = _released(client, db_session, betrieb, tech)
    _ok(_take_back(client, betrieb, order["id"]))
    package = db_session.scalar(select(ServiceOrderBillingPackage))
    withdrawal = db_session.scalar(select(ServiceOrderBillingWithdrawal))

    assert_update_refused(engine, "service_order_billing_package", package.id, "rounded_total", "0")
    assert_delete_refused(engine, "service_order_billing_package", package.id)
    assert_update_refused(engine, "service_order_billing_withdrawal", withdrawal.id, "reason", "anders")
    assert_delete_refused(engine, "service_order_billing_withdrawal", withdrawal.id)
