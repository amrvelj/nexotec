"""KAN-1874 (ADR-522 (4)): a fixed break entered, changed or removed is stated as `worktime.break.changed` in the
write's own transaction; a write that changes nothing, or is refused, states nothing."""

import pytest
from sqlalchemy import select

from app.core.outbox_model import OutboxMessage
from tests.worktime_support import ZNUENI, Betrieb


@pytest.fixture()
def betrieb(client, db_session):
    return Betrieb(client, db_session)


def _facts(betrieb) -> list[OutboxMessage]:
    betrieb.db.expire_all()
    return list(
        betrieb.db.scalars(
            select(OutboxMessage)
            .where(OutboxMessage.event_type == "worktime.break.changed", OutboxMessage.tenant_id == betrieb.id)
            .order_by(OutboxMessage.id)
        )
    )


def test_each_write_states_the_whole_break_and_a_removal_a_version_of_its_own(betrieb):
    midday = {**ZNUENI, "name": "Mittag", "startsAt": "12:00", "endsAt": "13:00", "weekdays": [6, 1],
              "locationId": str(betrieb.seat), "countsAsWorkingTime": True}
    break_id = betrieb.call("POST", "breaks", midday, status=201)["id"]
    everywhere = {**midday, "locationId": None, "endsAt": "12:45"}
    betrieb.call("PUT", f"breaks/{break_id}", everywhere, version=1)
    betrieb.call("DELETE", f"breaks/{break_id}", version=2, status=204)

    created, changed, removed = facts = _facts(betrieb)
    assert {(fact.producer, fact.aggregate_type, str(fact.aggregate_id)) for fact in facts} == {
        ("worktime", "break", break_id)
    }
    assert created.payload == {
        "breakId": break_id, "version": 1, "removed": False, "name": "Mittag", "startsAt": "12:00:00",
        "endsAt": "13:00:00", "weekdays": [1, 6], "locationId": str(betrieb.seat), "countsAsWorkingTime": True,
    }
    assert changed.payload == {**created.payload, "version": 2, "locationId": None, "endsAt": "12:45:00"}
    assert removed.payload == {**changed.payload, "version": 3, "removed": True}


def test_what_changes_nothing_or_is_refused_states_nothing(betrieb):
    break_id = betrieb.call("POST", "breaks", ZNUENI, status=201)["id"]
    betrieb.call("PUT", f"breaks/{break_id}", ZNUENI, version=1)
    betrieb.call("PUT", f"breaks/{break_id}", {**ZNUENI, "name": "Pause"}, version=7, status=409)
    betrieb.call("PUT", f"breaks/{break_id}", {**ZNUENI, "weekdays": []}, version=1, status=422)
    betrieb.call("DELETE", f"breaks/{break_id}", version=7, status=409)
    assert [fact.payload["version"] for fact in _facts(betrieb)] == [1]
