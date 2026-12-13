"""KAN-828 PR-2 (ADR-365): moving every `EncryptedString` value to the current key.

A rotation replaces `tax_id_encryption_key`. While it runs, the replaced key is set as
`tax_id_encryption_key_previous`: `EncryptedString` reads under either key and writes under the
current one, and the UID search asks for a search key under either key
(`app/core/blind_index.py::uid_search_keys`). This module rewrites one column's values so that
none needs the previous key any more. Each owning context runs it over its own columns from its
`public` (one writer per fact), the same lists its drift check samples
(`app/core/encrypted_drift.py::EncryptedColumn`). `scripts/rotate_encryption_key.py` runs the
three contexts in turn; the runbook *Encryption key rotation* (Notion › Nexotec › Runbooks) says when.

Per row, in id order, one batch per transaction:

- the current key opens the value: nothing to do. If the column keeps a search key beside it and
  that key is not the current key's, the search key alone is rewritten;
- otherwise, if the previous key opens it, the value is encrypted again through `EncryptedString`
  itself, and the search key is recomputed under the current key in the same statement;
- otherwise no key opens it: counted, left as it is. The drift check names the row.

Each write is a compare-and-set on the stored ciphertext: a row a user changed since the batch
was read is skipped (its new value is already under the current key) and counted. The write sets
no business field: the row's `version` stays, and every column with an `onupdate` (an
`updated_at`) keeps its value. Run again, the rotation finds nothing to do: it is idempotent and
resumable, a crash losing at most the batch in flight.

A dry run reads the same rows and counts what a run would write, writing nothing.
"""

import dataclasses
import uuid
from collections.abc import Sequence
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import Column, Text, select, type_coerce, update
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.core.config import get_settings
from app.core.encrypted_drift import EncryptedColumn
from app.core.types import EncryptedString

DEFAULT_BATCH_SIZE = 500

_TYPE = EncryptedString()


@dataclasses.dataclass
class ColumnRotation:
    """What one column's run found, or (dry run) would write."""

    table: str
    column: str
    rotated: int = 0  # values encrypted again under the current key
    search_keys_rewritten: int = 0  # values already current whose search key was the previous key's
    already_current: int = 0
    changed_meanwhile: int = 0  # a user wrote the row between read and write: skipped
    undecryptable: int = 0  # no key opens the value: left, the drift check names it

    @property
    def label(self) -> str:
        return f"{self.table}.{self.column}"


def _current_key() -> Fernet:
    return Fernet(get_settings().tax_id_encryption_key.encode("ascii"))


def _opens_under_current(current: Fernet, ciphertext: str) -> bool:
    try:
        current.decrypt(ciphertext.encode("ascii"))
    except (InvalidToken, ValueError, UnicodeError):
        return False
    return True


def _decrypt(ciphertext: str) -> str | None:
    """The plaintext under any configured key, or None."""

    try:
        return _TYPE.process_result_value(ciphertext, None)
    except (InvalidToken, ValueError, UnicodeError):
        return None


def _mapped(attribute: InstrumentedAttribute[Any]) -> Column[Any]:
    """The table column behind a mapped attribute (its name may differ from the attribute's)."""

    return attribute.property.columns[0]  # type: ignore[attr-defined, no-any-return]


def _write(db: Session, column: EncryptedColumn, row_id: uuid.UUID, old: str, values: dict[Column[Any], Any]) -> bool:
    """Compare-and-set on the stored ciphertext; every `onupdate` column keeps its value."""

    value = _mapped(column.value)
    table = value.table
    kept = {c: c for c in table.columns if c.onupdate is not None}
    statement = (
        update(table)
        .where(_mapped(column.row_id) == row_id, type_coerce(value, Text()) == old)
        .values({**kept, **values})
    )
    return db.execute(statement).rowcount == 1  # type: ignore[attr-defined, no-any-return]


def rotate_column(
    db: Session, column: EncryptedColumn, *, batch_size: int = DEFAULT_BATCH_SIZE, dry_run: bool = False
) -> ColumnRotation:
    """Moves every value of `column` to the current key, committing after each batch (a dry run
    rolls each batch back and writes nothing)."""

    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    current = _current_key()
    report = ColumnRotation(table=column.table, column=column.value.key)
    raw = type_coerce(column.value, Text())
    stored_key = column.search_key
    selected = [column.row_id, raw] + ([stored_key] if stored_key is not None else [])
    after: uuid.UUID | None = None
    while True:
        query = select(*selected).where(column.value.is_not(None)).order_by(column.row_id).limit(batch_size)
        if after is not None:
            query = query.where(column.row_id > after)
        rows = db.execute(query).all()
        if not rows:
            return report
        for row in rows:
            row_id, ciphertext = row[0], row[1]
            search_key = row[2] if stored_key is not None else None
            if _opens_under_current(current, ciphertext):
                wanted = _current_search_key(column, ciphertext)
                if stored_key is None or wanted == search_key:
                    report.already_current += 1
                elif dry_run or _write(db, column, row_id, ciphertext, {_mapped(stored_key): wanted}):
                    report.search_keys_rewritten += 1
                else:
                    report.changed_meanwhile += 1
                continue
            plain = _decrypt(ciphertext)
            if plain is None:
                report.undecryptable += 1
                continue
            values: dict[Column[Any], Any] = {
                _mapped(column.value): type_coerce(_TYPE.process_bind_param(plain, None), Text())
            }
            if stored_key is not None and column.search_keys_of is not None:
                values[_mapped(stored_key)] = _first(column.search_keys_of(plain))
            if dry_run or _write(db, column, row_id, ciphertext, values):
                report.rotated += 1
            else:
                report.changed_meanwhile += 1
        after = rows[-1][0]
        if dry_run:
            db.rollback()
        else:
            db.commit()


def _first(keys: Sequence[str]) -> str | None:
    return keys[0] if keys else None


def _current_search_key(column: EncryptedColumn, ciphertext: str) -> str | None:
    if column.search_keys_of is None:
        return None
    return _first(column.search_keys_of(_decrypt(ciphertext)))


def rotate_columns(
    db: Session, columns: Sequence[EncryptedColumn], *, batch_size: int = DEFAULT_BATCH_SIZE, dry_run: bool = False
) -> list[ColumnRotation]:
    """`rotate_column` over each of a context's columns, in order."""

    return [rotate_column(db, column, batch_size=batch_size, dry_run=dry_run) for column in columns]
