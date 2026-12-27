"""KAN-534 — Stock's copy of a configuration's label, colour and body follows
an edit of the configuration: at once where the worker delivers
`configuration.updated`, and by a nightly refresh as the backstop.

`stock_item.configuration_label` (with `configuration_label_refreshed_at`) is
rule 2's copy of the vehicle context's configuration label beside
`configuration_id`, written when a configuration is attached or a pipeline
item created. Since KAN-510, Stock opens the configurator on a pipeline car's
configuration («Konfiguration bearbeiten»), so an edit of make, model or
variant there would otherwise leave the stock list and detail naming the car
by its old label for as long as the item lives. This job re-reads the labels
through `app.vehicle.public` (no join into the vehicle context's tables) and
commits per batch in this context alone (ADR-047) — the same rules as the
contact's vehicle-party labels (KAN-84) and Sales' owner labels (KAN-404).
A refreshed copy is not a repair (.claude/rules/events.md).

KAN-1310 (ADR-439): the car's colour and body follow the configuration
the same way (`services/configuration_facts.py`). A published car's feed and
website must not wait a night for them, so
`follow_updated_configuration` is the consumer `inventory.configuration_on_updated`.
The event names only the configuration; the values are re-read through
`vehicle.public` under the item's row lock (delivery is unordered, so the
newest committed values win whatever the message's age). The first nightly run
after this shipped is also what fills the cars stocked before.
"""

import datetime as dt
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.inventory.models.stock_item import StockItem, not_deleted
from app.inventory.services import commercial_change, publishing, website_listing
from app.inventory.services.configuration_facts import ConfigurationFacts
from app.vehicle.public import ConfigurationLabel, get_configuration_labels

_BATCH = 500


def _is_current(item: StockItem, current: ConfigurationLabel) -> bool:
    return (
        current.label == item.configuration_label
        and current.label == item.vehicle_label
        and ConfigurationFacts.of_label(current).shown_by(item)
    )


def _follow(
    db: Session, item: StockItem, current: ConfigurationLabel, *, now: dt.datetime, first_colour_is_a_change: bool
) -> None:
    """The item takes its configuration's name, colour and body, and states
    what changed in this transaction (rule 4): `commercial_changed` to the
    open offers and the feed (ADR-115), the listing's change to the feed when
    only the listing changed, the website's snapshot. `version` is not bumped
    (`refresh_configuration_labels`). The caller holds the row's lock.

    `first_colour_is_a_change=False` (the nightly job) leaves a colour the
    item had none of out of `commercial_changed`: there the configuration had
    it all along and only Stock's copy was empty, so no open offer is told
    its car changed (ADR-439)."""

    facts = ConfigurationFacts.of_label(current)
    shown_before = (item.exterior_colour, item.body_style)
    if not item.exterior_colour and not first_colour_is_a_change:
        item.exterior_colour = facts.exterior_colour
    # KAN-553 (ADR-115): «Bezeichnung» or the colour changed — open offers learn it.
    commercial_before = commercial_change.commercial_state(db, item)
    item.configuration_label = current.label
    item.vehicle_label = current.label
    facts.apply_to(item)
    stated = commercial_change.publish_if_changed(db, item=item, before=commercial_before, actor_id=None)
    if not stated and (item.exterior_colour, item.body_style) != shown_before:
        publishing.state_car_changed_on_its_channels(db, item)  # `commercial_changed` re-sends the feed itself
    website_listing.restate_if_listed(db, item)  # KAN-225: the website shows the name, the colour and the body
    item.configuration_label_refreshed_at = now


def follow_updated_configuration(db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID) -> bool:
    """`configuration.updated` (KAN-1310): the stock item holding the
    configuration — at most one (`uq_stock_item_tenant_id_configuration_id`),
    usually none — follows it. Returns whether it changed. Flushes only: the
    consumer harness commits."""

    item = db.scalar(
        select(StockItem)
        .where(StockItem.tenant_id == tenant_id, StockItem.configuration_id == configuration_id, not_deleted())
        .with_for_update(key_share=True)
    )
    if item is None:
        return False
    current = get_configuration_labels(db, {configuration_id: tenant_id}).get(configuration_id)
    if current is None or _is_current(item, current):
        return False
    _follow(db, item, current, now=utcnow(), first_colour_is_a_change=True)
    db.flush()
    return True


def take_configuration(db: Session, *, item: StockItem) -> None:
    """The item takes its configuration as it stands now, without waiting for the event or the night:
    the ordered car reused for a second contract, whose offer may have gone on to another model under
    the same configuration (KAN-955). Told as the nightly job tells it. One that names nothing in
    this Betrieb leaves the car as it is. The caller holds the row's lock and commits."""

    if item.configuration_id is None:
        return
    current = get_configuration_labels(db, {item.configuration_id: item.tenant_id}).get(item.configuration_id)
    if current is not None and not _is_current(item, current):
        _follow(db, item, current, now=utcnow(), first_colour_is_a_change=False)


def refresh_configuration_labels(db: Session) -> int:
    """Re-read the label, colour and body of every stock item's configuration;
    returns how many items changed. Walks the items in id order, one commit per batch.

    A changed label is written through the ORM (updated_at moves: what the API
    returns changed, so an `updatedSince` sync picks it up); `version` is not
    bumped — the label is a copy no client writes, and a bump would make an
    open stock detail refuse its next save as stale. A current label is only
    restamped, with updated_at held. A configuration id that names nothing, or
    a configuration of another Betrieb, is left untouched; its stale stamp is
    what the sync-age alarm then shows (inventory's reconciliation reports a
    configuration id naming nothing; it has no tenant-match check today).

    The item's name follows too (ADR-117 (2), KAN-556): `vehicle_label` — the
    stock list's «Fahrzeug» column and the detail title — is the
    configuration's label on every configured item, so it is set with
    `configuration_label` (a PATCH refuses another name for such an item) —
    and its colour and body (KAN-1310), each one the configuration names.

    Each batch is read FOR NO KEY UPDATE SKIP LOCKED: an item another writer
    holds is left for the next night, never waited for.
    """

    changed = 0
    last_id: uuid.UUID | None = None
    while True:
        stmt = (
            select(StockItem)
            .where(StockItem.configuration_id.is_not(None), not_deleted())
            .order_by(StockItem.id)
            .limit(_BATCH)
            .with_for_update(key_share=True, skip_locked=True)
        )
        if last_id is not None:
            stmt = stmt.where(StockItem.id > last_id)
        batch = list(db.scalars(stmt).all())
        if not batch:
            return changed
        last_id = batch[-1].id

        labels = get_configuration_labels(
            db, {item.configuration_id: item.tenant_id for item in batch if item.configuration_id is not None}
        )
        now = utcnow()
        stamp_only: list[uuid.UUID] = []
        for item in batch:
            current = labels.get(item.configuration_id) if item.configuration_id is not None else None
            if current is None or current.tenant_id != item.tenant_id:
                continue
            if _is_current(item, current):
                stamp_only.append(item.id)
                continue
            _follow(db, item, current, now=now, first_colour_is_a_change=False)
            changed += 1
        db.flush()
        if stamp_only:
            db.execute(
                update(StockItem)
                .where(StockItem.id.in_(stamp_only))
                .values(configuration_label_refreshed_at=now, updated_at=StockItem.updated_at)
                .execution_options(synchronize_session=False)
            )
        db.commit()


def oldest_configuration_label_age_seconds(db: Session) -> float | None:
    """Age of the stalest configuration label on a stock item — what the
    worker heartbeat records as `dms.label.age_seconds{label="inventory.configuration"}`
    (CLAUDE.md rule 10). None when no item has a configuration with a stamp."""

    stamp = db.scalar(
        select(func.min(StockItem.configuration_label_refreshed_at)).where(
            StockItem.configuration_id.is_not(None),
            StockItem.configuration_label_refreshed_at.is_not(None),
            not_deleted(),
        )
    )
    if stamp is None:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=dt.UTC)
    return (utcnow() - stamp).total_seconds()
