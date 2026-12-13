"""Move every `EncryptedString` value to the current encryption key (KAN-828, ADR-365).

A key rotation sets the new key as `DMS_TAX_ID_ENCRYPTION_KEY` and the replaced one as
`DMS_TAX_ID_ENCRYPTION_KEY_PREVIOUS`: from that deploy on every value reads under either key and
every write uses the new one. This script rewrites the values still under the previous key — a
contact's UID with its search key, a user's TOTP seed, a browser's Web Push keys, a provider
call's stored payload — each through its owning context's `public.rotate_encryption_key`, so
that the previous key can be unset. The runbook *Encryption key rotation* (Notion › Nexotec ›
Runbooks) is the whole procedure.

Each row is a compare-and-set on its stored ciphertext, one committed batch at a time: a row a
user changed meanwhile is skipped (already under the new key), no `version` or `updated_at`
moves, and a crash loses at most the batch in flight. Re-runnable: a second --commit run
rotates nothing.

MANDATORY DRY RUN. The default writes nothing and reports what --commit would write.

Exit status: 0 when every value is under the current key (after --commit, or on a dry run
with nothing left to write); 1 when a dry run would write, a row changed meanwhile (run again),
or a value no key opens (the nightly drift check names it — do not unset the previous key).

Usage:
    python scripts/rotate_encryption_key.py                 # dry run
    python scripts/rotate_encryption_key.py --commit        # writes
    python scripts/rotate_encryption_key.py --commit --batch-size 200
"""

import argparse
import sys
from collections.abc import Callable, Sequence

from sqlalchemy.orm import Session

from app.contact.public import rotate_encryption_key as rotate_contact
from app.core.config import get_settings
from app.core.key_rotation import DEFAULT_BATCH_SIZE, ColumnRotation
from app.db import SessionLocal
from app.integration.public import rotate_encryption_key as rotate_integration
from app.platform.public import rotate_encryption_key as rotate_platform

Rotation = Callable[..., list[ColumnRotation]]

# Each context moves only its own columns (one writer per fact), on a session of its own.
CONTEXTS: Sequence[tuple[str, Rotation]] = (
    ("platform", rotate_platform),
    ("contact", rotate_contact),
    ("integration", rotate_integration),
)


def rotate(
    *,
    commit: bool,
    batch_size: int = DEFAULT_BATCH_SIZE,
    session_factory: Callable[[], Session] = SessionLocal,
) -> list[ColumnRotation]:
    results: list[ColumnRotation] = []
    for _context, rotation in CONTEXTS:
        with session_factory() as db:
            results.extend(rotation(db, batch_size=batch_size, dry_run=not commit))
    return results


def outstanding(results: Sequence[ColumnRotation], *, committed: bool) -> bool:
    """True when a value may still need the previous key."""

    pending = sum(r.rotated + r.search_keys_rewritten for r in results) if not committed else 0
    return bool(pending or sum(r.changed_meanwhile + r.undecryptable for r in results))


def render(results: Sequence[ColumnRotation], *, committed: bool, previous_set: bool) -> str:
    mode = "COMMITTED" if committed else "DRY RUN — nothing written"
    verb = "rotated" if committed else "to rotate"
    lines = [f"KAN-828 encryption key rotation ({mode})", ""]
    if not previous_set:
        lines += ["DMS_TAX_ID_ENCRYPTION_KEY_PREVIOUS is not set: only values under the current key open.", ""]
    for r in results:
        lines.append(
            f"{r.label}: {verb} {r.rotated} · search keys {r.search_keys_rewritten} · "
            f"already current {r.already_current} · changed meanwhile {r.changed_meanwhile} · "
            f"undecryptable {r.undecryptable}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--commit", action="store_true", help="Actually write. Omit for a dry run (default) — read the report first."
    )
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE, help="Rows per committed batch.")
    args = parser.parse_args(argv)
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")
    results = rotate(commit=args.commit, batch_size=args.batch_size)
    previous_set = get_settings().tax_id_encryption_key_previous is not None
    print(render(results, committed=args.commit, previous_set=previous_set))
    return 1 if outstanding(results, committed=args.commit) else 0


if __name__ == "__main__":
    sys.exit(main())
