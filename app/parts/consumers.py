"""The Parts context's outbox consumers, registered in `app/worker.py::register_handlers`:

- `platform.module_entitlement.granted` -> `parts.starting_units_on_module_granted`
  (`handle_module_entitlement_granted_message`, KAN-963; ruling 196, check 201): when a
  Betrieb holds Aftersales, Nexotec's five units are copied into its list, once ever
  (`services/starting_units.py`). **Aftersales, not the switch «Parts»** (ADR-258): the area
  Parts works for every Betrieb with Aftersales. A grant of any other module is a no-op.
  Idempotent twice over: by `eventId` (the harness, `consume_once`, which commits) and by the
  Betrieb's marker row, so a re-grant or a restated fact with a new `eventId` copies nothing
  either.

The grant is acted on as stated, without re-reading the entitlement: a Betrieb that held
Aftersales for a moment got its units, which stay inert without the module (delivery is
unordered; the set is copied once whatever arrives later).
"""

from sqlalchemy.orm import Session

from app.core.outbox_model import OutboxMessage
from app.core.permissions import ModuleCode
from app.parts.services.starting_units import copy_starting_units
from app.platform.public import MODULE_ENTITLEMENT_GRANTED_EVENT

STARTING_UNITS_CONSUMER_NAME = "parts.starting_units_on_module_granted"
STARTING_UNITS_EVENT_TYPE = MODULE_ENTITLEMENT_GRANTED_EVENT


def handle_module_entitlement_granted_message(db: Session, message: OutboxMessage) -> None:
    if message.payload.get("module") != ModuleCode.AFTERSALES.value:
        return
    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    copy_starting_units(db, dealership_id=message.tenant_id, source_event_id=message.id)
