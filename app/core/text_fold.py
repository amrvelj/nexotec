"""How a list compares two names «ignoring case» (KAN-985; ADR-262 (1)).

The application folds, never the database: Postgres' `lower()` follows the
database's ctype (on `C` it leaves every letter beyond ASCII as it is), and
neither it nor `str.lower()` composes a letter typed as base + combining
mark («U» + U+0308) into the one that looks the same («Ü»). A name is
compared on `fold_name` of both sides: whitespace collapsed, composed (NFC),
case folded (so «ß» is «ss»). An accent still tells two names apart («Öl»
is not «Ol»). Display and sort order are not this module's
(`text_collation.py`)."""

import unicodedata


def fold_name(name: str) -> str:
    """A name as a list compares it: whitespace collapsed, composed, case folded."""

    composed = unicodedata.normalize("NFC", " ".join(name.split()))
    return unicodedata.normalize("NFC", composed.casefold())
