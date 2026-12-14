"""KAN-828 (ADR-365): integration's encrypted column, a provider call's stored payload (the call log) — the list its nightly drift check samples
(`app/integration/reconciliation.py`) and the rotation moves to the current key (`app/core/key_rotation.py`, run
by `scripts/rotate_encryption_key.py` through `app.integration.public.rotate_encryption_key`). One
list, so a column the check knows is never one the rotation forgets."""

from sqlalchemy.orm import Session

from app.core.encrypted_drift import EncryptedColumn
from app.core.key_rotation import DEFAULT_BATCH_SIZE, ColumnRotation, rotate_columns
from app.integration.models.call_payload import IntegrationCallPayload

ENCRYPTED_COLUMNS = (EncryptedColumn("integration_call_payload", IntegrationCallPayload.id, IntegrationCallPayload.payload),)


def rotate_encryption_key(
    db: Session, *, batch_size: int = DEFAULT_BATCH_SIZE, dry_run: bool = False
) -> list[ColumnRotation]:
    """Moves every stored call payload to the current key, one committed batch at a time (a dry run writes
    nothing); what each column held, or would change, is returned."""

    return rotate_columns(db, ENCRYPTED_COLUMNS, batch_size=batch_size, dry_run=dry_run)
