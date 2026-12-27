"""KAN-1653 (4): a chosen time to bill is replaced in one request and one transaction. The desk sent
two, «open» and «choose»: with the second refused or lost, a time it had decided was open again."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.aftersales.models.service_billing import ServiceOrderTimeToBill
from app.aftersales.services import billing
from tests.aftersales.test_kan816_ready_for_billing import (  # noqa: F401 — the fixtures, by name
    _billing,
    _labour,
    _ok,
    _order_read,
    _reason,
    _worked,
    betrieb,
    headers,
    tech,
)

STEPS = ("service_order_bill_time_chosen", "service_order_bill_time_reopened")


@pytest.fixture()
def chosen(client, db_session, betrieb, tech) -> tuple[str, str]:  # noqa: F811
    """An order whose one labour position (90 minutes offered, 37 counted) has 40 minutes typed: its id
    and the position's."""

    order = _worked(client, db_session, betrieb, tech, minutes=37)
    order_id, position_id = order["id"], _labour(order)[0]["id"]
    _ok(_put(client, betrieb, order_id, position_id, choice="typed", minutes="40"))
    return order_id, position_id


def _put(client, betrieb, order_id: str, position_id: str, *, version: int | None = None, **body):  # noqa: F811
    if version is None:
        version = _billing(client, betrieb, order_id)["version"]
    return client.put(f"/v1/service-orders/{order_id}/positions/{position_id}/time-to-bill", json=body,
                      headers=headers(betrieb, if_match=version))


def _steps(client, betrieb, order_id: str) -> list[tuple[str, str]]:  # noqa: F811
    """The history's two steps of the time to bill, oldest first: what was done, and the minutes."""

    items = _ok(client.get(f"/v1/service-orders/{order_id}/history", headers=headers(betrieb)))["items"]
    found = [(e["createdAt"], e["action"], (e["after"] or e["before"])["minutes"]) for e in items if e["action"] in STEPS]
    return [(action, minutes) for _, action, minutes in sorted(found, key=lambda step: step[0])]


def test_a_chosen_time_is_replaced_in_one_request_and_the_history_keeps_both_steps(client, betrieb, chosen):  # noqa: F811
    order_id, position_id = chosen

    read = _ok(_put(client, betrieb, order_id, position_id, choice="offered", replace=True))

    assert (read["times"][0]["chosen"]["choice"], read["times"][0]["chosen"]["minutes"]) == ("offered", "90.00")
    assert read["version"] == _order_read(client, betrieb, order_id)["version"]
    assert _steps(client, betrieb, order_id) == [
        ("service_order_bill_time_chosen", "40.00"),
        ("service_order_bill_time_reopened", "40.00"),
        ("service_order_bill_time_chosen", "90.00"),
    ]


def test_without_the_word_a_second_choice_stays_refused(client, betrieb, chosen):  # noqa: F811
    order_id, position_id = chosen

    for body in ({"choice": "offered"}, {"choice": "offered", "replace": False}):
        refused = _put(client, betrieb, order_id, position_id, **body)
        assert refused.status_code == 409 and _reason(refused) == "service_order_time_to_bill_chosen"

    assert _billing(client, betrieb, order_id)["times"][0]["chosen"]["minutes"] == "40.00"


@pytest.mark.parametrize(
    ("body", "status", "reason"),
    [
        ({"choice": "typed"}, 422, "service_order_time_to_bill_minutes_required"),
        ({"choice": "typed", "minutes": "-1"}, 422, "service_order_time_to_bill_minutes_invalid"),
        ({"choice": "counted_before_fail"}, 409, "service_order_time_to_bill_no_failed_check"),
    ],
)
def test_a_refused_replacement_leaves_the_old_choice(client, betrieb, chosen, body, status, reason):  # noqa: F811
    order_id, position_id = chosen
    before = _billing(client, betrieb, order_id)

    refused = _put(client, betrieb, order_id, position_id, replace=True, **body)

    assert refused.status_code == status and _reason(refused) == reason
    after = _billing(client, betrieb, order_id)
    assert (after["version"], after["times"][0]["chosen"]) == (before["version"], before["times"][0]["chosen"])
    assert _steps(client, betrieb, order_id) == [("service_order_bill_time_chosen", "40.00")]


def test_a_failure_after_the_old_choice_went_leaves_the_old_choice(client, db_session, betrieb, chosen, monkeypatch):  # noqa: F811
    order_id, position_id = chosen
    before = _billing(client, betrieb, order_id)
    half_done: list[bool] = []
    record = billing.record_order_change

    def fails_at_the_second_step(db, order, *, action, **kwargs):
        if action == "service_order_bill_time_chosen":
            # The old choice is gone in this transaction, and the new one not yet kept.
            half_done.append(billing.time_to_bill_of(db, uuid.UUID(position_id)) is None)
            raise RuntimeError("the second half fails")
        record(db, order, action=action, **kwargs)

    monkeypatch.setattr(billing, "record_order_change", fails_at_the_second_step)
    with pytest.raises(RuntimeError, match="the second half fails"):
        _put(client, betrieb, order_id, position_id, choice="offered", replace=True)
    monkeypatch.undo()

    assert half_done == [True]
    after = _billing(client, betrieb, order_id)
    assert (after["version"], after["times"][0]["chosen"]) == (before["version"], before["times"][0]["chosen"])
    kept = db_session.scalars(select(ServiceOrderTimeToBill.minutes).where(ServiceOrderTimeToBill.position_id == uuid.UUID(position_id))).all()
    assert kept == [Decimal("40.00")]
    assert _steps(client, betrieb, order_id) == [("service_order_bill_time_chosen", "40.00")]


def test_a_stale_version_replaces_nothing(client, betrieb, chosen):  # noqa: F811
    order_id, position_id = chosen
    version = _billing(client, betrieb, order_id)["version"]

    stale = _put(client, betrieb, order_id, position_id, version=version - 1, choice="offered", replace=True)

    assert stale.status_code == 409
    assert _billing(client, betrieb, order_id)["times"][0]["chosen"]["minutes"] == "40.00"


def test_the_word_with_nothing_to_replace_is_a_first_choice(client, betrieb, chosen):  # noqa: F811
    """A clock sets a choice aside without moving the version (KAN-895), so the page may ask to replace
    one that is gone: it chooses."""

    order_id, position_id = chosen
    version = _billing(client, betrieb, order_id)["version"]
    _ok(client.delete(f"/v1/service-orders/{order_id}/positions/{position_id}/time-to-bill", headers=headers(betrieb, if_match=version)))

    read = _ok(_put(client, betrieb, order_id, position_id, choice="counted", replace=True))

    assert read["times"][0]["chosen"]["minutes"] == "37.00"
