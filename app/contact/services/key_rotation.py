"""KAN-828 (ADR-365): the contact's encrypted column, a business contact's UID, and its blind index kept beside it (KAN-819, ADR-218) — the list its nightly drift check samples
(`app/contact/reconciliation.py`) and the rotation moves to the current key (`app/core/key_rotation.py`, run
by `scripts/rotate_encryption_key.py` through `app.contact.public.rotate_encryption_key`). One
list, so a column the check knows is never one the rotation forgets."""

from sqlalchemy.orm import Session

from app.contact.models.contact import Contact
from app.core.blind_index import uid_search_keys
from app.core.encrypted_drift import EncryptedColumn
from app.core.key_rotation import DEFAULT_BATCH_SIZE, ColumnRotation, rotate_columns

ENCRYPTED_COLUMNS = (
    EncryptedColumn("contact", Contact.id, Contact.tax_id, Contact.tax_id_search_key, uid_search_keys),
)


def rotate_encryption_key(
    db: Session, *, batch_size: int = DEFAULT_BATCH_SIZE, dry_run: bool = False
) -> list[ColumnRotation]:
    """Moves every contact's UID, with its search key, to the current key, one committed batch at a time (a dry run writes
    nothing); what each column held, or would change, is returned."""

    return rotate_columns(db, ENCRYPTED_COLUMNS, batch_size=batch_size, dry_run=dry_run)
