"""The Parts context's outbox consumers, registered in `app/consumer_registry.py` (KAN-1083):

- `platform.module_entitlement.granted` -> `parts.starting_units_on_module_granted`
  (`handle_module_entitlement_granted_message`, KAN-963; rulings 196, 213 and 219; checks 201
  and 209): when a Betrieb holds Aftersales, Nexotec's five units and seven article groups
  are copied into its lists, each set once ever (`services/starting_sets.py`), and the
  Betrieb gets its default article group. **Aftersales, not the switch «Parts»** (ADR-258):
  the area Parts works for every Betrieb with Aftersales. A grant of any other module is a
  no-op. Idempotent twice over: by `eventId` (the harness, `consume_once`, which commits) and
  by each set's marker row, so a re-grant or a restated fact with a new `eventId` copies
  nothing again — and copies the set a Betrieb does not have yet. The consumer keeps its name
  from when the units were the only set: a name is a contract with the processed-events
  table.
- `platform.dealership.updated` -> `parts.unit_sample_names_on_dealership_updated`
  (`handle_dealership_updated_message`; KAN-841's rule for a starting set): when the Betrieb's
  default correspondence language changed, every unit and article group still a sample is
  renamed into the language as it now stands (`starting_sets.rename_set_samples`, which
  re-reads the language through `platform.public`). Any other change of the Betrieb is a
  no-op. Idempotent by `eventId` and by itself: a sample already in the language is left alone.
- `contact.merged` -> `parts.contact_merged` (`handle_contact_merged_message`; ADR-267): a
  supplier row naming the merged contact moves to the survivor, in Parts' own transaction
  (ADR-047; the merge writes nothing of Parts'). The fact's tenant is the **group**
  (contacts are group-scoped, ADR-014), so the row of every Betrieb naming the duplicate
  moves. Delivery is unordered, so the survivor is re-read from its owner (the end of its
  merge chain); a chain that leaves the group or does not end falls back to the payload's
  survivor. Idempotent: a redelivery finds nothing left on the duplicate.

The grant is acted on as stated, without re-reading the entitlement: a Betrieb that held
Aftersales for a moment got its units, which stay inert without the module (delivery is
unordered; the set is copied once whatever arrives later).
"""

import uuid

from sqlalchemy.orm import Session, SessionTransaction

from app.contact.public import resolve_live_contact_id
from app.core.merge_chain import locked_end_of_chain
from app.core.outbox_model import OutboxMessage
from app.core.permissions import ModuleCode
from app.parts.services import starting_article_groups, starting_units
from app.parts.services.locks import lock_supplier_contacts
from app.parts.services.suppliers import repoint_merged_supplier
from app.platform.public import DEALERSHIP_UPDATED_EVENT, MODULE_ENTITLEMENT_GRANTED_EVENT

STARTING_UNITS_CONSUMER_NAME = "parts.starting_units_on_module_granted"
STARTING_UNITS_EVENT_TYPE = MODULE_ENTITLEMENT_GRANTED_EVENT

SAMPLE_NAMES_CONSUMER_NAME = "parts.unit_sample_names_on_dealership_updated"
SAMPLE_NAMES_EVENT_TYPE = DEALERSHIP_UPDATED_EVENT
CONTACT_MERGED_CONSUMER_NAME = "parts.contact_merged"
CONTACT_MERGED_EVENT_TYPE = "contact.merged"

# The field of `platform.dealership.updated`'s `changedFields` the samples follow.
_LANGUAGE_FIELD = "defaultCorrespondenceLanguage"


def handle_module_entitlement_granted_message(db: Session, message: OutboxMessage) -> None:
    if message.payload.get("module") != ModuleCode.AFTERSALES.value:
        return
    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    starting_units.copy_starting_units(db, dealership_id=message.tenant_id, source_event_id=message.id)
    starting_article_groups.copy_starting_article_groups(
        db, dealership_id=message.tenant_id, source_event_id=message.id
    )


def handle_dealership_updated_message(db: Session, message: OutboxMessage) -> None:
    if _LANGUAGE_FIELD not in (message.payload.get("changedFields") or []):
        return
    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    starting_units.rename_samples(db, dealership_id=message.tenant_id, source_event_id=message.id)
    starting_article_groups.rename_samples(db, dealership_id=message.tenant_id, source_event_id=message.id)


def handle_contact_merged_message(db: Session, message: OutboxMessage) -> None:
    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    payload = message.payload or {}
    duplicate_id = uuid.UUID(payload["contactId"])
    survivor_id = uuid.UUID(payload["duplicateOfContactId"])
    # Before any supplier row is read (services/locks.py). The duplicate's: a save naming it in
    # flight commits first (and is moved below) or waits and reads the contact merged. The
    # survivor's: a first save for it in flight commits first (its row is then the survivor's
    # row, kept) or waits and finds the moved row, so its `If-Match: 0` is refused as stale —
    # never a second row for one Betrieb and contact.
    target_id = _lock_duplicate_and_end_of_the_chain(
        db, group_id=message.tenant_id, duplicate_id=duplicate_id, survivor_id=survivor_id
    )
    repoint_merged_supplier(db, group_id=message.tenant_id, duplicate_id=duplicate_id, target_id=target_id)


def _lock_duplicate_and_end_of_the_chain(
    db: Session, *, group_id: uuid.UUID, duplicate_id: uuid.UUID, survivor_id: uuid.UUID
) -> uuid.UUID:
    """The live contact the survivor's merge chain ends at, with its lock and the duplicate's
    held — taken **sorted**, as every writer takes several contact locks (`locks.py`): an
    article save naming both contacts takes them in that order too, so the two cannot wait on
    each other (`test_kan963_article_races.py`).

    The walk is the shared one, `app/core/merge_chain.py::locked_end_of_chain` (ADR-296;
    KAN-1035): the end is read **again once the locks are held**, because the survivor may
    itself have been merged since and the consumer of that later merge may already have run and
    found nothing to move. Whoever holds the lock of a contact that still reads live knows no
    later consumer has passed it — that one waits here. Parts' own part is the lock: the pair
    {duplicate, end} sorted, under a savepoint; where the end has moved, `release` rolls the
    savepoint back, which gives both locks back, and the next pair is taken afresh, sorted
    again — the consumer never asks for a lock while it holds one that sorts after it. Merges
    never form a circle, so the walk ends."""

    attempts: list[SessionTransaction] = []

    def _lock_the_pair(end_id: uuid.UUID) -> None:
        attempts.append(db.begin_nested())
        lock_supplier_contacts(db, {duplicate_id, end_id})

    def _give_the_pair_back(_end_id: uuid.UUID) -> None:
        attempts.pop().rollback()

    target_id = locked_end_of_chain(
        survivor_id,
        resolve_end=lambda start: resolve_live_contact_id(db, group_id=group_id, contact_id=start) or start,
        lock=_lock_the_pair,
        release=_give_the_pair_back,
    )
    # Releasing the savepoint keeps its locks with the transaction.
    attempts.pop().commit()
    return target_id
