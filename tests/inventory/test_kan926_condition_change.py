"""KAN-926 (1/5), T-4: «Zustand ändern» follows K-11 and is audited (FR-I-21).

PRD-Stock K-11: a condition changes along a defined path only — new → Vorführwagen
(demo), new → Tageszulassung (tagesz), demo ↔ tagesz. FR-I-21 rule 1: an explicit,
audited action with a reason; the previous condition is kept in history. Before
KAN-926 the route took no reason, wrote no audit row and accepted any change
(new → used answered 200), and the PATCH changed the condition with neither.
"""

import uuid

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, create_access_token
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import CONDITION_CHANGES, StockItem, StockItemCondition
from tests.configuration_test_support import stock_configuration_id
from tests.token_support import dealer_group_of


def _headers(tenant_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=tenant_id,
        group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.INVENTORY}),
        is_dealer_manager=False,
    )
    return {"Authorization": f"Bearer {token}"}


def _item(client, db_session, condition: str) -> tuple[dict, dict[str, str]]:
    headers = _headers(uuid.uuid4())
    response = client.post(
        "/v1/inventory/stock-items",
        json={"vehicleLabel": "Škoda Octavia", "condition": condition, "configurationId": stock_configuration_id(db_session, headers)},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json(), headers


def _change(client, item: dict, headers: dict[str, str], body: dict):
    return client.post(
        f"/v1/inventory/stock-items/{item['id']}/condition",
        json=body,
        headers={**headers, "If-Match": str(item["version"])},
    )


def _audit_rows(db_session, item_id: str) -> list[AuditEvent]:
    return list(
        db_session.scalars(
            select(AuditEvent).where(
                AuditEvent.entity_id == uuid.UUID(item_id), AuditEvent.action == "condition_changed"
            )
        )
    )


def test_k11_is_the_four_changes_the_prd_names():
    assert CONDITION_CHANGES == {
        StockItemCondition.NEW: frozenset({StockItemCondition.DEMO, StockItemCondition.TAGESZ}),
        StockItemCondition.DEMO: frozenset({StockItemCondition.TAGESZ}),
        StockItemCondition.TAGESZ: frozenset({StockItemCondition.DEMO}),
        StockItemCondition.USED: frozenset(),
    }


@pytest.mark.parametrize(
    ("start", "target"),
    [("new", "demo"), ("new", "tagesz"), ("demo", "tagesz"), ("tagesz", "demo")],
)
def test_a_change_on_the_k11_path_is_saved_audited_with_its_reason_and_published(client, db_session, start, target):
    item, headers = _item(client, db_session, start)

    response = _change(client, item, headers, {"condition": target, "reason": "  Als Vorführwagen eingelöst  "})

    assert response.status_code == 200, response.text
    assert response.json()["condition"] == target
    assert response.json()["version"] == item["version"] + 1
    rows = _audit_rows(db_session, item["id"])
    assert len(rows) == 1
    assert rows[0].before == {"condition": start}
    assert rows[0].after == {"condition": target}
    assert rows[0].reason == "Als Vorführwagen eingelöst"
    events = list(
        db_session.scalars(
            select(OutboxMessage).where(OutboxMessage.event_type == "inventory.stock_item.condition_changed")
        )
    )
    assert [(e.payload["previousCondition"], e.payload["condition"]) for e in events] == [(start, target)]


@pytest.mark.parametrize(
    ("start", "target"),
    [("new", "used"), ("used", "new"), ("used", "demo"), ("demo", "new"), ("tagesz", "new"), ("demo", "used")],
)
def test_a_change_outside_k11_is_refused_and_writes_nothing(client, db_session, start, target):
    item, headers = _item(client, db_session, start)

    response = _change(client, item, headers, {"condition": target, "reason": "Probe"})

    assert response.status_code == 422, response.text
    details = response.json()["error"]["details"]
    assert details["reason"] == "condition_change_not_allowed"
    assert details["field"] == "condition"
    assert details["allowed"] == sorted(c.value for c in CONDITION_CHANGES[StockItemCondition(start)])
    db_session.expire_all()
    row = db_session.get(StockItem, uuid.UUID(item["id"]))
    assert row is not None and row.condition.value == start and row.version == item["version"]
    assert _audit_rows(db_session, item["id"]) == []


def test_the_same_condition_again_is_refused_as_unchanged(client, db_session):
    item, headers = _item(client, db_session, "demo")

    response = _change(client, item, headers, {"condition": "demo", "reason": "Probe"})

    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"]["reason"] == "condition_unchanged"


@pytest.mark.parametrize("body", [{"condition": "demo"}, {"condition": "demo", "reason": "   "}])
def test_the_reason_is_required(client, db_session, body):
    """KAN-926: `reason` is a newly required field of an existing request — the
    contract change the ticket's exit criterion asks for (FR-I-21 rule 1)."""

    item, headers = _item(client, db_session, "new")

    response = _change(client, item, headers, body)

    assert response.status_code == 422, response.text
    assert _audit_rows(db_session, item["id"]) == []


def test_the_read_names_the_conditions_the_car_may_change_to(client, db_session):
    item, _ = _item(client, db_session, "new")
    assert item["conditionChangeTargets"] == ["demo", "tagesz"]
    used, _ = _item(client, db_session, "used")
    assert used["conditionChangeTargets"] == []


def test_the_patch_no_longer_changes_the_condition(client, db_session):
    """The PATCH carried `condition` too (KAN-432) — a way round K-11, the reason
    and the audit. A different condition there is refused; resending the one the
    car has stays harmless, as for a configured car's name."""

    item, headers = _item(client, db_session, "new")

    refused = client.patch(
        f"/v1/inventory/stock-items/{item['id']}",
        json={"condition": "demo"},
        headers={**headers, "If-Match": str(item["version"])},
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["details"] == {"reason": "condition_change_needs_reason", "field": "condition"}

    same = client.patch(
        f"/v1/inventory/stock-items/{item['id']}",
        json={"condition": "new", "odometerKm": 12},
        headers={**headers, "If-Match": str(item["version"])},
    )
    assert same.status_code == 200, same.text
    assert same.json()["condition"] == "new"
    assert not list(
        db_session.scalars(
            select(OutboxMessage).where(OutboxMessage.event_type == "inventory.stock_item.condition_changed")
        )
    )
