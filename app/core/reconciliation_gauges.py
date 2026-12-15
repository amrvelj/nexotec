"""The worker heartbeat's reconciliation gauges, set in one call: how long
ago the last reconciliation finished (`dms.reconciliation.age_seconds`) and
how many encrypted values the latest drift runs found unreadable
(`dms.encryption.drift_count`, KAN-828 PR-1, ADR-322), and whether the previous
encryption key is still configured (`dms.encryption.previous_key_set`, KAN-1163, ADR-365). One
helper keeps `app/worker.py` under the file-size ratchet (KAN-865)."""

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.encrypted_drift import latest_encryption_drift_count
from app.core.observability import (
    record_encryption_drift_count,
    record_encryption_previous_key_set,
    record_reconciliation_age_seconds,
)
from app.core.reconciliation import seconds_since_last_reconciliation


def record_reconciliation_gauges(db: Session) -> float | None:
    """Sets the three gauges and returns the reconciliation's age in seconds (None
    before the first run), which the heartbeat also logs."""

    age = seconds_since_last_reconciliation(db)
    record_reconciliation_age_seconds(age)
    record_encryption_drift_count(latest_encryption_drift_count(db))
    record_encryption_previous_key_set(previous_encryption_key_set())
    return age


def previous_encryption_key_set() -> bool:
    """Whether `EncryptedString` still reads under a previous key: the same test
    `app/core/types.py::_fernet` applies (an empty value counts as unset)."""

    return bool(get_settings().tax_id_encryption_key_previous)
