"""Integration's contribution to the Betrieb's status page (KAN-223; D-A-38,
FR-A-43): one item per enabled connection of the Betrieb, derived from the
connection's own state on every read — the status page never computes a
source's health itself.

- `error` (the last «Test connection» failed) → blocked;
- `expired`, or `expires_at` reached → blocked (Anto, 2026-11-14: blocked once
  expired);
- `expires_at` within 30 days → warning (Anto, 2026-11-14: a warning from 30
  days before expiry). This context tells the managers only on exactly
  T-30/14/7 (`administration.integration_expiring`, KAN-222), never at
  expiry: the item says `notified_by_source` only once such a notice for this
  expiry was really sent (its `integration_notification` row, sent no earlier
  than 30 days before `expires_at`) — otherwise the status job announces it;
- `not_configured` (created or re-enabled, not tested since) → warning: the
  connection has not proved that its credentials work;
- `connected` → ok.

KAN-217 PR-8 (Anto, 2026-12-11, Q2 option 1): a messaging connection whose
delivery reports cannot arrive adds a second item, a warning — WhatsApp
without the Meta App Secret (`deliveryReportsNotSetUp`, linking to the
connection's card, where the manager sets it and copies the webhook URL and
verify token), and SMS or WhatsApp on a deployment with no public API address
(`deliveryReportsUnavailable`: nothing on the dealer side fixes it, so no
link). Until then the messages stay «Gesendet».

A connection switched off (`enabled` false, `disabled`) is the Betrieb's
deliberate choice and is not an item, and neither is one to the demo provider
where a dealer is never shown it (KAN-1637, `demo_providers.py`). Platform-scope connections have no
Betrieb and are not read here; Nexotec's Business Profile client, the one that
serves Betriebe, has its own source (`gbp_status.py`, KAN-776). Registered with `app.core.status` by
`app/status_registry.py`; platform never imports this module.
"""

import datetime as dt
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.relative_dates import day_in_session_zone
from app.core.status import StatusItem, StatusState
from app.core.text_collation import TextSortKey
from app.integration.adapters.messaging_base import META_WHATSAPP, TWILIO
from app.integration.models.connection import ConnectionScope, ConnectionStatus, IntegrationConnection
from app.integration.models.notification import IntegrationNotification, NotificationKind
from app.integration.models.provider import IntegrationProvider
from app.integration.models.secret_ref import IntegrationSecretRef, SecretSlot
from app.integration.services.demo_providers import connection_shown_to_dealers
from app.integration.settings import public_api_base_url

SOURCE = "integration"
EXPIRY_WARNING_DAYS = 30
_LINK = "/administration/advanced/integrations"


def _expiry_announced(connection: IntegrationConnection, last_warning_sent: dt.date | None) -> bool:
    """Whether this context already sent an expiry notice for the current
    expiry — one sent before the 30-day window was about an earlier one. Both
    days are Swiss days, as `sent_date` is (KAN-1795), and the window opens on the
    Swiss day the countdown says 30 — 30 calendar days before the expiry's Swiss
    day, never the Swiss day of the instant 30 × 24 h earlier, which a change to
    or from summer time in between moves by one."""

    if connection.expires_at is None or last_warning_sent is None:
        return False
    return last_warning_sent >= day_in_session_zone(connection.expires_at) - dt.timedelta(days=EXPIRY_WARNING_DAYS)


def _item(
    connection: IntegrationConnection, provider_name: str, now: dt.datetime, last_warning_sent: dt.date | None
) -> StatusItem:
    params: dict[str, str | int] = {"connection": connection.display_name, "provider": provider_name}
    notified_by_source = False
    expires_at = connection.expires_at
    if connection.status == ConnectionStatus.ERROR:
        state, message = StatusState.BLOCKED, "error"
    elif connection.status == ConnectionStatus.EXPIRED or (expires_at is not None and expires_at <= now):
        state, message = StatusState.BLOCKED, "expired"
    elif expires_at is not None and expires_at - now <= dt.timedelta(days=EXPIRY_WARNING_DAYS):
        state, message = StatusState.WARNING, "expiring"
        # Whole days left, counted from now (elapsed time, no calendar day): it may read one less than the
        # notice's Swiss-day countdown late in the evening (KAN-1795, decided so).
        params["days"] = max(0, (expires_at - now).days)
        notified_by_source = _expiry_announced(connection, last_warning_sent)
    elif connection.status == ConnectionStatus.NOT_CONFIGURED:
        state, message = StatusState.WARNING, "notTested"
    else:
        state, message = StatusState.OK, "ok"
    return StatusItem(
        key=f"integration.connection.{connection.id}",
        source=SOURCE,
        state=state,
        message_key=f"statusPage.items.integration.{message}",
        link=_LINK,
        params=params,
        notified_by_source=notified_by_source,
    )


def _delivery_reports_item(
    connection: IntegrationConnection, provider_code: str, provider_name: str, app_secret_set: bool
) -> StatusItem | None:
    if provider_code not in (TWILIO, META_WHATSAPP):
        return None
    params: dict[str, str | int] = {"connection": connection.display_name, "provider": provider_name}
    if public_api_base_url() is None:
        message, link = "deliveryReportsUnavailable", None
    elif provider_code == META_WHATSAPP and not app_secret_set:
        message, link = "deliveryReportsNotSetUp", _LINK
    else:
        return None
    return StatusItem(
        key=f"integration.delivery_reports.{connection.id}",
        source=SOURCE,
        state=StatusState.WARNING,
        message_key=f"statusPage.items.integration.{message}",
        link=link,
        params=params,
    )


class IntegrationStatusProvider:
    source = SOURCE

    def items(self, db: Session, *, dealership_id: uuid.UUID, now: dt.datetime) -> list[StatusItem]:
        rows = db.execute(
            select(IntegrationConnection, IntegrationProvider.display_name, IntegrationProvider.provider_code)
            .join(IntegrationProvider, IntegrationProvider.id == IntegrationConnection.provider_id)
            .where(
                IntegrationConnection.scope == ConnectionScope.TENANT,
                IntegrationConnection.tenant_id == dealership_id,
                IntegrationConnection.enabled.is_(True),
                IntegrationConnection.status != ConnectionStatus.DISABLED,
                connection_shown_to_dealers(),
            )
            .order_by(
                TextSortKey(IntegrationProvider.display_name),
                TextSortKey(IntegrationConnection.display_name),
                IntegrationConnection.id,
            )
        ).all()
        warnings: dict[uuid.UUID, dt.date] = {}
        if rows:
            for connection_id, last_sent in db.execute(
                select(IntegrationNotification.connection_id, func.max(IntegrationNotification.sent_date))
                .where(
                    IntegrationNotification.tenant_id == dealership_id,
                    IntegrationNotification.kind == NotificationKind.EXPIRY_WARNING,
                    IntegrationNotification.connection_id.in_([connection.id for connection, _, _ in rows]),
                )
                .group_by(IntegrationNotification.connection_id)
            ).all():
                if connection_id is not None:
                    warnings[connection_id] = last_sent
        with_app_secret = set(
            db.scalars(
                select(IntegrationSecretRef.connection_id).where(
                    IntegrationSecretRef.slot == SecretSlot.APP_SECRET,
                    IntegrationSecretRef.connection_id.in_([connection.id for connection, _, _ in rows]),
                )
            ).all()
        ) if rows else set()
        items: list[StatusItem] = []
        for connection, provider_name, provider_code in rows:
            items.append(_item(connection, provider_name, now, warnings.get(connection.id)))
            reports = _delivery_reports_item(connection, provider_code, provider_name, connection.id in with_app_secret)
            if reports is not None:
                items.append(reports)
        return items
