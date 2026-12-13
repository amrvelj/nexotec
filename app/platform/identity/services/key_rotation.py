"""KAN-828 (ADR-365): platform's encrypted columns, a user's TOTP seed (ADR-099) and a browser's Web Push keys (KAN-216) — the list its nightly drift check samples
(`app/platform/reconciliation.py`) and the rotation moves to the current key (`app/core/key_rotation.py`, run
by `scripts/rotate_encryption_key.py` through `app.platform.public.rotate_encryption_key`). One
list, so a column the check knows is never one the rotation forgets."""

from sqlalchemy.orm import Session

from app.core.encrypted_drift import EncryptedColumn
from app.core.key_rotation import DEFAULT_BATCH_SIZE, ColumnRotation, rotate_columns
from app.platform.identity.models.mfa import MfaTotp
from app.platform.identity.models.notification import PushSubscription

ENCRYPTED_COLUMNS = (
    EncryptedColumn("mfa_totp", MfaTotp.id, MfaTotp.secret),
    EncryptedColumn("push_subscription", PushSubscription.id, PushSubscription.p256dh),
    EncryptedColumn("push_subscription", PushSubscription.id, PushSubscription.auth),
)


def rotate_encryption_key(
    db: Session, *, batch_size: int = DEFAULT_BATCH_SIZE, dry_run: bool = False
) -> list[ColumnRotation]:
    """Moves every TOTP seed and Web Push key to the current key, one committed batch at a time (a dry run writes
    nothing); what each column held, or would change, is returned."""

    return rotate_columns(db, ENCRYPTED_COLUMNS, batch_size=batch_size, dry_run=dry_run)
