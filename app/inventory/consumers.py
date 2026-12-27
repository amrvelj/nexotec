"""The inventory context's outbox consumers. They run wherever the outbox
worker (`python -m app.worker`) is provisioned; `app/worker.py::
register_handlers` is the list of what is registered, with the event type
and `consumer_name` of each:

- `sales.contract.confirmed` -> `inventory.sales_contract_confirmed`
  (`handle_sales_contract_confirmed_message`, WP-7 PR-2): creates the
  pipeline stock item, a trade-in's carrying its valuation pointer (KAN-101).
- `sales.contract.cancelled` -> `inventory.sales_contract_cancelled`
  (`handle_sales_contract_cancelled_message`, KAN-158): releases the
  reservation a manual configuration's pipeline item holds, and deletes the
  trade-in's car nobody bought (KAN-1694,
  app.inventory.services.cancelled_trade_in).
- `inventory.stock_item.published` / `.unpublished` -> the marketplace
  transmission consumers `inventory.marketplace_transmission_on_publish` /
  `_on_unpublish` (`handle_stock_item_published_message` /
  `handle_stock_item_unpublished_message`, KAN-27, ADR-062).
- `sales.contract.created` / `.confirmed` / `.invoice_requested` /
  `.cancelled` / `.reopened` (KAN-928) -> `inventory.sales_contract_projection_on_*`
  (`handle_sales_contract_fact_message`, KAN-630): Stock's projection of the
  contracts its orphan sweep and «Einkauf stornieren» need
  (app.inventory.services.sales_contract; the names are its `CONSUMERS`).
- `platform.dealership.offboarded` -> `inventory.listings_withdrawn_on_offboarded`
  (`handle_dealership_offboarded_message`, KAN-218): every live marketplace
  listing of the offboarded Betrieb withdrawn — an empty feed through the
  gateway, then the listings unpublished and `inventory.dealership_listings.withdrawn`
  stated, on which Integration disables the marketplace connections
  (app.inventory.services.listing_withdrawal).
- `contact.merged` -> `inventory.contact_merged`
  (`handle_contact_merged_message`, KAN-465): an item whose supplier is the
  merged contact moves to the survivor, with its name
  (app.inventory.services.supplier_labels). KAN-464 PR-5 retired its
  pre-rename twin on `customer.merged` (ADR-210).
- `configuration.updated` -> `inventory.configuration_on_updated`
  (`handle_configuration_updated_message`, KAN-1310): the stock item holding the
  configuration takes its name, colour and body
  (app.inventory.services.configuration_label).
- `inventory.stock_item.listing_changed` / `.commercial_changed` ->
  `inventory.marketplace_transmission_on_listing_changed` /
  `_on_commercial_changed` (KAN-957): record that the channel's feed is due;
  `send_due_marketplace_feeds`, a pass of the worker's loop, sends it once the
  edits have gone quiet (KAN-1032, ADR-307).
"""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.contact.public import resolve_live_contact_id
from app.core.merge_chain import locked_end_of_chain
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item_publishing import (
    MarketplaceChannel,
    PublishingState,
    StockItemPublishing,
    TransmissionStatus,
)
from app.inventory.services import feed_window, listing_withdrawal, marketplace_transmission, vehicle_merge
from app.inventory.services.cancelled_trade_in import settle_trade_in_of_cancelled_contract
from app.inventory.services.configuration_label import follow_updated_configuration
from app.inventory.services.pipeline import handle_sales_contract_confirmed
from app.inventory.services.reservation import record_contract_cancelled
from app.inventory.services.sales_contract import apply_contract_message, reopen_count_of
from app.inventory.services.supplier_labels import repoint_merged_supplier
from app.inventory.services.supplier_lock import lock_supplier_contact

logger = logging.getLogger(__name__)


def handle_sales_contract_confirmed_message(db: Session, message: OutboxMessage) -> None:
    if message.tenant_id is None:
        raise ValueError(f"sales.contract.confirmed message {message.id} has no tenant_id.")
    handle_sales_contract_confirmed(db, tenant_id=message.tenant_id, payload=message.payload)


def _channel_of(message: OutboxMessage) -> MarketplaceChannel | None:
    """The message's channel, or None for one KAN-1081 retired (Carmarket, Autolina): a message
    written before the retirement is skipped, logged, never a dead letter — the channel's rows
    are gone and no feed ever left for it. Staging held no such message (counted 2026-12-08)."""

    value = message.payload["channel"]
    try:
        return MarketplaceChannel(value)
    except ValueError:
        logger.warning(
            "marketplace message for a retired channel skipped",
            extra={"messageId": str(message.id), "eventType": message.event_type, "channel": str(value)},
        )
        return None


def _handle_marketplace_transmission_message(db: Session, message: OutboxMessage) -> None:
    """Shared by both `inventory.stock_item.published` and
    `inventory.stock_item.unpublished` (KAN-27) — both re-trigger the
    exact same thing: recompute and re-send the complete currently-
    published set for this (tenant, channel). The event's own payload
    only ever carries `channel`; which item triggered it is irrelevant
    once the handler re-derives the full set from the database itself."""

    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    channel = _channel_of(message)
    if channel is None:
        return
    marketplace_transmission.assemble_and_transmit(db, tenant_id=message.tenant_id, channel=channel)


def handle_stock_item_published_message(db: Session, message: OutboxMessage) -> None:
    _handle_marketplace_transmission_message(db, message)


def handle_stock_item_unpublished_message(db: Session, message: OutboxMessage) -> None:
    _handle_marketplace_transmission_message(db, message)


def _resend_feed_after_change(
    db: Session, message: OutboxMessage, *, tenant_id: uuid.UUID, channel: MarketplaceChannel
) -> None:
    """KAN-957: the car (the message's aggregate) changed on `channel` at
    `occurred_at`. AS24 takes a full delivery, so the channel's whole feed is
    due again — unless it need not be:

    - the car is no longer published there: its unpublish has its own fact,
      whose consumer sends the feed without it;
    - a feed holding the car was delivered after the change (its row reads
      TRANSMITTED with a later `last_attempted_at`): that feed already carried
      the change. A failed attempt does not count.

    KAN-1032 (ADR-307): the consumer does not send the feed itself; it records
    that the feed is due (`feed_window.record_change`, in the harness's
    transaction), and the worker's pass sends it once the edits have gone quiet
    for 30 s, at most 5 minutes after the first — so a dealer's edits spaced
    further apart than the worker's poll lead to one delivery, not one each.
    `occurred_at` and the feed's stamp come from the writer's and the worker's
    clocks."""

    row = db.scalar(
        select(StockItemPublishing).where(
            StockItemPublishing.tenant_id == tenant_id,
            StockItemPublishing.stock_item_id == message.aggregate_id,
            StockItemPublishing.channel == channel,
        )
    )
    if row is None or row.state != PublishingState.PUBLISHED:
        return
    if (
        row.transmission_status == TransmissionStatus.TRANSMITTED
        and row.last_attempted_at is not None
        and row.last_attempted_at > message.occurred_at
    ):
        return
    feed_window.record_change(db, tenant_id=tenant_id, channel=channel, occurred_at=message.occurred_at)


def send_due_marketplace_feeds(session_factory: sessionmaker[Session], *, flush: bool = False) -> int:
    """KAN-1032 (ADR-307): the worker's pass over the feeds the change consumers
    recorded as due — each sent once its window has ended
    (app.inventory.services.feed_window); `flush` (staging's drain) sends every
    one now. Returns how many were tried. Anything the pass raises beyond a
    refused delivery (which it retries itself) is logged and never stops the
    worker's loop or fails the drain: the row stays, and reconciliation reports
    it once overdue."""

    try:
        feeds = feed_window.send_due(session_factory, flush=flush)
    except Exception:
        logger.exception("marketplace feed pass failed")
        return 0
    if feeds:
        logger.info("marketplace feeds sent", extra={"feeds": feeds})
    return feeds


def handle_stock_item_listing_changed_message(db: Session, message: OutboxMessage) -> None:
    """KAN-957: a published listing's texts or photos changed on one channel."""

    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    channel = _channel_of(message)
    if channel is None:
        return
    _resend_feed_after_change(db, message, tenant_id=message.tenant_id, channel=channel)


def handle_stock_item_commercial_changed_for_feed_message(db: Session, message: OutboxMessage) -> None:
    """KAN-957: the car's price (or another commercial field the feed carries)
    changed — `inventory.stock_item.commercial_changed` is already that fact
    (KAN-553, ADR-115); every channel the car is published on is re-sent."""

    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    channels = db.scalars(
        select(StockItemPublishing.channel).where(
            StockItemPublishing.tenant_id == message.tenant_id,
            StockItemPublishing.stock_item_id == message.aggregate_id,
            StockItemPublishing.state == PublishingState.PUBLISHED,
        )
    ).all()
    for channel in sorted(channels, key=lambda c: c.value):
        _resend_feed_after_change(db, message, tenant_id=message.tenant_id, channel=channel)


def handle_sales_contract_cancelled_message(db: Session, message: OutboxMessage) -> None:
    """KAN-158 — Stock records the cancellation and releases what the
    contract still holds; KAN-1694 — with the record, the contract's trade-in
    car is deleted, or stays and says why. Stock is the one writer of all
    three. The contract is the event's aggregate."""

    if message.tenant_id is None:
        raise ValueError(f"sales.contract.cancelled message {message.id} has no tenant_id.")
    contract_number = message.payload["contractNumber"]
    recorded = record_contract_cancelled(
        db,
        tenant_id=message.tenant_id,
        contract_id=message.aggregate_id,
        contract_label=contract_number,
        cancelled_at=message.occurred_at,
        reopen_count=reopen_count_of(message.payload),
    )
    if recorded:
        settle_trade_in_of_cancelled_contract(
            db, tenant_id=message.tenant_id, contract_id=message.aggregate_id, contract_number=contract_number
        )


def handle_sales_contract_fact_message(db: Session, message: OutboxMessage) -> None:
    """KAN-630 — one of Sales' five contract facts (KAN-928: the reopen) merged into Stock's
    projection (order-free, so redelivery and reordering change nothing; the
    harness makes a redelivery a no-op in the first place)."""

    apply_contract_message(db, message)


def handle_dealership_offboarded_message(db: Session, message: OutboxMessage) -> None:
    """KAN-218 (Anto, 2026-11-14, Q3 A): platform's fact that a Betrieb was
    offboarded; Stock withdraws its live listings on this consumer's own
    session and states `inventory.dealership_listings.withdrawn`, committed by
    the harness with the processed-event row."""

    dealership_id = uuid.UUID(message.payload["dealershipId"])
    if message.tenant_id is not None and message.tenant_id != dealership_id:
        raise ValueError(f"platform.dealership.offboarded message {message.id} names two businesses.")
    listing_withdrawal.withdraw_live_listings(
        db, tenant_id=dealership_id, causation_id=message.id, correlation_id=message.correlation_id
    )


def handle_configuration_updated_message(db: Session, message: OutboxMessage) -> None:
    """KAN-1310: a configuration changed (its aggregate); the stock car it
    describes follows it. Most configurations belong to no stock item, and
    then nothing happens."""

    if message.tenant_id is None:
        raise ValueError(f"configuration.updated message {message.id} has no tenant_id.")
    follow_updated_configuration(db, tenant_id=message.tenant_id, configuration_id=message.aggregate_id)


def handle_vehicle_merged_message(db: Session, message: OutboxMessage) -> None:
    """KAN-524: `vehicle.vehicle_mdm.merged` moves Stock's items onto the
    survivor (`services/vehicle_merge.py`)."""

    vehicle_merge.handle_vehicle_merged_message(db, message)


def handle_contact_merged_message(db: Session, message: OutboxMessage) -> None:
    """KAN-465 — a contact merge moves the stock items whose supplier is the
    duplicate (the booking's, and since KAN-1265 PR 9a-2 the order's) to the survivor, in Stock's own transaction (ADR-047; the merge
    writes nothing of Stock's). Delivery is unordered, so the survivor is
    re-read from its owner (the end of its merge chain), as Sales' consumer
    does (KAN-185); a chain that leaves the group or does not end falls back
    to the payload's survivor. Idempotent: a redelivery finds nothing left on
    the duplicate."""

    if message.tenant_id is None:
        raise ValueError(f"contact.merged message {message.id} has no tenant_id.")
    payload = message.payload or {}
    duplicate_id = uuid.UUID(payload["contactId"])
    survivor_id = uuid.UUID(payload["duplicateOfContactId"])
    # Before any stock item is read: a booking or an order naming the duplicate
    # in flight commits first (and is moved below) or waits and reads it merged.
    lock_supplier_contact(db, duplicate_id)
    group_id = message.tenant_id
    # KAN-1001: the end of the chain read again under its lock, so a later
    # merge's consumer cannot pass it before this one has moved its items.
    target_id = locked_end_of_chain(
        survivor_id,
        resolve_end=lambda start: resolve_live_contact_id(db, group_id=group_id, contact_id=start) or start,
        lock=lambda contact_id: lock_supplier_contact(db, contact_id),
    )
    repoint_merged_supplier(db, group_id=message.tenant_id, duplicate_id=duplicate_id, target_id=target_id)
