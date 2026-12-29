"""KAN-1872: a working pattern entered in worktime decides what the planner warns about, from its first
day and not before. Entered over the API, delivered by the real transport, booked through planning."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.errors import UnprocessableEntityError
from app.core.outbox_model import OutboxMessage
from app.core.permissions import ModuleCode
from app.outbox_drain import drain_pending_events
from app.planning.consumers import handle_pattern_changed_message
from app.planning.models.person_hours import PersonHours
from app.planning.models.resource import Resource
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from app.worktime.public import pattern_states
from app.worktime.services import patterns
from tests import planning_support as p
from tests.worktime_support import DAY_JSON, headers_of

FROM = p.MONDAY + dt.timedelta(weeks=1)
FRIDAY_BEFORE = p.MONDAY + dt.timedelta(days=4)


@pytest.fixture()
def shop(client, db_session, monkeypatch):
    monkeypatch.setattr(patterns, "today", lambda: p.MONDAY)
    return p.workshop(client, db_session)  # Lea has worked Monday to Friday for years


def _path(shop, user_id) -> str:
    return f"/v1/dealerships/{shop.dealership_id}/worktime/people/{user_id}/patterns"


def _enter(client, shop, user_id, version, valid_from, weekdays) -> dict:
    response = client.post(
        _path(shop, user_id),
        json={"validFrom": valid_from.isoformat(), "stamps": True, "twoWeeks": False,
              "days": [{"weekday": weekday, **DAY_JSON} for weekday in weekdays]},
        headers=headers_of(shop.dealership_id, manager=True, version=version, user_id=shop.actor_id),
    )
    assert response.status_code == 201, response.text
    return response.json()


def _book(db, shop, person, day):
    return p.work(db, shop, starts_at=p.at(9, day=day), ends_at=p.at(10, day=day), resources=[shop.lift_1, person])


def test_the_planner_warns_on_her_friday_from_that_date_and_not_before(client, db_session, engine, shop):
    lea = db_session.get(Resource, shop.lea).user_id
    _enter(client, shop, lea, 1, FROM, range(1, 5))
    friday = FROM + dt.timedelta(days=4)

    # Until the fact is delivered the planner knows the old week only.
    assert _book(db_session, shop, shop.lea, friday).booking.overruled_warnings == ()
    drain_pending_events(sessionmaker(bind=engine))
    db_session.expire_all()

    assert _book(db_session, shop, shop.lea, FRIDAY_BEFORE).booking.overruled_warnings == ()
    _book(db_session, shop, shop.lea, FROM)
    with pytest.raises(UnprocessableEntityError) as refused:
        p.work(
            db_session, shop, starts_at=p.at(9, day=friday), ends_at=p.at(10, day=friday),
            resources=[shop.lift_2, shop.lea],
        )
    assert refused.value.details["warnings"] == [
        {"code": "outside_working_hours", "resourceId": str(shop.lea), "againstBookingId": None}
    ]


def test_the_planners_day_shows_her_off_from_that_friday_and_not_before(client, db_session, engine, shop):
    db_session.add(ModuleEntitlement(dealership_id=shop.dealership_id, module=ModuleCode.AFTERSALES))
    db_session.commit()
    _enter(client, shop, db_session.get(Resource, shop.lea).user_id, 1, FROM, range(1, 5))
    drain_pending_events(sessionmaker(bind=engine))

    def intervals(day):
        response = client.get(
            f"/v1/dealerships/{shop.dealership_id}/planning/day",
            params={"locationId": str(shop.location_id), "date": day.isoformat()},
            headers=headers_of(shop.dealership_id, manager=True, user_id=shop.actor_id),
        )
        assert response.status_code == 200, response.text
        [lea] = [person for person in response.json()["people"] if person["resourceId"] == str(shop.lea)]
        assert lea["hoursKnown"] is True
        return len(lea["intervals"])

    assert (intervals(FRIDAY_BEFORE), intervals(FROM), intervals(FROM + dt.timedelta(days=4))) == (2, 2, 0)


def test_removing_the_only_pattern_makes_the_hours_unknown_again(client, db_session, engine, shop):
    max_user = db_session.get(Resource, shop.max).user_id
    entered = _enter(client, shop, max_user, 0, FROM, [1])
    drain_pending_events(sessionmaker(bind=engine))
    db_session.expire_all()
    with pytest.raises(UnprocessableEntityError):
        _book(db_session, shop, shop.max, FROM + dt.timedelta(days=1))

    [pattern] = entered["upcoming"]
    removed = client.delete(
        f"{_path(shop, max_user)}/{pattern['id']}",
        headers=headers_of(shop.dealership_id, manager=True, version=1, user_id=shop.actor_id),
    )
    assert removed.status_code == 200, removed.text
    drain_pending_events(sessionmaker(bind=engine))
    db_session.expire_all()
    _book(db_session, shop, shop.max, FROM + dt.timedelta(days=1))


def test_facts_out_of_order_end_in_the_newest_state_and_the_same_one_repairs_the_copy(client, db_session, shop):
    max_user = db_session.get(Resource, shop.max).user_id
    _enter(client, shop, max_user, 0, dt.date(2026, 1, 1), [1])
    _enter(client, shop, max_user, 1, FROM, [2])
    first, second = db_session.scalars(
        select(OutboxMessage)
        .where(
            OutboxMessage.event_type == "worktime.pattern.changed",
            OutboxMessage.payload["userId"].as_string() == str(max_user),
        )
        .order_by(OutboxMessage.id)
    )

    def held():
        db_session.expire_all()
        return db_session.execute(
            select(PersonHours.source_version, PersonHours.patterns).where(PersonHours.user_id == max_user)
        ).one()

    for message in (second, first):
        handle_pattern_changed_message(db_session, message)
        db_session.commit()
        assert held() == (2, second.payload["patterns"])
    [state] = [state for state in pattern_states(db_session) if state.user_id == max_user]
    assert (state.tenant_id, state.version, state.patterns) == (shop.dealership_id, *held())

    db_session.scalar(select(PersonHours).where(PersonHours.user_id == max_user)).patterns = []
    db_session.commit()
    handle_pattern_changed_message(db_session, second)
    db_session.commit()
    assert held() == (2, second.payload["patterns"])


def test_the_hours_are_kept_per_betrieb_and_a_malformed_fact_changes_nothing(db_session, shop):
    lea = db_session.get(Resource, shop.lea).user_id
    elsewhere = OutboxMessage(
        id=uuid.uuid4(), event_type="worktime.pattern.changed", tenant_id=uuid.uuid4(),
        payload={"userId": str(lea), "version": 9, "patterns": []},
    )
    handle_pattern_changed_message(db_session, elsewhere)
    db_session.commit()
    with pytest.raises(UnprocessableEntityError):  # still Monday to Friday here
        _book(db_session, shop, shop.lea, p.MONDAY + dt.timedelta(days=5))

    broken = OutboxMessage(
        id=uuid.uuid4(), event_type="worktime.pattern.changed", tenant_id=shop.dealership_id,
        payload={"userId": str(lea), "version": 9, "patterns": [{"validFrom": "2027-01-01"}]},
    )
    with pytest.raises(KeyError):
        handle_pattern_changed_message(db_session, broken)
    db_session.rollback()
    held = db_session.scalar(select(PersonHours).where(PersonHours.tenant_id == shop.dealership_id))
    assert held.source_version == 1
