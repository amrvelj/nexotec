"""KAN-1137 (ADR-355, an addendum to ADR-350): a burst of refused calls on the providers' delivery-report webhooks
writes a bounded number of rows and resolves Meta's App Secret at most once per connection while it
is kept; a genuine report still passes during the burst; a new App Secret is read at once.

The webhook routes, the 404-for-every-refusal rule and the signature-before-parse order are KAN-217
PR-8's (`test_kan217_delivery_reports.py`); this file only adds the bounds."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.base import utcnow
from app.integration.models.mail import DeliveryChannel, DeliveryStatus
from app.integration.services import delivery_reports, secrets_backend, webhook_guard
from app.integration.services.webhook_guard import GUARD, WebhookGuard
from tests.integration.test_kan217_delivery_reports import (
    _WAMID,
    _calls,
    _delivery,
    _meta,
    _meta_connection,
    _reload,
    _sign,
    _statuses_body,
)

_FORGED = "sha256=" + "0" * 64


@pytest.fixture(autouse=True)
def _fresh_guard():
    GUARD.reset()
    yield
    GUARD.reset()


@pytest.fixture
def resolutions(monkeypatch) -> list[uuid.UUID]:
    seen: list[uuid.UUID] = []

    def resolve(*, connection_id, slot):
        assert slot == "app_secret"
        seen.append(connection_id)
        return "invented-app-secret-kan217-pr8"

    monkeypatch.setattr(secrets_backend, "resolve_secret", resolve)
    return seen


def _audited(db) -> int:
    return len(db.scalars(select(AuditEvent).where(AuditEvent.action == "secret_resolved")).all())


def _forge(client, connection_id, n: int, *, address: str) -> None:
    body = _statuses_body((_WAMID, "read", None))
    for _ in range(n):
        response = _meta(client, connection_id, body, signature=_FORGED, headers={"X-Forwarded-For": address})
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


def test_a_burst_of_forged_calls_writes_a_bounded_number_of_rows_and_reads_the_secret_once(
    client, db_session, resolutions
):
    connection = _meta_connection(db_session)
    # Many addresses, so the per-address bound does not end the burst first.
    for i in range(5):
        _forge(client, connection.id, 10, address=f"203.0.113.{i}")

    assert resolutions == [connection.id]
    assert _audited(db_session) == 1
    assert len(_calls(db_session, connection)) == webhook_guard.LOGGED_REFUSALS_PER_CONNECTION


def test_a_genuine_report_passes_during_the_burst_from_the_bursts_own_address(client, db_session, resolutions):
    connection = _meta_connection(db_session)
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.WHATSAPP, provider_message_id=_WAMID)
    _forge(client, connection.id, webhook_guard.REFUSED_PER_ADDRESS - 1, address="203.0.113.1")

    genuine = _meta(client, connection.id, _statuses_body((_WAMID, "delivered", None)),
                    headers={"X-Forwarded-For": "203.0.113.1"})

    assert genuine.status_code == 200, genuine.text
    assert _reload(db_session, delivery).status == DeliveryStatus.DELIVERED
    assert resolutions == [connection.id]


def test_a_providers_refused_calls_on_one_connection_never_block_another(client, db_session, resolutions):
    # Meta's egress posts to a connection whose App Secret is wrong (every call refused) and to a healthy
    # one: the refusals fill only the broken connection's window.
    meta = "157.240.0.10"
    broken = _meta_connection(db_session)
    healthy = _meta_connection(db_session)
    delivery = _delivery(db_session, healthy, channel=DeliveryChannel.WHATSAPP, provider_message_id=_WAMID)
    _forge(client, broken.id, webhook_guard.REFUSED_PER_ADDRESS + 5, address=meta)
    assert GUARD.address_blocked(meta, f"meta:{broken.id}")

    genuine = _meta(client, healthy.id, _statuses_body((_WAMID, "delivered", None)), headers={"X-Forwarded-For": meta})

    assert genuine.status_code == 200, genuine.text
    assert _reload(db_session, delivery).status == DeliveryStatus.DELIVERED


def test_an_address_that_used_up_its_refusals_on_a_connection_is_refused_there_before_any_lookup(
    client, db_session, resolutions, monkeypatch
):
    connection = _meta_connection(db_session)
    _forge(client, connection.id, webhook_guard.REFUSED_PER_ADDRESS, address="203.0.113.9")
    assert GUARD.address_blocked("203.0.113.9", f"meta:{connection.id}")
    looked_up: list[uuid.UUID] = []
    monkeypatch.setattr(delivery_reports, "meta_connection", lambda db, cid: looked_up.append(cid))

    # Even a correctly signed call from that address to that connection is the same 404 now, unlooked-up.
    body = _statuses_body((_WAMID, "delivered", None))
    blocked = _meta(client, connection.id, body, headers={"X-Forwarded-For": "203.0.113.9"})
    assert blocked.status_code == 404
    assert looked_up == []


def test_the_address_is_the_last_forwarded_entry_never_the_callers_own(client, db_session, resolutions):
    connection = _meta_connection(db_session)
    # The caller writes a fresh first entry each time; the proxy's appended last entry is what counts.
    body = _statuses_body((_WAMID, "read", None))
    for i in range(webhook_guard.REFUSED_PER_ADDRESS):
        _meta(client, connection.id, body, signature=_FORGED, headers={"X-Forwarded-For": f"10.0.0.{i}, 203.0.113.5"})
    assert GUARD.address_blocked("203.0.113.5", f"meta:{connection.id}")


def test_an_unknown_connection_probed_from_one_address_is_cut_off(client, db_session, resolutions):
    unknown = uuid.uuid4()
    body = _statuses_body((_WAMID, "read", None))
    for _ in range(webhook_guard.REFUSED_PER_ADDRESS):
        assert _meta(client, unknown, body, headers={"X-Forwarded-For": "203.0.113.6"}).status_code == 404
    assert GUARD.address_blocked("203.0.113.6", f"meta:{unknown}")
    assert resolutions == []


def test_a_new_app_secret_is_read_at_the_next_call(client, db_session, monkeypatch):
    connection = _meta_connection(db_session)
    delivery = _delivery(db_session, connection, channel=DeliveryChannel.WHATSAPP, provider_message_id=_WAMID)
    current = {"secret": "invented-old-secret"}
    monkeypatch.setattr(secrets_backend, "resolve_secret", lambda *, connection_id, slot: current["secret"])

    body = _statuses_body((_WAMID, "delivered", None))
    assert _meta(client, connection.id, body, signature=_sign(body, "invented-old-secret")).status_code == 200

    # The manager enters a new App Secret: the rotation moves `rotated_at` (services/connections.py).
    current["secret"] = "invented-new-secret"
    connection.rotated_at = utcnow()
    db_session.commit()

    read = _statuses_body((_WAMID, "read", None))
    assert _meta(client, connection.id, read, signature=_sign(read, "invented-new-secret")).status_code == 200
    assert _reload(db_session, delivery).status == DeliveryStatus.READ


# --- the guard itself, on a clock of its own --------------------------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_the_windows_slide_and_the_kept_secret_expires():
    clock = _Clock()
    guard = WebhookGuard(clock=clock)
    connection_id = uuid.uuid4()

    allowed = [guard.note_refusal("a", "t", connection_id)
               for _ in range(webhook_guard.LOGGED_REFUSALS_PER_CONNECTION + 2)]
    assert allowed.count(True) == webhook_guard.LOGGED_REFUSALS_PER_CONNECTION
    clock.now += webhook_guard.WINDOW_SECONDS + 1
    assert guard.note_refusal("a", "t", connection_id) is True
    assert not guard.address_blocked("a", "t")

    reads: list[int] = []
    resolve = lambda: reads.append(1) or "s"
    assert guard.secret(connection_id, ("v1",), resolve) == "s"
    guard.secret(connection_id, ("v1",), resolve)
    assert len(reads) == 1
    guard.secret(connection_id, ("v2",), resolve)  # a new version or rotation
    assert len(reads) == 2
    clock.now += webhook_guard.SECRET_TTL_SECONDS + 1
    guard.secret(connection_id, ("v2",), resolve)
    assert len(reads) == 3


def test_a_failed_resolution_keeps_nothing():
    guard = WebhookGuard()
    connection_id = uuid.uuid4()

    def fail() -> str:
        raise RuntimeError("unreachable")

    with pytest.raises(RuntimeError):
        guard.secret(connection_id, ("v",), fail)
    assert guard.secret(connection_id, ("v",), lambda: "s") == "s"


def test_memory_stays_bounded_under_many_addresses(monkeypatch):
    monkeypatch.setattr(webhook_guard, "_MAX_TRACKED", 50)
    guard = WebhookGuard()
    for i in range(500):
        guard.note_refusal(f"198.51.100.{i}", "t")
    assert len(guard._refusals_by_address) <= 50
