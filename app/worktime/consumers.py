"""Worktime's outbox consumers, registered in `app/consumer_registry.py`.

`platform.dealership.updated` -> `worktime.sample_names_on_dealership_updated` (KAN-1873, KAN-841's
rule): the Betrieb's correspondence language changed, so its absence categories that are still samples
take that language's name. Any other change is a no-op. Idempotent by `eventId` and by itself: the
language is re-read, and a sample already in it is left alone.
"""

from sqlalchemy.orm import Session

from app.core.outbox_model import OutboxMessage
from app.platform.public import DEALERSHIP_UPDATED_EVENT
from app.worktime.services.starting_set import rename_samples

SAMPLE_NAMES_CONSUMER_NAME = "worktime.sample_names_on_dealership_updated"
SAMPLE_NAMES_EVENT_TYPE = DEALERSHIP_UPDATED_EVENT
_LANGUAGE_FIELD = "defaultCorrespondenceLanguage"


def handle_dealership_updated_message(db: Session, message: OutboxMessage) -> None:
    if _LANGUAGE_FIELD not in (message.payload.get("changedFields") or []):
        return
    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    rename_samples(db, dealership_id=message.tenant_id, source_event_id=message.id)
