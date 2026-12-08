"""KAN-828 PR-1 (CLAUDE.md rule 10; ADR-218): the nightly drift check of the
`EncryptedString` columns. A value that no longer decrypts under the
configured key — a changed or wrong `tax_id_encryption_key`, a row written by
another environment, a botched rotation — and a blind index that no longer
matches its decrypted value (`contact.tax_id_search_key`, KAN-819) are
found here, not by a user whose UID search silently stops matching.

Each owning context names its encrypted columns in its own
`reconciliation.py` (one writer per fact: this module knows no context) and
runs `run_encryption_drift_check`; `app/reconciliation_runner.py` calls it after
the reference checks. A finding is recorded like an orphan, in
`reconciliation_run` / `reconciliation_orphan` under the context
`<context>.encryption`, and raises the same alarm. The worker's heartbeat
sets the gauge `dms.encryption.drift_count` from the latest runs.

Reads only, never repairs (ADR-107): the stored ciphertext is read as text
(`type_coerce`, bypassing the type) and decrypted through `EncryptedString`
itself, so the check uses exactly the key the application reads with — the
preserved `types.py` is called, not copied. A rotation (KAN-828 PR-2) is
another change.

It samples: the `SAMPLE_PER_END` oldest and newest rows of each column by
their UUIDv7 id. A key change breaks every row, so both ends show it; the
oldest rows are the ones a half-run rotation would leave behind.
"""

import dataclasses
import uuid
from collections.abc import Callable, Iterator, Sequence
from typing import Any

from cryptography.fernet import InvalidToken
from sqlalchemy import Text, cast, func, null, select, type_coerce
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.core.reconciliation import Finding, ReconciliationRun, record_findings
from app.core.reconciliation_model import ReconciliationOrphan
from app.core.types import EncryptedString

SAMPLE_PER_END = 500
CONTEXT_SUFFIX = ".encryption"
# The finding's "target": the key the value no longer opens under.
_TARGET = "encryption_key"


@dataclasses.dataclass(frozen=True)
class EncryptedColumn:
    """One `EncryptedString` column of a context's table, and (optionally)
    the blind index kept beside it: `search_key` is the stored column,
    `search_key_of` recomputes it from the decrypted value."""

    table: str
    row_id: InstrumentedAttribute[uuid.UUID]
    value: InstrumentedAttribute[Any]
    search_key: InstrumentedAttribute[Any] | None = None
    search_key_of: Callable[[str | None], str | None] | None = None

    @property
    def undecryptable_label(self) -> str:
        return f"{self.table}.{self.value.key} does not decrypt"

    @property
    def mismatch_label(self) -> str:
        key = self.search_key.key if self.search_key is not None else "search key"
        return f"{self.table}.{key} does not match {self.value.key}"

    @property
    def checks(self) -> int:
        return 2 if self.search_key is not None else 1


_DECRYPTER = EncryptedString()


def _decrypt(ciphertext: str) -> str | None:
    """The plaintext, or None when the configured key does not open it."""

    try:
        return _DECRYPTER.process_result_value(ciphertext, None)
    except (InvalidToken, ValueError, UnicodeError):
        return None


def _sample(db: Session, column: EncryptedColumn) -> list[tuple[uuid.UUID, str, Any]]:
    raw = type_coerce(column.value, Text())
    stored_key = column.search_key if column.search_key is not None else cast(null(), Text())
    base = select(column.row_id, raw, stored_key).where(column.value.is_not(None))
    rows: dict[uuid.UUID, tuple[uuid.UUID, str, Any]] = {}
    for order in (column.row_id.asc(), column.row_id.desc()):
        for row_id, ciphertext, stored in db.execute(base.order_by(order).limit(SAMPLE_PER_END)):
            rows[row_id] = (row_id, ciphertext, stored)
    return list(rows.values())


def find_drift(db: Session, columns: Sequence[EncryptedColumn]) -> Iterator[Finding]:
    """Read-only: one finding per sampled row whose value does not decrypt,
    or whose search key is not the one its decrypted value gives."""

    for column in columns:
        for row_id, ciphertext, stored_key in _sample(db, column):
            plain = _decrypt(ciphertext)
            if plain is None:
                label = column.undecryptable_label
            elif column.search_key_of is not None and column.search_key_of(plain) != stored_key:
                label = column.mismatch_label
            else:
                continue
            yield Finding(
                check_label=label,
                source_table=column.table,
                source_row_id=row_id,
                target_table=_TARGET,
                dangling_value=row_id,
            )


def run_encryption_drift_check(db: Session, *, context: str, columns: Sequence[EncryptedColumn]) -> ReconciliationRun:
    """Records the run (context `<context>.encryption`) and its findings,
    commits, and raises ReconciliationAlarm when anything was found."""

    return record_findings(
        db,
        context=f"{context}{CONTEXT_SUFFIX}",
        checks_run=sum(column.checks for column in columns),
        findings=list(find_drift(db, columns)),
    )


def latest_encryption_drift_count(db: Session) -> int | None:
    """Findings of the latest drift run of every context, summed — the gauge
    `dms.encryption.drift_count`. None until a drift run has finished, so
    the gauge stays unset rather than reading a reassuring 0."""

    latest = (
        select(ReconciliationRun.context, func.max(ReconciliationRun.finished_at).label("finished_at"))
        .where(ReconciliationRun.context.like(f"%{CONTEXT_SUFFIX}"), ReconciliationRun.finished_at.is_not(None))
        .group_by(ReconciliationRun.context)
        .subquery()
    )
    runs = db.execute(
        select(ReconciliationRun.id).join(
            latest,
            (ReconciliationRun.context == latest.c.context) & (ReconciliationRun.finished_at == latest.c.finished_at),
        )
    ).scalars().all()
    if not runs:
        return None
    return db.scalar(select(func.count()).select_from(ReconciliationOrphan).where(ReconciliationOrphan.run_id.in_(runs))) or 0
