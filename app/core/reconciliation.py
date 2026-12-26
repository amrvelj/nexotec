"""Generic nightly-reconciliation framework (P-10) — the compensating
control for PR-2 dropping the nine cross-context foreign keys. Each
bounded context declares its own list of ReferenceChecks (see
app.contact.reconciliation, app.vehicle.reconciliation,
app.sales.reconciliation) describing its outbound cross-context
references; this module runs them, persists every finding, and raises if
any are found. It never deletes or repairs anything — detection only.

Read-only by construction: every check only reads. Nothing in this module
issues an UPDATE or DELETE against the tables it inspects.
"""

import dataclasses
import uuid
from collections.abc import Callable, Sequence
from typing import Any, cast

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import DeclarativeBase, InstrumentedAttribute, Session

from app.core.base import utcnow
from app.core.reconciliation_model import ReconciliationOrphan, ReconciliationRun


@dataclasses.dataclass(frozen=True)
class ReferenceCheck:
    """Describes one outbound cross-context reference to verify still
    resolves: source_model.source_fk_column must either be NULL (only
    permitted when nullable=True) or match some row's target_id_column on
    target_model.

    `source_where`, when set, limits the check to the source rows it
    matches — for a fact that must be mirrored only in some states (e.g.
    "every row marked X has its replica row"). A callable, so a time-
    relative condition is evaluated when the run happens, not at import.
    """

    label: str
    source_model: type[DeclarativeBase]
    source_row_id_column: InstrumentedAttribute[Any]
    source_fk_column: InstrumentedAttribute[Any]
    target_model: type[DeclarativeBase]
    target_id_column: InstrumentedAttribute[Any]
    nullable: bool = False
    source_where: Callable[[], ColumnElement[bool]] | None = None


@dataclasses.dataclass(frozen=True)
class StateCheck:
    """A row that is in a given state at all is a finding — for a fact that
    should have arrived by now and has not (e.g. "a confirmed contract
    still waiting for an event after its grace period"), where there is no
    reference to resolve because the reference itself is what is missing.
    The finding is recorded against the row itself (dangling_value = its
    id). `where` is a callable, evaluated when the run happens.
    """

    label: str
    source_model: type[DeclarativeBase]
    source_row_id_column: InstrumentedAttribute[Any]
    where: Callable[[], ColumnElement[bool]]


@dataclasses.dataclass(frozen=True)
class RowsCheck:
    """A question about a row that SQL cannot ask, answered by a function
    (KAN-1335: whether a document's number follows its number range's pattern,
    whose placeholders only Python reads). `find` reads and returns the ids of
    the rows it reports; the finding is recorded against the row itself, as a
    StateCheck's is. It never writes."""

    label: str
    source_model: type[DeclarativeBase]
    find: Callable[[Session], Sequence[uuid.UUID]]


def find_rows_in_state(db: Session, check: StateCheck) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Read-only: (row id, row id) for every source row matching `where`."""

    rows = db.execute(select(check.source_row_id_column).select_from(check.source_model).where(check.where())).all()
    return [(row[0], row[0]) for row in rows]


def find_orphans(db: Session, check: ReferenceCheck) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Read-only: rows in source_model whose source_fk_column doesn't
    resolve to any row in target_model. Returns (source_row_id, dangling_value)
    pairs. NULL source_fk_column values are never orphans — they're absent
    references, not dangling ones — so nullable checks explicitly exclude them.
    """

    stmt = (
        select(check.source_row_id_column, check.source_fk_column)
        .select_from(check.source_model)
        .outerjoin(check.target_model, check.source_fk_column == check.target_id_column)
        .where(check.target_id_column.is_(None))
    )
    if check.nullable:
        stmt = stmt.where(check.source_fk_column.is_not(None))
    if check.source_where is not None:
        stmt = stmt.where(check.source_where())
    # ReferenceCheck's columns are InstrumentedAttribute[Any] — every real
    # caller passes GUID columns, but that's a fact this generic framework
    # can't express in the type of `check` itself.
    return cast(list[tuple[uuid.UUID, uuid.UUID]], list(db.execute(stmt).all()))


class ReconciliationAlarm(Exception):
    """Raised after a run's findings are persisted, if any orphans were
    found. The durable record in reconciliation_run / reconciliation_orphan
    survives regardless of whether anything catches this — persist first,
    alarm second.
    """

    def __init__(self, run: ReconciliationRun, orphans: list[ReconciliationOrphan]) -> None:
        self.run = run
        self.orphans = orphans
        super().__init__(
            f"{run.context}: {len(orphans)} orphaned cross-context reference(s) found "
            f"— see reconciliation_orphan for run {run.id}."
        )


def run_reconciliation(
    db: Session, *, context: str, checks: Sequence[ReferenceCheck | StateCheck | RowsCheck]
) -> ReconciliationRun:
    """Runs every check for one context, persists a ReconciliationRun plus
    one ReconciliationOrphan per finding, commits, then raises
    ReconciliationAlarm if anything was found. Never deletes or repairs —
    detection only (P-10).
    """

    run = ReconciliationRun(context=context, started_at=utcnow(), checks_run=len(checks), orphans_found=0)
    db.add(run)
    db.flush()

    orphans: list[ReconciliationOrphan] = []
    for check in checks:
        if isinstance(check, StateCheck):
            findings = find_rows_in_state(db, check)
            target_table = check.source_model.__tablename__
        elif isinstance(check, RowsCheck):
            findings = [(row_id, row_id) for row_id in check.find(db)]
            target_table = check.source_model.__tablename__
        else:
            findings = find_orphans(db, check)
            target_table = check.target_model.__tablename__
        for source_row_id, dangling_value in findings:
            orphan = ReconciliationOrphan(
                run_id=run.id,
                context=context,
                check_label=check.label,
                source_table=check.source_model.__tablename__,
                source_row_id=source_row_id,
                target_table=target_table,
                dangling_value=dangling_value,
                detected_at=utcnow(),
            )
            db.add(orphan)
            orphans.append(orphan)

    run.finished_at = utcnow()
    run.orphans_found = len(orphans)
    db.commit()
    db.refresh(run)

    if orphans:
        raise ReconciliationAlarm(run, orphans)
    return run


# KAN-402: a check that runs when the web service starts (not nightly) records
# its run under a context with this prefix, so it never makes the nightly
# job's age gauge below look fresh.
ON_START_CONTEXT_PREFIX = "startup."


@dataclasses.dataclass(frozen=True)
class Finding:
    """One finding of a check that is not a SELECT (KAN-402: a key whose
    object the store does not hold) — recorded like an orphan, against the
    row that holds the reference."""

    check_label: str
    source_table: str
    source_row_id: uuid.UUID
    target_table: str
    dangling_value: uuid.UUID


def record_findings(db: Session, *, context: str, checks_run: int, findings: Sequence[Finding]) -> ReconciliationRun:
    """Persists a run and its findings in the same tables as
    `run_reconciliation`, commits, then raises ReconciliationAlarm when
    anything was found — the same record and the same alarm, for a check
    whose question SQL cannot ask. Detection only, like every check here."""

    now = utcnow()
    run = ReconciliationRun(context=context, started_at=now, checks_run=checks_run, orphans_found=0)
    db.add(run)
    db.flush()
    orphans = [
        ReconciliationOrphan(
            run_id=run.id,
            context=context,
            check_label=finding.check_label,
            source_table=finding.source_table,
            source_row_id=finding.source_row_id,
            target_table=finding.target_table,
            dangling_value=finding.dangling_value,
            detected_at=now,
        )
        for finding in findings
    ]
    db.add_all(orphans)
    run.finished_at = utcnow()
    run.orphans_found = len(orphans)
    db.commit()
    db.refresh(run)
    if orphans:
        raise ReconciliationAlarm(run, orphans)
    return run


def seconds_since_last_reconciliation(db: Session) -> float | None:
    """Age in seconds of the most recently finished ReconciliationRun, or
    None if reconciliation has never completed a run.

    The outbox worker's heartbeat records this as the
    ``dms.reconciliation.age_seconds`` gauge (app.core.observability) so a
    reconciliation job that has silently stopped running — or never
    started — is continuously visible, exactly the way
    ``dms.outbox.lag_seconds`` makes a stalled outbox visible. It works
    because reconciliation_run persists one row per context per run even
    when zero orphans are found (see ReconciliationRun's docstring): "ran
    and clean" is a fresh row, "never ran" is no row at all.
    """

    newest = db.scalar(
        select(ReconciliationRun.finished_at)
        .where(
            ReconciliationRun.finished_at.is_not(None),
            ReconciliationRun.context.not_like(f"{ON_START_CONTEXT_PREFIX}%"),
        )
        .order_by(ReconciliationRun.finished_at.desc())
        .limit(1)
    )
    if newest is None:
        return None
    # ReconciliationRun.finished_at is UTCDateTime, so it round-trips
    # UTC-aware on every backend — no tz normalisation needed here.
    return (utcnow() - newest).total_seconds()
