"""Marketplace feed transmission (WP-7 PR-9, ADR-062, KAN-27).

`services/publishing.py`'s `publish()`/`unpublish()` only ever change
local INTENT (`StockItemPublishing.state`) — this module is the only
place that actually reaches a marketplace, and it is reached only from
the outbox consumer (`app/inventory/consumers.py`), never synchronously
from the publish/unpublish API call itself. Both events re-trigger the
exact same thing here: recompute and re-send the COMPLETE currently-
published set for that (tenant, channel), never a per-item diff.
AS24i's own full-delivery semantics (§4.2 of its specification; see
`app/integration/adapters/autoscout24.py`'s docstring) are why: an object missing from a delivered file is DELETED
at the marketplace, so unpublish achieves its destructive effect for
free by simply not appearing in the next feed — there is no separate
"delete" call to make, and there must not be, since the two would drift.

THE SAFETY RULE THIS MODULE EXISTS TO ENFORCE ("a truncated set is never
sent" — KAN-27's own exit criterion 3): every currently-published item's
listing is BUILT and VALIDATED first, entirely locally, before anything
is sent. If validating even one fails, the ENTIRE transmission is
refused — nothing reaches the marketplace, the item(s) that failed are
marked `FAILED` with why, and every other item's `transmission_status` is
left exactly as it was. Sending a feed that silently dropped the one bad
item would unpublish it at the marketplace without telling anyone —
exactly the danger ADR-062 names.

TWO PHASES, TWO DIFFERENT GATEWAY ENTRY POINTS, DELIBERATELY:
validation (`app.integration.public.resolve_adapter`) does no provider
I/O at all, so it must never touch `call_capability`'s call-log/circuit-
breaker machinery — that machinery exists to track the CONNECTION's own
health, and a dealer's own missing colour or body style is not a
connection problem. Only once every listing has validated cleanly does
this module enter `call_capability` at all, for the one real network
call (`transmit_feed`) that actually reaches AS24i. An earlier version of
this module ran validation INSIDE `call_capability`'s own `with` block
and `return`ed early on a validation failure — a `return` from inside a
`with` block is normal completion, not an exception, so `call_capability`
recorded that as a SUCCESSFUL call and reset the circuit breaker's
failure count even though zero bytes had been sent. Splitting the two
phases across `resolve_adapter` and `call_capability` closes that gap:
nothing is logged, and no circuit state changes, unless a real
transmission was actually attempted.
"""

import uuid
from decimal import Decimal
from typing import cast

from sqlalchemy import select, true
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.integration.public import (
    MARKETPLACE_PUBLISH_CAPABILITY,
    CircuitOpenError,
    MarketplaceAdapter,
    MarketplaceListing,
    MarketplaceListingError,
    MarketplaceTransmissionError,
    ProviderGatewayError,
    call_capability,
    get_enabled_connection,
    resolve_adapter,
)
from app.inventory.models.stock_item import StockItem
from app.inventory.models.stock_item_publishing import (
    MarketplaceChannel,
    PublishingState,
    StockItemPublishing,
    TransmissionStatus,
)
from app.inventory.services.listing_identity import (
    BODY_STYLE_NOT_WORDED_MESSAGE,
    ListingIdentity,
    body_style_not_worded,
    listing_identities,
)

# One label for both sides: Integration keeps a connection declaring it
# enabled until Stock has withdrawn its feed (KAN-218).
_CAPABILITY = MARKETPLACE_PUBLISH_CAPABILITY

# Any of these means "the connection itself refused before a real call
# was even attempted" — caught identically at both the validation-adapter
# resolution step and the real transmission step, in both cases marking
# every currently-published row FAILED rather than propagating and
# crashing the outbox consumer.
_GATEWAY_REFUSAL_ERRORS = (ProviderGatewayError, CircuitOpenError)
# What `assemble_and_transmit` re-raises: the connection refused a feed that validated (KAN-1032:
# the feed window's pass catches exactly these and tries again later).
DELIVERY_REFUSED_ERRORS = (*_GATEWAY_REFUSAL_ERRORS, MarketplaceTransmissionError)


def _resolve_price(item: StockItem) -> Decimal:
    # NOT `effective_price or list_price or Decimal(0)` — Decimal("0.00")
    # is falsy in Python, so that would silently substitute list_price
    # for a listing whose real, dealer-entered price genuinely is zero.
    # compute_blocking_conditions (services/publishing.py) already uses
    # the correct `is None` check for the same fact; this mirrors it.
    if item.effective_price is not None:
        return item.effective_price
    if item.list_price is not None:
        return item.list_price
    return Decimal(0)


def _build_listing(item: StockItem, row: StockItemPublishing, identity: ListingIdentity) -> MarketplaceListing:
    # KAN-925: make, model and the rest of the car's identity come from its
    # configuration, else its vehicle record (`listing_identity.py`) —
    # never from splitting `vehicle_label`. A car naming neither is handed
    # over with an empty make, which the adapter refuses by field.
    return MarketplaceListing(
        stock_item_id=str(item.id),
        make=identity.make or "",
        model=identity.model or "",
        body_style=item.body_style,
        condition=item.condition.value,
        exterior_colour=item.exterior_colour or "",
        # Passed through as-is, including None — a missing odometer
        # reading must fail validate_listing the same way a missing
        # colour does, never silently transmit "0 km" as a real fact.
        odometer_km=item.odometer_km,
        price=_resolve_price(item),
        first_registration_date=item.first_registration_date,
        model_year=identity.model_year,
        image_urls=[],
        model_detail=identity.model_detail,
        vehicle_kind=identity.vehicle_kind,
        # The channel's public texts; `haendlerbemerkungen` is never handed over.
        title=row.zusatztitel,
        description=row.bemerkungen,
        condition_text=row.zustandsbeschreibung,
        equipment_features=identity.equipment_features,
    )


def _mark(rows: list[StockItemPublishing], *, status: TransmissionStatus, error: str | None, now) -> None:
    for row in rows:
        row.transmission_status = status
        row.last_transmission_error = error
        row.last_attempted_at = now


def _withdrawn_rows(db: Session, *, tenant_id: uuid.UUID, channel: MarketplaceChannel) -> list[StockItemPublishing]:
    """KAN-718: the rows no longer published whose listing the marketplace
    still holds — the feed being assembled withdraws them (full delivery:
    what it omits is deleted there)."""

    return list(
        db.scalars(
            select(StockItemPublishing).where(
                StockItemPublishing.tenant_id == tenant_id,
                StockItemPublishing.channel == channel,
                StockItemPublishing.state != PublishingState.PUBLISHED,
                StockItemPublishing.at_marketplace.is_(True),
            )
        ).all()
    )


def _mark_delivered(
    db: Session, *, tenant_id: uuid.UUID, channel: MarketplaceChannel, delivered: list[StockItemPublishing], now
) -> None:
    """KAN-718: the marketplace accepted a feed holding exactly `delivered`:
    those are at the marketplace, every other row of the Betrieb and
    channel is not — a withdrawn one's unpublish has reached it."""

    delivered_ids = {row.id for row in delivered}
    for row in delivered:
        row.at_marketplace = True
    gone = db.scalars(
        select(StockItemPublishing).where(
            StockItemPublishing.tenant_id == tenant_id,
            StockItemPublishing.channel == channel,
            StockItemPublishing.at_marketplace.is_(True),
            StockItemPublishing.id.not_in(delivered_ids) if delivered_ids else true(),
        )
    ).all()
    for row in gone:
        row.at_marketplace = False
        row.transmission_status = TransmissionStatus.TRANSMITTED
        row.last_transmission_error = None
        row.last_attempted_at = now


def assemble_and_transmit(db: Session, *, tenant_id: uuid.UUID, channel: MarketplaceChannel) -> None:
    """The channel's whole feed — every listing published — delivered
    (full delivery). KAN-718: a feed that cannot go out also leaves every
    listing unpublished since the last delivered feed live at the
    marketplace; those rows are marked FAILED too, never left reading as a
    clean unpublish, and keep `at_marketplace` for inventory's
    reconciliation and offboarding's withdrawal."""

    # Stamped before anything is read (KAN-957): a re-send consumer skips a fact older than a
    # delivered feed's `last_attempted_at`, so that time must not be later than the feed's content.
    now = utcnow()
    rows = list(
        db.scalars(
            select(StockItemPublishing).where(
                StockItemPublishing.tenant_id == tenant_id,
                StockItemPublishing.channel == channel,
                StockItemPublishing.state == PublishingState.PUBLISHED,
            )
        ).all()
    )
    withdrawn = _withdrawn_rows(db, tenant_id=tenant_id, channel=channel)

    connection = get_enabled_connection(db, tenant_id=tenant_id, provider_code=channel.value)
    if connection is None:
        # Genuinely no connection to try — true for a dealer who hasn't
        # connected this channel yet. A zero-row `rows` (nothing currently published) is a legitimate
        # no-op here, not an error — there is nothing to mark.
        _mark([*rows, *withdrawn], status=TransmissionStatus.FAILED,
              error=f"No {channel.value} connection configured for this dealership.", now=now)
        db.commit()
        return

    items_by_id = {
        item.id: item
        for item in db.scalars(select(StockItem).where(StockItem.id.in_(r.stock_item_id for r in rows))).all()
    }

    # -- phase 1: validate every listing locally — no provider I/O, so no
    # call_capability, no call-log row, no circuit-breaker involvement.
    try:
        adapter = cast(MarketplaceAdapter, resolve_adapter(db, connection))
    except _GATEWAY_REFUSAL_ERRORS as exc:
        _mark([*rows, *withdrawn], status=TransmissionStatus.FAILED, error=str(exc), now=now)
        db.commit()
        return

    identities = listing_identities(db, items_by_id.values())

    listings: list[MarketplaceListing] = []
    failed_rows: list[StockItemPublishing] = []
    failure_messages: dict[uuid.UUID, str] = {}
    for row in rows:
        item = items_by_id.get(row.stock_item_id)
        if item is None:
            failed_rows.append(row)
            failure_messages[row.id] = "Stock item no longer exists."
            continue
        listing = _build_listing(item, row, identities[item.id])
        if body_style_not_worded(db, item, channel):
            # KAN-1665 (ADR-530): published before its body became a code the file cannot word; the raw code
            # would go out, so the feed is refused as for any listing that cannot be mapped.
            failed_rows.append(row)
            failure_messages[row.id] = f"Aufbau: {BODY_STYLE_NOT_WORDED_MESSAGE}"
            continue
        try:
            adapter.validate_listing(listing)
        except MarketplaceListingError as exc:
            failed_rows.append(row)
            failure_messages[row.id] = f"{exc.field}: {exc}"
            continue
        listings.append(listing)

    if failed_rows:
        # Refuse the WHOLE feed — a listing that validated cleanly is not
        # sent either. Only the failing item(s) are marked; a previously-
        # TRANSMITTED item that still validates fine keeps that status,
        # since the marketplace's own last-known-good feed is still live
        # and still correct for it. transmit_feed is never called, and
        # call_capability is never entered — nothing to log.
        _mark(failed_rows, status=TransmissionStatus.FAILED, error=None, now=now)
        for row in failed_rows:
            row.last_transmission_error = failure_messages[row.id]
        # KAN-718: the refused feed was to withdraw these too; they stay live.
        _mark(withdrawn, status=TransmissionStatus.FAILED,
              error="The feed was not sent: another listing failed validation.", now=now)
        db.commit()
        return

    # -- phase 2: every listing validated — the one real network call,
    # through call_capability so it is logged and counted toward this
    # connection's own health, success or failure.
    try:
        with call_capability(db, connection=connection, capability=_CAPABILITY) as resolved_adapter:
            cast(MarketplaceAdapter, resolved_adapter).transmit_feed(listings)
    except DELIVERY_REFUSED_ERRORS as exc:
        # Mark FAILED for visibility (a dealer/support seeing the row
        # mid-retry should not see it as still PENDING), then RE-RAISE —
        # unlike a validation refusal (permanent until a human fixes the
        # data) or a missing connection (permanent until one is
        # configured), everything reaching this except clause is by
        # definition about the CONNECTION, at a moment every listing had
        # already validated cleanly. That is exactly the kind of transient
        # failure a retry exists for: the outbox's (app/core/outbox_worker.py,
        # MAX_ATTEMPTS=5) for the publish/unpublish consumers, the feed
        # window's backoff for a change's feed (KAN-1032) — catching it here
        # and returning normally would tell either nothing went wrong.
        _mark([*rows, *withdrawn], status=TransmissionStatus.FAILED, error=str(exc), now=now)
        db.commit()
        raise

    _mark(rows, status=TransmissionStatus.TRANSMITTED, error=None, now=now)
    _mark_delivered(db, tenant_id=tenant_id, channel=channel, delivered=rows, now=now)
    db.commit()


def withdraw_feed(db: Session, *, tenant_id: uuid.UUID, channel: MarketplaceChannel) -> bool:
    """KAN-218 (Anto, 2026-11-14, Q3 A): an offboarded Betrieb's whole feed
    for `channel` is withdrawn — an EMPTY feed delivered through the
    gateway, which under full delivery deletes every one of its objects at
    the marketplace. Unlike `assemble_and_transmit` nothing is validated
    (there is no listing to validate) and nothing here commits: the caller
    marks its listings unpublished only once this returned, in the same
    transaction, so a failed delivery leaves them live for the retry.

    False when the Betrieb has no enabled connection for the channel — the
    caller decides whether that is fine (nothing was ever delivered) or
    leaves a feed live at the marketplace. A connection's refusal or a
    failed delivery propagates (the outbox retries, then dead-letters)."""

    connection = get_enabled_connection(db, tenant_id=tenant_id, provider_code=channel.value)
    if connection is None:
        return False
    with call_capability(db, connection=connection, capability=_CAPABILITY) as resolved_adapter:
        cast(MarketplaceAdapter, resolved_adapter).transmit_feed([])
    # KAN-718: the empty feed was accepted — nothing of the Betrieb is left there.
    _mark_delivered(db, tenant_id=tenant_id, channel=channel, delivered=[], now=utcnow())
    return True
