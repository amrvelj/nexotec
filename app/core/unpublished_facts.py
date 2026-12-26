"""Reading an unpublished outbox fact by a payload id, in the shape its index has (KAN-707).

A read that looks for a fact its consumer has not applied yet — Vehicle 360's stock holding
(KAN-667, ADR-160), «Einkauf stornieren»'s invoice request (KAN-630), the «outbox first» pattern
of ADR-145 — filters `outbox_message` by event type, by a status other than published and by an
id inside the JSON payload. Core migration `7b3e91c4d2a6` gives each such read a partial
expression index (`app/core/outbox_model.py` declares it):

    ON outbox_message ((payload ->> '<key>')) WHERE event_type = '<type>' AND status <> 'published'

Postgres uses a partial index only for a query whose WHERE implies the index's predicate, and an
expression index only for the same expression. A bound parameter is a value the planner may not
know: a prepared statement's generic plan can use neither. These helpers write the key, the event
type and the status as literals, so every plan can use the index. Each value is a constant of
the caller's code, never user input.
"""

from sqlalchemy import ColumnElement, String, literal

from app.core.outbox_model import OutboxMessage, OutboxStatus


def _constant(value: str) -> ColumnElement[str]:
    return literal(value, String(), literal_execute=True)


def event_type_is(event_type: str) -> ColumnElement[bool]:
    """`event_type = '<event_type>'`, the event type as a literal."""

    return OutboxMessage.event_type == _constant(event_type)


def not_published() -> ColumnElement[bool]:
    """`status <> 'published'`: pending or dead-lettered, the status as a literal."""

    return OutboxMessage.status != _constant(OutboxStatus.PUBLISHED.value)


def pending() -> ColumnElement[bool]:
    """`status = 'pending'`: not yet delivered to every consumer, dead letters aside. The predicate of
    the poller's own partial index (`ix_outbox_message_pending_next_attempt_at`), so a read of many
    event types at once touches the few pending rows and never the published history (KAN-1339)."""

    return OutboxMessage.status == _constant(OutboxStatus.PENDING.value)


def payload_text(key: str) -> ColumnElement[str]:
    """`payload ->> '<key>'`: the payload's value under `key` as text, the key as a literal."""

    return OutboxMessage.payload.op("->>", return_type=String())(_constant(key))
