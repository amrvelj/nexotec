"""KAN-858 (ADR-060): every persisted fact of the workshop order is a column of
the order list or excluded with its reason; each column's value is on the
list's row; the new columns filter and sort over the list-query layer and are
hidden by default."""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import inspect, update

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
from app.aftersales.schemas.service_order import ServiceOrderSummary
from app.aftersales.services.order_grid import SERVICE_ORDER_COLUMNS, SERVICE_ORDER_EXCLUDED_COLUMNS
from tests.aftersales.service_order_support import create_order, headers, make_betrieb, make_contact, make_vehicle

# The registry's label columns read a party of the row: `contactLabel` is `contact.label`.
_PARTY_OF = {"contactLabel": "contact", "invoiceRecipientLabel": "invoiceRecipient", "driverLabel": "driver"}
_NEW = [
    "invoiceRecipientLabel", "driverLabel", "dropOffAt", "pickUpAt", "costCeiling", "readyForBillingAt",
    "cancelledAt", "cancelReason", "updatedAt",
]


def test_every_persisted_order_column_is_a_grid_column_or_excluded_with_a_reason():
    persisted = {column.key for column in inspect(ServiceOrder).columns if column.table is not None and column.table.name == "service_order"}
    registered = {spec.column.key for spec in SERVICE_ORDER_COLUMNS if getattr(spec.column, "key", None) in persisted}
    excluded = set(SERVICE_ORDER_EXCLUDED_COLUMNS)

    assert registered & excluded == set()
    assert persisted - registered - excluded == set(), "decide: a grid column, or excluded with its reason"
    assert excluded - persisted == set(), "an exclusion names no column of the order"
    assert all(reason.strip() for reason in SERVICE_ORDER_EXCLUDED_COLUMNS.values())


def test_every_grid_column_is_a_field_of_the_list_row():
    row_fields = {field.alias or name for name, field in ServiceOrderSummary.model_fields.items()}
    for spec in SERVICE_ORDER_COLUMNS:
        assert _PARTY_OF.get(spec.api_name, spec.api_name) in row_fields, spec.api_name


def test_the_new_columns_are_hidden_by_default_and_typed(client, db_session):
    betrieb = make_betrieb(client, db_session)
    fields = {f["field"]: f for f in client.get("/v1/service-orders/grid-schema", headers=headers(betrieb)).json()["fields"]}

    assert [name for name in _NEW if fields[name]["defaultVisible"]] == []
    assert {name: fields[name]["type"] for name in _NEW} == {
        "invoiceRecipientLabel": "text", "driverLabel": "text", "dropOffAt": "datetime", "pickUpAt": "datetime",
        "costCeiling": "money", "readyForBillingAt": "datetime", "cancelledAt": "datetime", "cancelReason": "text",
        "updatedAt": "datetime",
    }
    assert all(fields[name]["sortable"] for name in _NEW)
    assert "paymentTerms" not in fields, "the stored terms are only an override (excluded with its reason)"


def test_the_row_carries_the_new_facts_and_each_filters_and_sorts(client, db_session):
    betrieb = make_betrieb(client, db_session)
    made = []
    for name in ("Keller AG", "Meier GmbH"):
        response = create_order(client, betrieb, make_contact(db_session, betrieb, name=name).id, make_vehicle(db_session))
        assert response.status_code == 201, response.text
        made.append(uuid.UUID(response.json()["id"]))
    driver_id = uuid.uuid4()
    cancelled_at = dt.datetime(2026, 11, 30, 9, 15, tzinfo=dt.UTC)
    db_session.execute(
        update(ServiceOrder).where(ServiceOrder.id == made[1]).values(
            invoice_recipient_label="Leasing Zentrum AG", driver_contact_id=driver_id, driver_label="Anna Fahrer",
            driver_label_refreshed_at=cancelled_at, cost_ceiling=Decimal("850.00"), state=ServiceOrderState.CANCELLED,
            cancelled_at=cancelled_at, cancel_reason="Kunde hat abgesagt",
        )
    )
    db_session.commit()

    def listed(**params) -> list[dict]:
        response = client.get("/v1/service-orders", params=params, headers=headers(betrieb))
        assert response.status_code == 200, response.text
        return response.json()["items"]

    (row,) = [item for item in listed() if item["id"] == str(made[1])]
    assert row["invoiceRecipient"]["label"] == "Leasing Zentrum AG"
    assert row["driver"] == {"contactId": str(driver_id), "label": "Anna Fahrer"}
    assert Decimal(row["costCeiling"]) == Decimal("850.00")
    assert dt.datetime.fromisoformat(row["cancelledAt"]) == cancelled_at and row["cancelReason"] == "Kunde hat abgesagt"
    assert row["updatedAt"] and row["readyForBillingAt"] is None
    (other,) = [item for item in listed() if item["id"] == str(made[0])]
    assert other["driver"] is None and other["invoiceRecipient"]["label"] == "Keller AG", "the recipient defaults to the party"

    only = [str(made[1])]
    assert [i["id"] for i in listed(filter="invoiceRecipientLabel:contains:leasing")] == only
    assert [i["id"] for i in listed(filter="driverLabel:contains:anna")] == only
    assert [i["id"] for i in listed(filter="costCeiling:atLeast:800.00")] == only
    assert [i["id"] for i in listed(filter="cancelReason:contains:abgesagt")] == only
    assert [i["id"] for i in listed(filter="cancelledAt:on:2026-11-30")] == only
    assert {i["id"] for i in listed(filter="updatedAt:today")} == {str(m) for m in made}
    assert listed(filter="readyForBillingAt:today") == [], "neither order is ready for billing"
    assert [i["invoiceRecipient"]["label"] for i in listed(sort="invoiceRecipientLabel:asc")] == ["Keller AG", "Leasing Zentrum AG"]
