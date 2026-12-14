"""KAN-1163 (ADR-365 amended): a signal while `DMS_TAX_ID_ENCRYPTION_KEY_PREVIOUS` stays set.

While the previous key is set, `EncryptedString` reads under it and the drift check accepts values
under it. The runbook's last step unsets it; nothing reminded anyone if that step was forgotten.
The worker's heartbeat now sets the gauge `dms.encryption.previous_key_set` (1 while set, 0
otherwise) beside the drift count; the README's alarm table suggests the alert (1 held 7 days).
"""

import pytest
from cryptography.fernet import Fernet

from app.core import blind_index, observability, reconciliation_gauges, types
from app.core.config import get_settings

KEY_A = Fernet.generate_key().decode()


@pytest.fixture
def previous_key(monkeypatch):
    """`previous_key(value)` configures the previous key (None: unset) on the cached settings object.

    The settings object itself is never replaced (no `get_settings.cache_clear()`): modules such as
    the platform mailer hold the object they read at import, and a test after this one patches that
    same object. Only the key caches built from it are cleared, before and after."""

    settings = get_settings()

    def use(value: str | None) -> None:
        monkeypatch.setattr(settings, "tax_id_encryption_key_previous", value)
        types._fernet.cache_clear()
        blind_index._search_key_secrets.cache_clear()

    yield use
    monkeypatch.undo()
    types._fernet.cache_clear()
    blind_index._search_key_secrets.cache_clear()


@pytest.fixture
def recorded(monkeypatch) -> dict[str, object]:
    seen: dict[str, object] = {}
    monkeypatch.setattr(reconciliation_gauges, "record_reconciliation_age_seconds", lambda s: seen.__setitem__("age", s))
    monkeypatch.setattr(reconciliation_gauges, "record_encryption_drift_count", lambda n: seen.__setitem__("drift", n))
    monkeypatch.setattr(
        reconciliation_gauges, "record_encryption_previous_key_set", lambda v: seen.__setitem__("previous", v)
    )
    return seen


@pytest.mark.parametrize(
    ("configured", "expected"),
    [(KEY_A, True), (None, False), ("", False)],
    ids=["set during a rotation", "unset", "empty counts as unset, as EncryptedString reads it"],
)
def test_the_heartbeat_reports_whether_the_previous_key_is_set(db_session, previous_key, recorded, configured, expected):
    previous_key(configured)

    reconciliation_gauges.record_reconciliation_gauges(db_session)

    assert recorded["previous"] is expected
    # The gauge says what EncryptedString does: with a previous key set it holds two keys.
    assert len(types._fernet()._fernets) == (2 if expected else 1)


def test_the_gauge_is_always_set_zero_included(monkeypatch):
    """0 is the healthy state, not a missing reading: an alert on «1 for 7 days» needs both."""

    values: list[int] = []

    class _Gauge:
        def set(self, value, attributes=None):
            values.append(value)

    monkeypatch.setattr(observability, "_encryption_previous_key_gauge", _Gauge())
    observability.record_encryption_previous_key_set(True)
    observability.record_encryption_previous_key_set(False)
    assert values == [1, 0]


def test_the_readme_alarm_table_names_the_gauge_and_its_alert():
    import pathlib

    readme = (pathlib.Path(__file__).resolve().parents[2] / "README.md").read_text(encoding="utf-8")
    row = next(line for line in readme.splitlines() if line.startswith("| `dms.encryption.previous_key_set`"))
    assert "7 days" in row
