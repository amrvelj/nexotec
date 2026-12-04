"""The Parts context's outbox consumers, registered in `app/worker.py::register_handlers`:

- `platform.module_entitlement.granted` -> `parts.starting_units_on_module_granted`
  (`handle_module_entitlement_granted_message`, KAN-963; ruling 196, check 201): when a
  Betrieb holds Aftersales, Nexotec's five units are copied into its list, once ever
  (`services/starting_units.py`). **Aftersales, not the switch «Parts»** (ADR-258): the area
  Parts works for every Betrieb with Aftersales. A grant of any other module is a no-op.
  Idempotent twice over: by `eventId` (the harness, `consume_once`, which commits) and by the
  Betrieb's marker row, so a re-grant or a restated fact with a new `eventId` copies nothing
  either.
- `platform.dealership.updated` -> `parts.unit_sample_names_on_dealership_updated`
  (`handle_dealership_updated_message`; KAN-841's rule for a starting set): when the Betrieb's
  default correspondence language changed, every unit still a sample is renamed into the
  language as it now stands (`starting_units.rename_samples`, which re-reads the language
  through `platform.public`). Any other change of the Betrieb is a no-op. Idempotent by
  `eventId` and by itself: a sample already in the language is left alone.

The grant is acted on as stated, without re-reading the entitlement: a Betrieb that held
Aftersales for a moment got its units, which stay inert without the module (delivery is
unordered; the set is copied once whatever arrives later).
"""

from sqlalchemy.orm import Session

from app.core.outbox_model import OutboxMessage
from app.core.permissions import ModuleCode
from app.parts.services.starting_units import copy_starting_units, rename_samples
from app.platform.public import DEALERSHIP_UPDATED_EVENT, MODULE_ENTITLEMENT_GRANTED_EVENT

STARTING_UNITS_CONSUMER_NAME = "parts.starting_units_on_module_granted"
STARTING_UNITS_EVENT_TYPE = MODULE_ENTITLEMENT_GRANTED_EVENT

SAMPLE_NAMES_CONSUMER_NAME = "parts.unit_sample_names_on_dealership_updated"
SAMPLE_NAMES_EVENT_TYPE = DEALERSHIP_UPDATED_EVENT
# The field of `platform.dealership.updated`'s `changedFields` the samples follow.
_LANGUAGE_FIELD = "defaultCorrespondenceLanguage"


def handle_module_entitlement_granted_message(db: Session, message: OutboxMessage) -> None:
    if message.payload.get("module") != ModuleCode.AFTERSALES.value:
        return
    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    copy_starting_units(db, dealership_id=message.tenant_id, source_event_id=message.id)


def handle_dealership_updated_message(db: Session, message: OutboxMessage) -> None:
    if _LANGUAGE_FIELD not in (message.payload.get("changedFields") or []):
        return
    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    rename_samples(db, dealership_id=message.tenant_id, source_event_id=message.id)
