"""KAN-952 (Anto, 2026-12-03, option 1): staging runs no outbox worker, so
its pending events are delivered on demand — once, before a test session —
by `python -m app.worker --drain` or a platform admin's
`POST /v1/platform/outbox/drain`. The drain is the worker's own poll cycle
over the worker's own consumers, run until nothing is due; nothing keeps
running afterwards and no daily job runs."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app import outbox_drain, worker
from app.core.auth import AccessRole, create_access_token
from app.core.base import utcnow
from app.core.deployment_environment import DeploymentEnvironment
from app.core.outbox import OutboxEvent, publish
from app.core.outbox_model import OutboxMessage
from app.core.outbox_worker import MAX_ATTEMPTS
from app.platform.identity.services import on_demand_delivery as rule
from app.platform.organisation.models.dealership import Dealership
from tests.demo_models import DemoWidget
from tests.identity_support import create_dealership, platform_admin_headers
from tests.token_support import dealer_group_of

PROBE = "test.kan952.pinged"
FAILING = "test.kan952.refused"


def _publish(db, event_type: str = PROBE, count: int = 1) -> None:
    for _ in range(count):
        publish(
            db,
            OutboxEvent(
                event_type=event_type, tenant_id=None, producer="test", aggregate_type="probe",
                aggregate_id=uuid.uuid4(), payload={"n": 1},
            ),
        )
    db.commit()


@pytest.fixture()
def worker_consumers(monkeypatch):
    """The worker's consumers, plus two of the test's own: one that records a
    widget per message, one that always fails. Wrapping `register_handlers`
    proves the drain composes the worker's own consumers."""

    calls = {"register_handlers": 0}
    real = worker.register_handlers

    def _register(transport):
        calls["register_handlers"] += 1
        real(transport)

        def _record(db, message):
            db.add(DemoWidget(tenant_id=message.aggregate_id, name=str(message.id)))

        def _refuse(db, message):
            raise RuntimeError("refused")

        transport.register(PROBE, consumer_name="test.kan952.recorder", handler=_record)
        transport.register(FAILING, consumer_name="test.kan952.refuser", handler=_refuse)

    monkeypatch.setattr(outbox_drain, "register_handlers", _register)
    return calls


def _statuses(db) -> dict[str, int]:
    db.expire_all()
    rows = db.execute(select(OutboxMessage.status, func.count()).group_by(OutboxMessage.status)).all()
    return {status.value: n for status, n in rows}


def test_the_drain_delivers_every_due_event_through_the_workers_consumers_and_stops(db_session, engine, worker_consumers):
    _publish(db_session, count=250)

    drained = outbox_drain.drain_pending_events(sessionmaker(bind=engine, expire_on_commit=False))

    assert worker_consumers["register_handlers"] == 1, "the worker's own consumers, composed once"
    assert (drained.claimed, drained.published, drained.retried, drained.dead) == (250, 250, 0, 0)
    assert drained.rounds == 4 and drained.more_pending is False, "three batches of at most 100, then a round that finds nothing"
    assert _statuses(db_session) == {"published": 250}
    assert db_session.scalar(select(func.count()).select_from(DemoWidget)) == 250


def test_a_second_drain_finds_nothing_and_delivers_nothing_twice(db_session, engine, worker_consumers):
    _publish(db_session, count=3)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    outbox_drain.drain_pending_events(factory)

    again = outbox_drain.drain_pending_events(factory)

    assert (again.rounds, again.claimed) == (1, 0)
    assert db_session.scalar(select(func.count()).select_from(DemoWidget)) == 3


def test_a_failing_consumer_is_retried_later_never_twice_in_one_drain_and_dead_lettered_after_its_last_attempt(
    db_session, engine, worker_consumers
):
    _publish(db_session, FAILING)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    first = outbox_drain.drain_pending_events(factory)
    assert (first.claimed, first.retried, first.rounds) == (1, 1, 2), "its backoff keeps it out of the rest of this drain"
    assert _statuses(db_session) == {"pending": 1}

    for _ in range(MAX_ATTEMPTS):
        db_session.execute(OutboxMessage.__table__.update().values(next_attempt_at=utcnow() - dt.timedelta(seconds=1)))
        db_session.commit()
        outbox_drain.drain_pending_events(factory)
    assert _statuses(db_session) == {"dead": 1}, "dead-lettered after its last attempt, as the worker does"


def test_an_event_not_yet_due_is_left_for_a_later_drain(db_session, engine, worker_consumers):
    _publish(db_session)
    db_session.execute(OutboxMessage.__table__.update().values(next_attempt_at=utcnow() + dt.timedelta(hours=1)))
    db_session.commit()

    drained = outbox_drain.drain_pending_events(sessionmaker(bind=engine, expire_on_commit=False))

    assert drained.claimed == 0 and _statuses(db_session) == {"pending": 1}


def test_a_drain_stops_after_its_rounds_and_says_more_are_due(db_session, engine, worker_consumers):
    _publish(db_session, count=150)

    drained = outbox_drain.drain_pending_events(sessionmaker(bind=engine, expire_on_commit=False), max_rounds=1)

    assert (drained.claimed, drained.more_pending) == (100, True)
    assert _statuses(db_session) == {"published": 100, "pending": 50}


def test_the_command_drains_once_and_says_what_happened(db_session, engine, worker_consumers):
    _publish(db_session, count=2)
    _publish(db_session, FAILING)

    line = outbox_drain.drain_command(sessionmaker(bind=engine, expire_on_commit=False))

    assert line == "outbox drained: 3 claimed, 2 published, 1 to retry, 0 dead-lettered"


# --- the endpoint ---------------------------------------------------------------------


def _in(monkeypatch, environment: DeploymentEnvironment) -> None:
    # Where the route asks: the one rule it shares with the session (KAN-962 PR-6).
    monkeypatch.setattr(rule, "current_deployment_environment", lambda: environment)


def _dealer_headers(tenant: uuid.UUID, *, manager: bool = True) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant, group_id=dealer_group_of(str(tenant)),
        roles=frozenset({AccessRole.SALES}), is_dealer_manager=manager,
    )
    return {"Authorization": f"Bearer {token}"}


def _betrieb(client, db_session, *, marked: bool) -> uuid.UUID:
    dealership_id = uuid.UUID(create_dealership(client))
    db_session.execute(
        Dealership.__table__.update().where(Dealership.id == dealership_id).values(is_test_dealership=marked)
    )
    db_session.commit()
    return dealership_id


def test_a_platform_admin_drains_over_the_api(client, db_session, worker_consumers):
    _publish(db_session, count=2)

    answer = client.post("/v1/platform/outbox/drain", headers=platform_admin_headers())

    assert answer.status_code == 200, answer.text
    assert answer.json() == {"rounds": 2, "claimed": 2, "published": 2, "retried": 0, "deadLettered": 0, "morePending": False}
    assert _statuses(db_session) == {"published": 2}


def test_anyone_but_platform_staff_is_refused_and_nothing_is_delivered(client, db_session, worker_consumers):
    _publish(db_session)

    answer = client.post("/v1/platform/outbox/drain", headers=_dealer_headers(uuid.uuid4()))

    assert answer.status_code == 403
    assert _statuses(db_session) == {"pending": 1}


def test_production_refuses_the_drain_its_worker_delivers_there(client, db_session, monkeypatch, worker_consumers):
    _in(monkeypatch, DeploymentEnvironment.PRODUCTION)
    _publish(db_session)

    answer = client.post("/v1/platform/outbox/drain", headers=platform_admin_headers())

    assert answer.status_code == 403
    assert answer.json()["error"]["details"]["reason"] == "outbox_drain_not_in_production"
    assert _statuses(db_session) == {"pending": 1}


# --- KAN-962 PR-6 (Anto's D2 = A): the test Betrieb's manager may drain, never in production -----


@pytest.mark.parametrize(
    "environment", [DeploymentEnvironment.STAGING, DeploymentEnvironment.DEVELOPMENT, DeploymentEnvironment.TEST]
)
def test_the_test_betriebs_manager_drains_outside_production(client, db_session, monkeypatch, worker_consumers, environment):
    _in(monkeypatch, environment)
    test_betrieb = _betrieb(client, db_session, marked=True)
    _publish(db_session, count=2)

    answer = client.post("/v1/platform/outbox/drain", headers=_dealer_headers(test_betrieb))

    assert answer.status_code == 200, answer.text
    assert answer.json()["published"] == 2
    assert _statuses(db_session) == {"published": 2}


def test_production_refuses_the_test_betriebs_manager_too(client, db_session, monkeypatch, worker_consumers):
    _in(monkeypatch, DeploymentEnvironment.PRODUCTION)
    test_betrieb = _betrieb(client, db_session, marked=True)
    _publish(db_session)

    answer = client.post("/v1/platform/outbox/drain", headers=_dealer_headers(test_betrieb))

    assert answer.status_code == 403
    assert answer.json()["error"]["details"]["reason"] == "outbox_drain_not_in_production"
    assert _statuses(db_session) == {"pending": 1}


def test_a_colleague_of_the_test_betrieb_and_the_manager_of_another_are_refused(
    client, db_session, monkeypatch, worker_consumers
):
    _in(monkeypatch, DeploymentEnvironment.STAGING)
    test_betrieb = _betrieb(client, db_session, marked=True)
    other = _betrieb(client, db_session, marked=False)
    _publish(db_session)

    for headers in (_dealer_headers(test_betrieb, manager=False), _dealer_headers(other)):
        answer = client.post("/v1/platform/outbox/drain", headers=headers)
        assert answer.status_code == 403, answer.text
        assert "reason" not in (answer.json()["error"].get("details") or {})
    assert _statuses(db_session) == {"pending": 1}
