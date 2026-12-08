"""A marketplace feed that is due to go out again (KAN-1032, ADR-307).

AutoScout24 takes a full delivery: every change to a published car sends the
channel's whole feed. A dealer typing a description saves every half second
of pause, and each save is a fact (`inventory.stock_item.listing_changed`,
KAN-957). Instead of sending a feed per fact, the change consumers record here
that the (Betrieb, channel) feed is due, and the worker's pass
(`app.inventory.services.feed_window.send_due`) sends it once the edits have
gone quiet:

- `due_at` is 30 s after the latest change, but never later than 5 min after
  the first change the row holds — a burst waits for quiet, a dealer editing
  for minutes still gets a feed every 5 minutes;
- `changes` counts the facts recorded; the pass deletes the row after a
  delivery only when no fact arrived while it was sending, so a change
  committed during the delivery is never lost;
- `claimed_until` keeps a second worker off a row being sent, and lets the
  row go out again if the sending worker dies;
- a delivery the connection refuses is tried again with backoff (`attempts`,
  `last_error`); inventory's reconciliation reports a row overdue by more than
  15 minutes (rule 10).

One row per (Betrieb, channel). Written by Stock alone.
"""

import datetime as dt

from sqlalchemy import BigInteger, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, utcnow
from app.core.enum_type import StoredEnum
from app.core.types import UTCDateTime
from app.db import Base
from app.inventory.models.stock_item_publishing import MarketplaceChannel


class MarketplaceFeedDue(PrimaryKeyMixin, TenantScopedMixin, Base):
    __tablename__ = "inventory_marketplace_feed_due"
    __table_args__ = (
        UniqueConstraint("tenant_id", "channel", name="uq_inventory_marketplace_feed_due_tenant_id_channel"),
    )

    channel: Mapped[MarketplaceChannel] = mapped_column(StoredEnum(MarketplaceChannel, length=16), nullable=False)
    # When the first change this row holds happened (the fact's occurred_at): the 5-minute cap counts from it.
    first_change_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    # The latest change's occurred_at (facts arrive unordered: the greatest seen).
    last_change_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    due_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    # How many facts were recorded; the pass compares it before and after a delivery.
    changes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    # Set while a worker sends the feed; a row whose claim has run out is due again.
    claimed_until: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # Deliveries the connection refused since the last one that went out.
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
