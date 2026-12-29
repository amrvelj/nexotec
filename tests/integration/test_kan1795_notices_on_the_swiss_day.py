"""KAN-1795: an integration notice's day — the days an expiry warning counts down, its `sent_date`, the
break-glass notice's and the support digest's — is the Swiss day the manager reads, not the UTC clock's.
Each test runs at 23:30 UTC, when Switzerland is already on the next day."""

import datetime as dt
import uuid

from app.integration.models.connection import IntegrationConnection
from app.integration.models.notification import IntegrationNotification, NotificationKind
from app.integration.services import notifications as notification_service
from app.integration.services import status as status_service
from tests.integration.test_integration_notifications import _make_connection, _make_manager, _make_provider

_LATE_EVENING_UTC = dt.datetime(2026, 8, 31, 23, 30, tzinfo=dt.UTC)  # 1 September, 01:30 in Switzerland
_SWISS_DAY = dt.date(2026, 9, 1)


def _at_late_evening(monkeypatch):
    monkeypatch.setattr(notification_service, "utcnow", lambda: _LATE_EVENING_UTC)


def test_the_expiry_warning_counts_swiss_days_and_is_sent_on_the_swiss_day(db_session, monkeypatch):
    _at_late_evening(monkeypatch)
    provider = _make_provider(db_session)
    tenant_id = uuid.uuid4()
    _make_manager(db_session, tenant_id=tenant_id, email="late@example.com")
    # 1 October in Switzerland: 30 Swiss days ahead, 31 by the UTC calendar.
    _make_connection(db_session, provider, tenant_id=tenant_id, expires_at=dt.datetime(2026, 10, 1, 12, 0, tzinfo=dt.UTC))

    sent = notification_service.check_and_send_expiry_warnings(db_session)

    assert [(row.threshold_days, row.sent_date) for row in sent] == [(30, _SWISS_DAY)]


def test_an_expiry_late_on_a_utc_day_counts_on_the_swiss_day_it_falls_on(db_session, monkeypatch):
    """A pin, not a red test: it fails when the expiry's day is read on the UTC calendar while today is the
    Swiss day (30 September − 1 September is 29, and nothing would be sent)."""
    _at_late_evening(monkeypatch)
    provider = _make_provider(db_session)
    tenant_id = uuid.uuid4()
    _make_manager(db_session, tenant_id=tenant_id, email="late2@example.com")
    # 30 September 23:30 UTC is 1 October in Switzerland: 30 Swiss days from 1 September.
    _make_connection(db_session, provider, tenant_id=tenant_id, expires_at=dt.datetime(2026, 9, 30, 23, 30, tzinfo=dt.UTC))

    sent = notification_service.check_and_send_expiry_warnings(db_session)

    assert [row.threshold_days for row in sent] == [30]


def test_the_break_glass_notice_and_the_digest_carry_the_swiss_day(db_session, monkeypatch):
    _at_late_evening(monkeypatch)
    provider = _make_provider(db_session)
    tenant_id = uuid.uuid4()
    _make_manager(db_session, tenant_id=tenant_id, email="glass@example.com")
    connection = _make_connection(db_session, provider, tenant_id=tenant_id)

    notification_service.notify_break_glass_access(db_session, connection=connection, actor_id=uuid.uuid4(), reason="ticket")
    warning = IntegrationNotification(
        connection_id=connection.id, tenant_id=tenant_id, kind=NotificationKind.EXPIRY_WARNING, threshold_days=30,
        sent_date=_SWISS_DAY, recipient="x", summary="x",
    )
    digest = notification_service.send_daily_support_digest(db_session, warnings=[warning])

    glass = db_session.query(IntegrationNotification).filter_by(kind=NotificationKind.BREAK_GLASS_ACCESS).one()
    assert glass.sent_date == _SWISS_DAY
    assert digest is not None and digest.sent_date == _SWISS_DAY


def test_the_status_page_reads_a_warning_against_the_swiss_window():
    # The window opens 30 days before the expiry: 2 October 01:30 in Switzerland → 2 September there.
    connection = IntegrationConnection(expires_at=dt.datetime(2026, 10, 1, 23, 30, tzinfo=dt.UTC))

    assert status_service._expiry_announced(connection, dt.date(2026, 9, 2)) is True
    assert status_service._expiry_announced(connection, dt.date(2026, 9, 1)) is False


def test_the_status_window_counts_calendar_days_across_a_change_of_summer_time():
    # Expires 10 November 23:30 in Switzerland (22:30 UTC, winter time); the 30-day warning went on 11 October
    # (summer time). The instant 30 × 24 h earlier is 11 October 22:30 UTC, 12 October 00:30 Swiss summer
    # time: the 12th would be wrong by a day, so the notice already sent would read as not sent.
    connection = IntegrationConnection(expires_at=dt.datetime(2026, 11, 10, 22, 30, tzinfo=dt.UTC))

    assert status_service._expiry_announced(connection, dt.date(2026, 10, 11)) is True
    assert status_service._expiry_announced(connection, dt.date(2026, 10, 10)) is False
