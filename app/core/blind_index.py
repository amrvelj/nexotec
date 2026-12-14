"""Keyed blind index for a Swiss UID held encrypted (KAN-819).

A contact's UID (`contact.tax_id`) is an `EncryptedString`: Fernet with a
random nonce, so SQL can never compare it with what a user typed. The contact
search finds a business contact by its UID through a second column beside the
encrypted one, `tax_id_search_key`: an HMAC-SHA256 of the UID in one canonical
spelling, under a key only the application holds. Equal UIDs give equal keys,
so the search is one indexed equality; without the key the column says
nothing — the UID space (10^8 numbers) is small enough to enumerate, which is
why a plain hash would not do.

**The key** is derived from `Settings.tax_id_encryption_key`, the key that
already protects the column, with HMAC under a fixed label: one secret to hold,
and the derived key is used for nothing else. A rotation of that key must
recompute every search key (`uid_search_key` on each decrypted value) along
with re-encrypting every `tax_id`: `scripts/rotate_encryption_key.py` does both
(KAN-828, ADR-365). While a rotation runs (`tax_id_encryption_key_previous` set)
a stored key may still be the previous key's: `uid_search_keys` gives both, the
current first, so the search finds a contact the job has not reached yet.

**The canonical spelling** is `CHE` and the nine digits: `CHE-123.456.789`,
`CHE123456789`, `che 123 456 789` and `CHE-123.456.789 MWST` (TVA, IVA) are one
UID. The check digit is not judged here: a stored UID passed `SwissUid`, and a
search for a mistyped one simply finds nothing.

Only whole UIDs match: a blind index cannot answer «contains 456». The search
text and the UID never reach a log line from here.

The migration that backfilled the column (`alembic/versions/customer/
9e4b7c2d1a58_kan819_contact_tax_id_search_key.py`) carries a frozen copy of
this rule; `tests/contact/test_kan819_contact_search_by_uid.py` holds the two
equal.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from functools import lru_cache

from app.core.config import get_settings

# The label the search key is derived under. Changing it changes every key:
# it is a migration, never an edit.
_KEY_LABEL = b"nexotec/contact.tax_id_search_key/v1"

# «CHE», then nine digits in groups of three, each group optionally preceded by
# a dot, hyphen or space; an optional VAT suffix in one of the three languages.
# [0-9], not \d: \d also matches other scripts' digits (KAN-197). The «CHE» is
# optional, so «123.456.789» finds the UID too.
_UID_SEARCH_RE = re.compile(
    r"^(?:CHE)?[\s.\-]*([0-9]{3})[\s.\-]?([0-9]{3})[\s.\-]?([0-9]{3})(?:\s*(?:MWST|TVA|IVA))?$",
    re.IGNORECASE,
)


def canonical_uid(text: str | None) -> str | None:
    """`CHE` and the nine digits of a UID in any common spelling, or None when
    the text is no UID."""

    if not text:
        return None
    match = _UID_SEARCH_RE.fullmatch(text.strip())
    if match is None:
        return None
    return "CHE" + "".join(match.groups())


@lru_cache
def _search_key_secrets() -> tuple[bytes, ...]:
    """The search-key secret derived from the current key, then (during a
    rotation) from the previous one. An empty current key fails, as
    `EncryptedString` does: never a search key under the previous key alone."""

    settings = get_settings()
    if not settings.tax_id_encryption_key:
        raise ValueError("tax_id_encryption_key is empty")
    previous = settings.tax_id_encryption_key_previous
    keys = [settings.tax_id_encryption_key, *([previous] if previous else [])]
    return tuple(hmac.new(key.encode("ascii"), _KEY_LABEL, hashlib.sha256).digest() for key in keys)


def _keys(text: str | None) -> tuple[str, ...]:
    canonical = canonical_uid(text)
    if canonical is None:
        return ()
    return tuple(hmac.new(secret, canonical.encode("ascii"), hashlib.sha256).hexdigest() for secret in _search_key_secrets())


def uid_search_key(text: str | None) -> str | None:
    """The blind-index value for a UID (hex HMAC-SHA256 of its canonical
    spelling) under the current key — what a write stores — or None when the
    text is no UID."""

    keys = _keys(text)
    return keys[0] if keys else None


def uid_search_keys(text: str | None) -> tuple[str, ...]:
    """Every value a stored search key for this UID may hold: the current
    key's, then (while a rotation runs) the previous key's. Empty when the
    text is no UID."""

    return _keys(text)
