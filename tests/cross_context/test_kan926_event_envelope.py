"""KAN-926 (5/5), ADR-253: the common envelope of the stock item's and the
sales contract's facts (ADR-202: one entity's events share a payload shape).

- every `inventory.stock_item.*` payload carries `stockItemId` and `stockNumber`;
- `inventory.stock_item.released` names the contract, as `reserved` does;
- every `sales.contract.*` payload carries `contractId` and `contractNumber`;
  `confirmed` (and `invoice_requested`) name the stock item and its number.

Before KAN-926 `stockNumber` was on some stock item facts and not others,
`released` had no `contractId`, and `confirmed` named neither the contract's
number nor its stock item. All keys are additive.
"""

import ast
import pathlib
import uuid

from sqlalchemy import select

from app.core.auth import AccessRole, create_access_token
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.stock_item import create_stock_item
from app.sales.services.contract import cancel_contract, confirm_contract
from tests.sales.test_sales_lifecycle_reservation import _dealership, _session_factory, _stock_contract
from tests.stock_support import create_in_stock_item
from tests.token_support import dealer_group_of

APP = pathlib.Path(__file__).resolve().parents[2] / "app"
HELPER = APP / "inventory" / "services" / "stock_item_events.py"
# `inventory.pipeline_vehicle.vin_assigned` is filed under the stock item's
# aggregate id but is the pipeline vehicle's fact (its own name and shape).
# Exempt by (file, event type), never the whole file: any other stock item
# fact written in pipeline.py still has to go through the helper.
NOT_A_STOCK_ITEM_FACT = {(APP / "inventory" / "services" / "pipeline.py", "inventory.pipeline_vehicle.vin_assigned")}


def _stock_item_outbox_constructors() -> list[str]:
    found = []
    for path in sorted(APP.rglob("*.py")):
        if path == HELPER:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "OutboxEvent":
                event_type = next(
                    (
                        k.value.value
                        for k in node.keywords
                        if k.arg == "event_type" and isinstance(k.value, ast.Constant)
                    ),
                    None,
                )
                if (path, event_type) in NOT_A_STOCK_ITEM_FACT:
                    continue
                for keyword in node.keywords:
                    if (
                        keyword.arg == "aggregate_type"
                        and isinstance(keyword.value, ast.Constant)
                        and keyword.value.value == "stock_item"
                    ):
                        found.append(f"{path.relative_to(APP.parent)}:{node.lineno}")
    return found


def test_a_stock_item_fact_is_built_only_by_the_envelope_helper():
    assert _stock_item_outbox_constructors() == [], (
        "build a stock item's OutboxEvent with services/stock_item_events.py::stock_item_event (ADR-253)"
    )


def _headers(tenant_id: uuid.UUID, *roles: AccessRole) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=tenant_id,
        group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset(roles or {AccessRole.INVENTORY}),
        is_dealer_manager=True,
    )
    return {"Authorization": f"Bearer {token}"}


def test_every_stock_item_fact_names_the_car_and_released_names_the_contract(client, db_session):
    tenant_id = uuid.uuid4()
    item = create_in_stock_item(
        db_session,
        tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="Škoda Octavia", condition=StockItemCondition.NEW, vin="TMBJJ7NX5MY009261"),
    )
    db_session.commit()
    headers = _headers(tenant_id)
    admin = _headers(tenant_id, AccessRole.PLATFORM_ADMIN)
    base = f"/v1/inventory/stock-items/{item.id}"

    version = client.get(base, headers=headers).json()["version"]
    changed = client.post(
        f"{base}/condition",
        json={"condition": "demo", "reason": "Vorführer"},
        headers={**headers, "If-Match": str(version)},
    )
    assert changed.status_code == 200, changed.text
    patched = client.patch(
        base, json={"odometerKm": 1500}, headers={**headers, "If-Match": str(changed.json()["version"])}
    )
    assert patched.status_code == 200, patched.text
    contract_id = str(uuid.uuid4())
    reserved = client.post(f"{base}/reservations", json={"contractId": contract_id}, headers=admin)
    assert reserved.status_code == 201, reserved.text
    released = client.post(f"/v1/inventory/reservations/{reserved.json()['reservationId']}/release", headers=admin)
    assert released.status_code == 200, released.text

    messages = list(
        db_session.scalars(
            select(OutboxMessage)
            .where(OutboxMessage.event_type.startswith("inventory.stock_item."))
            .order_by(OutboxMessage.occurred_at)
        )
    )
    kinds = {m.event_type for m in messages}
    assert {
        "inventory.stock_item.added",
        "inventory.stock_item.condition_changed",
        "inventory.stock_item.commercial_changed",
        "inventory.stock_item.reserved",
        "inventory.stock_item.released",
    } <= kinds
    for message in messages:
        assert message.payload["stockItemId"] == str(message.aggregate_id) == str(item.id), message.event_type
        assert message.payload["stockNumber"] == item.stock_number, message.event_type
    [reserve] = [m for m in messages if m.event_type == "inventory.stock_item.reserved"]
    [release] = [m for m in messages if m.event_type == "inventory.stock_item.released"]
    assert reserve.payload["contractId"] == release.payload["contractId"] == contract_id
    assert reserve.payload["reservationId"] == release.payload["reservationId"]


def test_a_pipeline_items_added_fact_carries_the_envelope_too(db_session):
    item = create_stock_item(
        db_session,
        tenant_id=uuid.uuid4(),
        data=StockItemCreate(vehicle_label="Škoda Fabia", condition=StockItemCondition.NEW),
        actor_id=uuid.uuid4(),
    )
    db_session.commit()
    [added] = db_session.scalars(select(OutboxMessage).where(OutboxMessage.aggregate_id == item.id)).all()
    assert added.payload["stockItemId"] == str(item.id)
    assert added.payload["stockNumber"] == item.stock_number


def test_every_contract_fact_names_the_contract_and_confirmed_names_the_stock_item(db_session, engine):
    dealership = _dealership(db_session)
    group_id = dealership.dealer_group_id
    contract, item, _contact = _stock_contract(db_session, dealership.id, group_id)
    factory = _session_factory(engine)

    confirm_contract(db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=factory)
    db_session.refresh(contract)
    cancel_contract(
        db_session, contract=contract, reason="Kunde tritt zurück", actor_id=uuid.uuid4(), session_factory=factory
    )

    facts = {
        m.event_type: m
        for m in db_session.scalars(select(OutboxMessage).where(OutboxMessage.event_type.startswith("sales.contract.")))
    }
    assert {"sales.contract.created", "sales.contract.confirmed", "sales.contract.cancelled"} <= set(facts)
    for event_type, message in facts.items():
        assert message.payload["contractId"] == str(contract.id), event_type
        assert message.payload["contractNumber"] == contract.contract_number, event_type
    confirmed = facts["sales.contract.confirmed"].payload
    assert confirmed["stockItemId"] == str(item.id)
    assert confirmed["stockNumber"] == item.stock_number
    [release] = db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == "inventory.stock_item.released")
    ).all()
    assert release.payload["contractId"] == str(contract.id)
