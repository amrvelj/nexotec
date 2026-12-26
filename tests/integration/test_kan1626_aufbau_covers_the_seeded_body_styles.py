"""KAN-1626: every `body_style` code the migrations seed has its AutoScout24 word.

`_AUFBAU_BY_BODY_STYLE` (`app/integration/adapters/autoscout24.py`) words the canonical body codes
for the feed's `Aufbau`; a code without a word goes out as its raw English code, which AutoScout24
cannot map and reports only later, by e-mail. The adapter's own test compares the map with a list
written in that test, so a body added to the reference list by a migration slipped past it.

The truth here is the migrated reference list itself (the pattern of
`tests/test_kan752_provider_config_keys_are_translated.py`): a throwaway database at the heads,
read as seeded, so the next migration that adds a body code fails here until it has its word. A
code a platform admin adds at run time is not a migration and is not seen here."""

import os

import pytest
from sqlalchemy import create_engine, text

from app.integration.adapters.autoscout24 import _AUFBAU_BY_BODY_STYLE
from tests.migration_support import migrated_copy

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")

_SEEDED_BODY_STYLES = text(
    "SELECT v.value_code FROM reference_value v JOIN reference_list l ON l.id = v.list_id "
    "WHERE l.list_code = 'body_style' ORDER BY v.value_code"
)


def _seeded_body_styles() -> list[str]:
    with migrated_copy() as url:  # at the heads (KAN-1017)
        engine = create_engine(url)
        try:
            with engine.connect() as conn:
                return list(conn.scalars(_SEEDED_BODY_STYLES))
        finally:
            engine.dispose()


def test_every_seeded_body_style_goes_out_as_a_word():
    seeded = _seeded_body_styles()
    assert seeded, "the migrations seed no body_style list: the test would prove nothing"
    assert [code for code in seeded if code not in _AUFBAU_BY_BODY_STYLE] == []
    # a word for a code nobody seeds is a stale entry, not a harmless extra
    assert sorted(_AUFBAU_BY_BODY_STYLE) == seeded
